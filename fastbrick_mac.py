#!/usr/bin/env python3
"""amonet-fastbrick for macOS (Echo Show 8 1st gen / crown, Echo Show 5
gen 1 / checkers, Echo Show 5 gen 2 / cronos).

A drop-in replacement for amonet's fastbrick.sh that does not depend on a
Linux fastboot binary. Modern fastboot (platform-tools >= ~30) refuses to
send fastbrick.img because it is intentionally larger than the device's
max-download-size, so this script speaks the fastboot protocol directly over
libusb and reproduces, byte for byte, the command sequence that amonet's
bundled Linux fastboot sends:

    getvar:slot-count, getvar:slot-suffixes, getvar:has-slot:brick,
    getvar:partition-type:brick, getvar:max-download-size,
    download:<size>, <raw image>, flash:brick

Usage:
    fastbrick_mac.py --amonet <dir> [--dry-run]           # real device (USB)
    fastbrick_mac.py --amonet <dir> --tcp 127.0.0.1:5554  # fake device, testing

Supported devices (auto-detected from `getvar product`): CROWN (Echo Show 8
1st gen), CHECKERS (Echo Show 5 1st gen), CRONOS (Echo Show 5 2nd gen).

This unlocks the bootloader; it does not install Android. See README.md for
setup, safety warnings and the XDA thread.

All credit for the exploit goes to k4y0z, R0rt1z2 and contributors.
"""
import argparse
import hashlib
import os
import re
import socket
import struct
import sys
import time

KNOWN_IMAGES = {
    # amonet-crown-v2.0.2.zip -> amonet/bin/fastbrick.img
    "6b899c2919933b94a8c3e3454c22fe733d1a346d87c27640554a828aae9c6e9a": "amonet-crown v2.0.2",
    # amonet-checkers-v2.0.2.zip (zip sha256 4d047f40...0cc9).
    # fastbrick-20240709.img unlocked a real checkers (LK 44072a3-20240709_170103)
    # on 2026-12-01. fastbrick.img ships in the same zip; it is the payload
    # for pre-2024 LK builds, which no real unit has tested with this client yet.
    "c57acac911b8dc9c7f5fec2df25ba04ba8b70a26da14313c8a0d242e984d6091": "amonet-checkers v2.0.2 (20240709 LK)",
    "9c486bc2e5869eef19f292a145008f60581c2ba07c4cde9c64e913d2f1cdfcc7": "amonet-checkers v2.0.2",
    # amonet-cronos v2.0.2 -> amonet/bin/fastbrick.img. Pinned from issue #3:
    # verified on real hardware 2026-12-07 (LK 44072a3-20240709_162755,
    # exploit fired on attempt 1). Reported full sha256; zip not re-verified
    # against the XDA thread (login-walled) — cross-check if you can.
    "8217adc6d3dad0998e3685f0a692b37ff7dfeb1476ede8f732480c1e2a9dcb20": "amonet-cronos v2.0.2",
}

# fastboot getvar product -> friendly name. Same exploit chain (MT8163
# bootrom -> LK) across all three; only the payload image differs.
DEVICES = {
    "CROWN": "Echo Show 8 1st gen (2019)",
    "CHECKERS": "Echo Show 5 1st gen (2019)",
    "CRONOS": "Echo Show 5 2nd gen (2021)",
}

# checkers' amonet zip carries two payloads: units whose LK build is
# 44072a3-20240709_170103 (Fire OS 6.5.7.x, July 2024) need
# fastbrick-20240709.img; older LK builds use the default fastbrick.img
# (fastbrick.sh's IMAGE_MAP in fastbrick/checkers/profile.sh).
CHECKERS_IMAGE_MAP = {
    "44072a3-20240709": "fastbrick-20240709.img",
}
RESPONSE_TIMEOUT = 8.0  # matches `timeout 8` in fastbrick.sh
DATA_WRITE_TIMEOUT = 60.0
USB_CHUNK = 16 * 1024  # Linux fastboot's MAX_USBFS_BULK_SIZE
MAX_ATTEMPTS = 10  # stop instead of retrying forever
DEVICE_DROP_TIMEOUT = 30.0  # how long to wait for the device to drop off USB

