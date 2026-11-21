# fastbrick-mac (amonet-crown-macos)

An unofficial **macOS** port of amonet's `fastbrick.sh` for the **Amazon Echo Show 8, 1st generation (2019, codename "crown")**. It unlocks the bootloader from a Mac by speaking the fastboot protocol directly over USB.

> **This unlocks the bootloader. It does not install Android.** A successful run ends in TWRP. Flashing LineageOS or Fire OS is a separate step — see [After the unlock](#after-the-unlock).

> ⚠️ **Read before running.** The exploit was patched in Fire OS **6575.1 (NS65751/8848)**, released around 2026-11-02. **Do not let the device connect to Wi‑Fi or update before unlocking.** Once the payload is sent, the bootloader rewrites itself for up to ~5 minutes — **do not unplug power or USB** during that time or the device will be permanently bricked. Always take the backup described in the XDA thread first.

## Why a separate script

The upstream package only documents Windows and Linux. On macOS, `fastbrick.sh` fails in four independent ways:

| Problem | Upstream behavior | This script |
| --- | --- | --- |
| macOS ships bash 3.2 | `declare -A` (bash ≥ 4) fails | no bash arrays |
| Bundled `bin/fastboot` is a Linux ELF | cannot run on macOS | pure Python + libusb |
| `timeout` is a GNU utility | missing on older macOS | Python socket/USB timeouts |
| Homebrew fastboot 30+ | refuses the intentionally oversized payload ("unaligned, greater than max download size") | sends the exact byte sequence the bundled 2018 Linux fastboot sends |

The wire sequence is reproduced byte for byte from a captured Linux run:

```
getvar:slot-count → slot-suffixes → has-slot:brick → partition-type:brick
  → max-download-size → download:<size> → <raw payload> → flash:brick
```

## Requirements

- macOS (Apple Silicon or Intel) with Python 3.8+
- libusb from Homebrew: `brew install libusb`
- Python dependencies: `python3 -m pip install -r requirements.txt` (only `pyusb`)
- The `fastbrick.img` payload from the [XDA thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-8-1st-gen-2019-crown.4766687/). **It is not included in this repository.**

No adb/fastboot installation is needed for this script itself; you only need those later for the firmware step.

## Getting the payload and running

1. Download `amonet-crown-v2.0.2.zip` from the [XDA thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-8-1st-gen-2019-crown.4766687/) (login required) and extract it.
2. Note the directory that contains `bin/fastbrick.img` (e.g. `.../amonet-crown-v2.0.2/amonet`).
3. Put the device in fastboot: power off, hold **Volume Down + Volume Up + Mute**, plug in power, wait for `=> FASTBOOT mode...`, then connect micro‑USB.
4. Run the read-only checks first:

   ```sh
   python3 fastbrick_mac.py --amonet /path/to/amonet-crown-v2.0.2/amonet --dry-run
   ```

5. If everything passes, run the exploit:

   ```sh
   python3 fastbrick_mac.py --amonet /path/to/amonet-crown-v2.0.2/amonet
   ```

   Type `YES` when prompted. Use `--serial <serial>` if more than one device is connected, and `-v` for the full command/response log.

Only the sha256 of the v2.0.2 `fastbrick.img` is trusted by default. An unrecognized payload is **refused**. If a future amonet release ships a different payload, verify its source and add its digest to `KNOWN_IMAGES` deliberately — do not do this just to make a warning go away. `--yes` is intentionally allowed only with `--tcp` (the test device), never on real hardware.

## What to expect

- The script checks the device is `CROWN`, is still locked, and is running a pre‑2026 LK build. Any mismatch aborts **before** anything is written.
- The payload is larger than the device's `max-download-size` on purpose. This overflow is the exploit.
- `flash:brick` replying `FAIL the command you input is restricted on locked hw` is **expected** — the exploit fires asynchronously. Do not treat it as a failure.
- The device then goes silent, drops off USB, shows a ~10 second on-screen countdown, rewrites its bootloader, and reboots into TWRP. This can take up to 5 minutes.
- Any silence or USB drop **after the full payload was sent** is treated as success. The script will not send the payload a second time.
- Note the two signals are treated differently: `flash:brick` answering `FAIL` followed by the device dropping off USB is the **reliable** trigger (the rewrite is underway). A stall *during* the transfer itself is reported as success too, but it is a heuristic — if the device reappears in fastboot without rebooting into TWRP, the exploit did not fire; re-run the script.
- If the device reappears in fastboot without rebooting, the exploit did not trigger: no bootloader rewrite is in progress and you can safely re-run the script.
- If the device does not come back in fastboot after a *failed* attempt, the script stops rather than retrying forever. Reconnect it and re-run.

## After the unlock

The device boots into TWRP 3.7.0_9-0. From there the Android install is a normal manual sideload, for example:

```sh
# in TWRP: Format Data, wipe cache/dalvik/system, then ADB Sideload
adb sideload lineage-18.1-<date>-UNOFFICIAL-crown.zip
```

The upstream `fastboot-step.sh` (`fastboot flash recovery bin/twrp.img`, `fastboot flash swdl bin/twrp.img`) is only needed if you ever have to restore TWRP; use Homebrew `fastboot` for that, **not** for `fastbrick.img`. Never flash TEE1/LK/Preloader without a device-specific reason and a backup.

## Safety features compared to upstream `fastbrick.sh`

- Payload sha256 pinned to the tested release; unknown images refused.
- Product, unlock status, patched-firmware (LK build year) and payload-size checks before any write.
- `--dry-run` performs all checks and sends nothing.
- Stops at the first sign of a triggered exploit; upstream kept retrying into the bootloader rewrite.
- Bounded retries (10) instead of an infinite loop, and a clear abort if the device vanishes before the payload is sent.
- `--yes` only accepted in TCP test mode.

## Testing

The emulator reproduces both observed device behaviors: silence right after the download (`hang`) and the real crown sequence where `flash:brick` answers `FAIL` and the device then disappears (`crown`).

```sh
python3 -m unittest discover -s tests -v
```

The tests use a harmless fixture image, so no payload and no device are required. `tests/fake_fastboot.py` can also be used manually:

```sh
python3 tests/fake_fastboot.py 5554 /tmp/log.json crown 0x10 &
python3 fastbrick_mac.py --amonet /tmp/fixture --tcp 127.0.0.1:5554 --yes -v
```

## Troubleshooting

- **`libusb not found`** → `brew install libusb`.
- **`This is not an Echo Show 8 1st gen (expected CROWN)`** → wrong device; this payload and script are for crown only.
- **`This firmware ... is patched`** → LK build is from 2026 or later. The exploit will not work; do not proceed.
- **`Unrecognized fastbrick.img`** → you are using a different payload than the tested v2.0.2 one. Verify its provenance before adding its hash.
- **"Waiting for the device in fastboot mode..." forever** → check the button combo and USB cable; the device must show `=> FASTBOOT mode...` before connecting.
- **`eMMC-RO` / `Device mismatch`** → hardware failure or wrong payload; the script aborts without writing.

## Credits and license

The exploit is by **k4y0z** and **r0rt1z2** and contributors; see the [XDA thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-8-1st-gen-2019-crown.4766687/). This repository contains only an independent macOS client implementation. It is not affiliated with, endorsed by, or supported by Amazon, amonet, or XDA. No firmware, payload, or device-unique data is distributed here.

Licensed under the MIT License — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
