#!/usr/bin/env python3
"""Fake fastboot device over TCP, mimicking the Echo Show's LK bootloader.

Records the exact command sequence and download payloads a fastboot client
sends, so different fastboot builds can be compared without touching the
real device.

Usage: fake_fastboot.py <port> <log.json> [hang|crown|locked] [max-download-size] [bind-host] [product] [lk_build_desc]

"hang" simulates the exploit firing: after the oversized download completes,
the device stops responding.
"crown"/"locked" reproduce the observed behavior on a locked device (crown
2026-11-21; checkers/cronos report the same): the oversized download is
accepted, flash:brick answers "FAIL the command you input is restricted on
locked hw", then the device goes silent.
The optional product/lk_build_desc arguments override the getvar answers
(default CROWN / c4de3f1-20190928_003805) to pose as a different Echo Show.
Binds to 127.0.0.1 by default; pass a host as the 5th argument to change.
"""
import hashlib
import json
import socket
import struct
import sys

# Values observed on the real device (read-only `fastboot getvar`).
VARS = {
    "max-download-size": "0x6d00000",
    "product": "CROWN",
    "unlock_status": "false",
    "lk_build_desc": "c4de3f1-20190928_003805",
}


MODE = sys.argv[3] if len(sys.argv) > 3 else ""
HANG = MODE == "hang"
MAX_DL = sys.argv[4] if len(sys.argv) > 4 else VARS["max-download-size"]
if len(sys.argv) > 6 and sys.argv[6]:
    VARS["product"] = sys.argv[6]
if len(sys.argv) > 7 and sys.argv[7]:
    VARS["lk_build_desc"] = sys.argv[7]
fired = False


def recv_exact(conn, n):
    buf = b""
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError
        buf += chunk
    return buf


def recv_packet(conn):
    (length,) = struct.unpack(">Q", recv_exact(conn, 8))
    return recv_exact(conn, length)


def send_packet(conn, data):
    conn.sendall(struct.pack(">Q", len(data)) + data)


def session(conn, log):
    global fired
    hello = recv_exact(conn, 4)
    log.append({"event": "handshake", "client": hello.decode()})
    conn.sendall(b"FB01")
    while True:
        try:
            cmd = recv_packet(conn).decode("latin1")
        except EOFError:
            log.append({"event": "disconnect"})
            return
        entry = {"cmd": cmd}
        log.append(entry)
        if fired:
            log.append({"event": "silent (exploit running)"})
            conn.recv(1)
            return "gone"
        if cmd.startswith("getvar:"):
            name = cmd[7:]
            value = MAX_DL if name == "max-download-size" else VARS.get(name, "")
            send_packet(conn, b"OKAY" + value.encode())
        elif cmd.startswith("download:"):
            size = int(cmd[9:], 16)
            send_packet(conn, b"DATA%08x" % size)
            h = hashlib.sha256()
            got, packets = 0, []
            while got < size:
                pkt = recv_packet(conn)
                packets.append(len(pkt))
                h.update(pkt)
                got += len(pkt)
            entry.update(size=size, sha256=h.hexdigest(), packets=len(packets),
                         first_packet=packets[0], last_packet=packets[-1])
            if HANG and size > int(MAX_DL, 16):
                log.append({"event": "simulated exploit hang"})
                conn.recv(1)  # block until client gives up
                return "gone"
            send_packet(conn, b"OKAY")
        elif MODE in ("crown", "locked") and cmd == "flash:brick":
            send_packet(conn, b"FAILthe command you input is restricted on locked hw")
            fired = True
            log.append({"event": "device dropped off USB (exploit running)"})
            return "gone"  # stop accepting: simulate the device disappearing
        else:
            # flash:, reboot, etc. -- accept everything, write nothing.
            send_packet(conn, b"OKAY")


def main():
    port, out = int(sys.argv[1]), sys.argv[2]
    host = sys.argv[5] if len(sys.argv) > 5 else "127.0.0.1"
    log = []
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(1)
    srv.settimeout(120)
    try:
        while True:
            conn, _ = srv.accept()
            with conn:
                gone = session(conn, log)
            with open(out, "w") as f:
                json.dump(log, f, indent=1)
            if gone == "gone":
                break
    except socket.timeout:
        pass
    finally:
        srv.close()


if __name__ == "__main__":
    main()