RED, GREEN, YELLOW, CYAN, RESET = ("\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[0m") \
    if sys.stdout.isatty() else ("",) * 5


class Timeout(Exception):
    pass


# --------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------

class UsbTransport:
    def __init__(self, serial=None):
        import usb.core
        import usb.backend.libusb1 as libusb1
        self.usb = usb
        backend = None
        for path in ("/opt/homebrew/lib/libusb-1.0.dylib", "/usr/local/lib/libusb-1.0.dylib"):
            if os.path.exists(path):
                backend = libusb1.get_backend(find_library=lambda _x, p=path: p)
                break
        backend = backend or libusb1.get_backend()
        if backend is None:
            sys.exit("libusb not found - run: brew install libusb")
        self.backend = backend
        self.serial = serial
        self.dev = None

    def find(self):
        for d in self.usb.core.find(find_all=True, backend=self.backend):
            try:
                for cfg in d:
                    for intf in cfg:
                        if (intf.bInterfaceClass, intf.bInterfaceSubClass,
                                intf.bInterfaceProtocol) != (0xFF, 0x42, 0x03):
                            continue
                        if self.serial and d.serial_number != self.serial:
                            continue
                        ep_out = next((e for e in intf if not e.bEndpointAddress & 0x80), None)
                        ep_in = next((e for e in intf if e.bEndpointAddress & 0x80), None)
                        if ep_out is None or ep_in is None:
                            continue
                        self.dev, self.intf = d, intf.bInterfaceNumber
                        self.ep_out, self.ep_in = ep_out.bEndpointAddress, ep_in.bEndpointAddress
                        self.dev.set_configuration()
                        self.usb.util.claim_interface(self.dev, self.intf)
                        return True
            except self.usb.core.USBError:
                continue
        return False

    def describe(self):
        return "usb {:04x}:{:04x} serial={}".format(self.dev.idVendor, self.dev.idProduct,
                                                   self.dev.serial_number)

    def send_cmd(self, data):
        self.dev.write(self.ep_out, data, timeout=int(RESPONSE_TIMEOUT * 1000))

    def send_data(self, data, progress):
        view = memoryview(data)
        for off in range(0, len(data), USB_CHUNK):
            try:
                self.dev.write(self.ep_out, view[off:off + USB_CHUNK],
                               timeout=int(DATA_WRITE_TIMEOUT * 1000))
            except self.usb.core.USBTimeoutError:
                raise Timeout("data write stalled at byte {}".format(off))
            progress(off + USB_CHUNK)

    def recv(self, timeout):
        try:
            resp = bytes(self.dev.read(self.ep_in, 256, timeout=int(timeout * 1000)))
        except self.usb.core.USBTimeoutError:
            raise Timeout("no response")
        if len(resp) < 4:
            raise Timeout("truncated response ({})".format(len(resp)))
        return resp

    def close(self):
        if self.dev is not None:
            try:
                self.usb.util.release_interface(self.dev, self.intf)
                self.usb.util.dispose_resources(self.dev)
            except self.usb.core.USBError:
                pass
            self.dev = None


class TcpTransport:
    """fastboot-over-TCP, used only for testing against tools/fake_fastboot.py."""

    def __init__(self, addr):
        host, port = addr.rsplit(":", 1)
        self.addr = (host, int(port))
        self.sock = None

    def find(self):
        try:
            self.sock = socket.create_connection(self.addr, timeout=2)
            self.sock.sendall(b"FB01")
            if self._recv_exact(4)[:2] != b"FB":
                return False
        except (OSError, Timeout):
            if self.sock is not None:
                self.sock.close()
                self.sock = None
            return False
        return True

    def describe(self):
        return "tcp {}:{}".format(*self.addr)

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise Timeout("connection closed")
            buf += chunk
        return buf

    def send_cmd(self, data):
        self.sock.sendall(struct.pack(">Q", len(data)) + data)

    def send_data(self, data, progress):
        self.sock.settimeout(DATA_WRITE_TIMEOUT)
        self.sock.sendall(struct.pack(">Q", len(data)) + data)
        progress(len(data))

    def recv(self, timeout):
        self.sock.settimeout(timeout)
        try:
            (n,) = struct.unpack(">Q", self._recv_exact(8))
            return self._recv_exact(n)
        except socket.timeout:
            raise Timeout("no response")

    def close(self):
        if self.sock:
            self.sock.close()
            self.sock = None


# --------------------------------------------------------------------------
# Fastboot protocol
# --------------------------------------------------------------------------

class Fastboot:
    def __init__(self, transport, verbose=False):
        self.t = transport
        self.verbose = verbose
        # Set once the full oversized image has been delivered. On the real
        # crown the exploit fires asynchronously: flash:brick still answers
        # "FAIL ... restricted on locked hw", then the device goes silent and
        # drops off USB. After this point, any silence means "triggered".
        self.payload_sent = False

    def command(self, cmd, timeout=RESPONSE_TIMEOUT):
        """Send a command and return (status, payload, info_lines)."""
        if self.verbose:
            print("  > " + cmd)
        self.t.send_cmd(cmd.encode())
        return self.recv_status(timeout)

    def recv_status(self, timeout=RESPONSE_TIMEOUT):
        info = []
        while True:
            resp = self.t.recv(timeout)
            status, payload = resp[:4].decode("latin1"), resp[4:].decode("latin1")
            if self.verbose:
                print("  < {} {}".format(status, payload))
            if status == "INFO":
                info.append(payload)
                continue
            return status, payload, info

    def getvar(self, name):
        status, payload, _ = self.command("getvar:" + name)
        return payload if status == "OKAY" else None


# --------------------------------------------------------------------------
# fastbrick flow (mirrors fastbrick.sh)
# --------------------------------------------------------------------------

def select_image(amonet_dir, product, lk_build_desc):
    """Pick the payload file for this device, mirroring amonet's profile.sh.

    crown and cronos ship a single bin/fastbrick.img. checkers ships two:
    fastbrick.sh's IMAGE_MAP sends units with the July 2024 LK build
    (44072a3-20240709_*) to bin/fastbrick-20240709.img; everything else uses
    the default image. If the mapped image is missing we refuse rather than
    silently falling back to the wrong payload, matching upstream.
    """
    name = "fastbrick.img"
    if product == "CHECKERS":
        for prefix, mapped in CHECKERS_IMAGE_MAP.items():
            if (lk_build_desc or "").startswith(prefix):
                name = mapped
                break
    path = os.path.join(amonet_dir, "bin", name)
    if not os.path.isfile(path):
        sys.exit("{}Payload not found: {}{}{}".format(
            RED, path,
            "" if name == "fastbrick.img" else
            " (LK build {} needs its own payload; your amonet zip is missing it)".format(lk_build_desc),
            RESET))
    return path


def load_image(amonet_dir, product, lk_build_desc):
    path = select_image(amonet_dir, product, lk_build_desc)
    with open(path, "rb") as f:
        data = f.read()
    return path, data, hashlib.sha256(data).hexdigest()


def wait_for_device(transport):
    print(YELLOW + "Waiting for the device in fastboot mode...")
    print("  Unplug power, hold Vol- + Vol+ + Mute, plug power back in,")
    print("  wait for '=> FASTBOOT mode...', then connect micro-USB." + RESET)
    while not transport.find():
        time.sleep(1)
    print(CYAN + "Found " + transport.describe() + RESET)


def preflight(fb):
    """Read-only device checks. Returns (product, lk_build_desc, max-download-size)."""
    product = fb.getvar("product")
    print(CYAN + "Product: {}".format(product) + RESET)
    if product not in DEVICES:
        sys.exit(RED + "Unsupported device (product {}). This tool supports: {}. "
                       "Device was not modified.".format(
                           product, ", ".join("{} ({})".format(p, DEVICES[p]) for p in DEVICES)) + RESET)
    print(CYAN + "Device: {}".format(DEVICES[product]) + RESET)

    if (fb.getvar("unlock_status") or "").lower() == "true":
        print(GREEN + "Bootloader is already unlocked - nothing to do." + RESET)
        sys.exit(0)

    lk = fb.getvar("lk_build_desc") or ""
    print(CYAN + "LK build: {}".format(lk or "(unknown)") + RESET)
    m = re.search(r"(20\d\d)\d{4}_\d{6}", lk)
    if m and int(m.group(1)) >= 2026:
        sys.exit(RED + "This firmware ({}) is patched; the exploit will not work. "
                       "Device was not modified.".format(m.group(1)) + RESET)
    return product, lk, int(fb.getvar("max-download-size") or "0", 16)


def verify_payload(image, digest, max_dl, path):
    print(CYAN + "Payload: {}".format(path) + RESET)
    print(CYAN + "max-download-size: {} bytes; payload: {} bytes (+{})".format(
        max_dl, len(image), len(image) - max_dl) + RESET)
    if len(image) <= max_dl:
        sys.exit(RED + "Payload is not larger than max-download-size; "
                       "this doesn't look like the expected exploit image. Aborting." + RESET)

    known = KNOWN_IMAGES.get(digest)
    print(CYAN + "Payload sha256: {} ({})".format(
        digest[:16] + "...", known or "UNRECOGNIZED") + RESET)
    if not known:
        sys.exit(RED + "Unrecognized payload - refusing to send it. "
                       "Add its hash to KNOWN_IMAGES only if you trust it." + RESET)


def progress_printer(total):
    last = [0.0]

    def cb(sent):
        now = time.time()
        if now - last[0] > 0.2 or sent >= total:
            print("\r  sending {:5.1f}%".format(min(sent, total) * 100.0 / total), end="")
            last[0] = now
    return cb


TRIGGERED = "triggered"
RETRY = "retry"
SENT = "sent"  # full payload delivered, device still answered


def attempt(fb, image):
    """One exploit attempt, same wire sequence as amonet's Linux fastboot."""
    # Only silence *after this attempt's payload* counts as a trigger. Without
    # the reset, a timeout on a later attempt would be misreported as success.
    fb.payload_sent = False
    for var in ("slot-count", "slot-suffixes", "has-slot:brick",
                "partition-type:brick", "max-download-size"):
        fb.getvar(var)

    status, payload, info = fb.command("download:%08x" % len(image))
    if status != "DATA":
        print(YELLOW + "  download rejected: {} {}".format(status, payload) + RESET)
        return RETRY, " ".join(info + [payload])

    try:
        fb.t.send_data(image, progress_printer(len(image)))
    except Timeout as e:
        print()
        return TRIGGERED, "stalled during transfer ({})".format(e)
    print()
    fb.payload_sent = True

    try:
        status, payload, info = fb.recv_status()
    except Timeout:
        return TRIGGERED, "no response after download"
    if status != "OKAY":
        return RETRY, " ".join(info + [payload])

    try:
        status, payload, info = fb.command("flash:brick")
    except Timeout:
        return TRIGGERED, "no response to flash:brick"
    # On a locked crown the bootloader answers FAIL here, then goes silent and
    # rewrites itself. The full payload has already been delivered, so never
    # send it a second time -- just watch for the device to drop off USB.
    return SENT, " ".join(info + [status, payload])


def fatal_check(detail):
    if "eMMC-RO" in detail:
        sys.exit(RED + "eMMC is permanently read-only (hardware failure). "
                       "Device was not modified." + RESET)
    if "Device mismatch" in detail:
        sys.exit(RED + "Device mismatch - wrong payload for this device. "
                       "Device was not modified." + RESET)


def success(detail):
    print(GREEN + "\nExploit most likely successful ({}).".format(detail) + RESET)
    print(YELLOW + "DO NOT UNPLUG ANYTHING. Wait up to 5 minutes for the device "
                   "to reboot into TWRP." + RESET)


def wait_for_trigger(transport, detail):
    """Payload delivered and device still answered: wait for the rewrite."""
    print(YELLOW + "\nFull payload sent (device answered: {}).".format(
        detail.strip() or "no detail") + RESET)
    print(YELLOW + "If the exploit took effect, the device will go silent, rewrite its")
    print("bootloader and reboot into TWRP. DO NOT unplug power or USB." + RESET)
    transport.close()
    deadline = time.time() + DEVICE_DROP_TIMEOUT
    while True:
        if not transport.find():
            success("device dropped off USB after payload")
            transport.close()
            return
        if time.time() > deadline:
            print(YELLOW + "Device is still responding in fastboot, so the exploit did not "
                           "trigger. No bootloader rewrite is in progress. Re-run the "
                           "script to try again." + RESET)
            transport.close()
            return
        time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--amonet", required=True, help="extracted amonet dir (contains bin/fastbrick.img)")
    ap.add_argument("--dry-run", action="store_true", help="run all read-only checks, send nothing")
    ap.add_argument("--tcp", metavar="HOST:PORT", help="talk to a fake fastboot device over TCP (testing)")
    ap.add_argument("--serial", help="USB serial number to target")
    ap.add_argument("--yes", action="store_true", help="skip the YES prompt (TCP testing only)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    if args.yes and not args.tcp:
        sys.exit("--yes is only allowed with --tcp")

    transport = TcpTransport(args.tcp) if args.tcp else UsbTransport(args.serial)
    fb = Fastboot(transport, verbose=args.verbose)

    print(CYAN + "amonet-fastbrick (macOS port) - exploit by k4y0z & R0rt1z2" + RESET)
    wait_for_device(transport)
    product, lk, max_dl = preflight(fb)
    path, image, digest = load_image(args.amonet, product, lk)
    verify_payload(image, digest, max_dl, path)

    if args.dry_run:
        print(GREEN + "\nDry run complete: all checks passed, nothing was sent. "
                      "Device was not modified." + RESET)
        transport.close()
        return

    print()
    print(YELLOW + "Once the exploit triggers, the device rewrites its bootloader on its own")
    print("(up to ~5 minutes). Interrupting power or USB during that time will")
    print("PERMANENTLY BRICK it. Keep it plugged into AC and USB until TWRP appears." + RESET)
    if not args.yes:
        if input('Run amonet-fastbrick? (Type "YES" to continue): ').strip() != "YES":
            print("Aborting. Device was not modified.")
            return

    for n in range(1, MAX_ATTEMPTS + 1):
        print(YELLOW + "Attempt {} of {}...".format(n, MAX_ATTEMPTS) + RESET)
        try:
            result, detail = attempt(fb, image)
        except Exception as e:  # Timeout, usb.core.USBError, OSError
            if fb.payload_sent:
                result, detail = TRIGGERED, "device stopped responding after payload ({})".format(e)
            else:
                result, detail = RETRY, "transport error before payload was sent ({})".format(e)
        if result == TRIGGERED:
            success(detail)
            transport.close()
            return
        fatal_check(detail)
        if result == SENT:
            wait_for_trigger(transport, detail)
            return
        print(YELLOW + "  not triggered ({}), retrying in 2s".format(detail.strip() or "no detail") + RESET)
        transport.close()
        time.sleep(2)
        deadline = time.time() + RESPONSE_TIMEOUT
        while not transport.find():
            if time.time() > deadline:
                sys.exit(RED + "Device did not come back in fastboot. Connect it and re-run "
                               "the script; nothing further was sent." + RESET)
            time.sleep(1)
    sys.exit(RED + "No trigger after {} attempts; stopping. Device was left in fastboot "
                   "and no boot partitions were changed.".format(MAX_ATTEMPTS) + RESET)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
