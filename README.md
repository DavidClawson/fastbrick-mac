# Unlock (jailbreak) an Amazon Echo Show 5 or Echo Show 8 from a Mac

**fastbrick-mac** unlocks the bootloader of the 1st-gen Echo Show 5, 2nd-gen Echo Show 5 and 1st-gen Echo Show 8 **from macOS**. You don't need a Windows PC, a Linux VM or a patched fastboot. After the unlock you can install TWRP and **LineageOS (Android 11)** and turn the Echo into a Home Assistant panel, a bedside alarm clock, or an ordinary Android tablet with no Alexa and no Amazon account.

It's an unofficial macOS port of amonet's `fastbrick.sh` (the exploit is by k4y0z and r0rt1z2). It talks to the device in fastboot directly over USB and has been tested on an Echo Show 8 1st gen and an Echo Show 5 1st gen with an Apple Silicon Mac. It supports the three MT8163 Echo Shows that amonet's unified `mt8163-echo-show` branch supports:

| Device | Codename | Product (fastboot) | XDA thread | Tested on real hardware |
| --- | --- | --- | --- | --- |
| Echo Show 8, 1st gen (2019) | crown | `CROWN` | [thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-8-1st-gen-2019-crown.4766687/) | ✅ 2026-11-21 |
| Echo Show 5, 1st gen (2019) | checkers | `CHECKERS` | [thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-5-1st-gen-2019-checkers.4762900/) | ✅ 2026-12-01 |
| Echo Show 5, 2nd gen (2021) | cronos | `CRONOS` | [thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-5-2nd-gen-2021-cronos.4772596/) | ✅ 2026-12-07 |

See [Tested devices](#tested-devices) for exactly what was run, and [docs/after-unlock.md](docs/after-unlock.md) for installing LineageOS and getting ADB working afterwards.

The Echo Show 5 3rd gen (2023, "hypnos") and Echo Show 8 2nd gen (2021, "athena") use different SoCs and are **not** supported by amonet or this script.

> **This unlocks the bootloader. It does not install Android.** A successful run ends in TWRP. Flashing LineageOS or Fire OS is a separate step — see [After the unlock](#after-the-unlock).

> ⚠️ **Read before running.**
> - **Check your device's XDA thread for the current firmware advice before you let it update.** Fire OS **6575.1 (NS65751/8848)**, released around 2026-11-02, patched the exploit. On the **Echo Show 8 1st gen**, keep the device off Wi-Fi and don't update. On the **Echo Show 5 (1st and 2nd gen)**, Amazon later reverted the fix: r0rt1z2 [reported on 2026-11-19](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-5-1st-gen-2019-checkers.4762900/) that build **NS65751/8851** can be unlocked again. That advice may change.
> - This script refuses any LK build dated 2026 or later (the same cutoff as upstream's `fastbrick.sh` in the v2.0.2 zips). Until 8851's LK build string has been confirmed, an Echo Show 5 on 8851 may be refused even though the exploit works on it. If you hit that, use the official package from the XDA thread, and please open an issue with your `fastboot getvar lk_build_desc` output.
> - Once the payload is sent, the bootloader rewrites itself for up to ~5 minutes. **Do not unplug power or USB** during that time, or the device will be permanently bricked.
> - Always take the backup described in the XDA thread first.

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
- The `fastbrick.img` payload from your device's XDA thread (crown, checkers or cronos — see the table above). **It is not included in this repository.**

No adb/fastboot installation is needed for this script itself; you only need those later for the firmware step.

## Getting the payload and running

1. Download the amonet zip for your device from its XDA thread (login required) and extract it:
   - Show 8 1st gen: `amonet-crown-v2.0.2.zip`
   - Show 5 1st gen: `amonet-checkers-v2.0.2.zip`
   - Show 5 2nd gen: `amonet-cronos-v2.0.2.zip`
2. Note the directory that contains `bin/fastbrick.img` (e.g. `.../amonet-checkers-v2.0.2/amonet`). checkers' zip also carries `bin/fastbrick-20240709.img`; the script picks between them automatically from the device's LK build.
3. Put the device in fastboot: power off, hold **Volume Down + Volume Up + Mute**, plug in power, wait for `=> FASTBOOT mode...`, then connect micro‑USB.
4. Run the read-only checks first:

   ```sh
   python3 fastbrick_mac.py --amonet /path/to/amonet-<device>/amonet --dry-run
   ```

5. If everything passes, run the exploit:

   ```sh
   python3 fastbrick_mac.py --amonet /path/to/amonet-<device>/amonet
   ```

   Type `YES` when prompted. Use `--serial <serial>` if more than one device is connected, and `-v` for the full command/response log.

Only pinned payloads are trusted: crown v2.0.2 `fastbrick.img`, both checkers v2.0.2 payloads (`fastbrick-20240709.img`, which unlocked a real unit, and the default `fastbrick.img` from the same zip), and the cronos v2.0.2 `fastbrick.img` (verified on a real unit 2026-12-07, issue #3). An unrecognized payload is **refused**. To pin a new one, verify it against the zip's published checksums, then add its digest to `KNOWN_IMAGES` deliberately — do not do this just to make a warning go away. `--yes` is intentionally allowed only with `--tcp` (the test device), never on real hardware.

## What to expect

- The script checks the device is crown/checkers/cronos (`getvar product`), is still locked, and is running a pre‑2026 LK build. Any mismatch aborts **before** anything is written.
- checkers units with the July 2024 LK build (`44072a3-20240709_*`) are sent `bin/fastbrick-20240709.img`; all other units get `bin/fastbrick.img` (mirroring `fastbrick/checkers/profile.sh`). If the mapped image is missing, the script refuses instead of sending the wrong payload.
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
adb sideload lineage-18.1-<date>-UNOFFICIAL-<codename>.zip   # crown, checkers or cronos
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

The tests use a harmless fixture image, so no payload and no device are required. `tests/fake_fastboot.py` can also be used manually (the 6th argument poses as a different product — CHECKERS or CRONOS):

```sh
python3 tests/fake_fastboot.py 5554 /tmp/log.json crown 0x10 127.0.0.1 CHECKERS
python3 fastbrick_mac.py --amonet /tmp/fixture --tcp 127.0.0.1:5554 --yes -v
```

## Troubleshooting

- **`libusb not found`** → `brew install libusb`.
- **`Unsupported device (product ...)`** → the device answered fastboot but is not a crown/checkers/cronos Echo Show. The Show 5 3rd gen (2023) and Show 8 2nd gen (2021) use different SoCs and are not supported.
- **`Payload not found: .../fastbrick-20240709.img`** → your checkers unit runs the July 2024 LK build, whose payload your amonet zip is missing. Re-download the complete `amonet-checkers-v2.0.2.zip`; do not substitute the default image.
- **`This firmware ... is patched`** → LK build is from 2026 or later. On the Echo Show 8 1st gen, the exploit won't work, so don't proceed. On the Echo Show 5, Fire OS NS65751/8851 reportedly works again (see the warning at the top), but this script doesn't allow it yet. Use the official package from the XDA thread and open an issue with your LK build string.
- **checkers stuck on "Sending payload" forever with LK `3c87b1c-20220128_*`** → several users in the [checkers thread](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-5-1st-gen-2019-checkers.4762900/) report that v2.0.2's default `fastbrick.img` never triggers on this build ("USB Transferring… / USB Transmission OK" loops on screen), while the older **amonet-checkers-v1.1.6** from the thread's first post works. This script bounds the retries and stops, so it's safe, but it can't succeed with v2.0.2 here. v1.1.6's payload isn't pinned in `KNOWN_IMAGES`; if you use it, verify it and pin its sha256 deliberately, or use the official `fastbrick.sh`/`.bat` from that zip on Linux or Windows.
- **`Unrecognized payload`** → you are using a payload whose sha256 is not pinned in `KNOWN_IMAGES`. Verify its provenance (crown v2.0.2 and checkers v2.0.2 are pinned) before adding the digest.
- **"Waiting for the device in fastboot mode..." forever** → check the button combo and USB cable; the device must show `=> FASTBOOT mode...` before connecting.
- **`eMMC-RO` / `Device mismatch`** → hardware failure or wrong payload; the script aborts without writing.

## Tested devices

**Echo Show 8 1st gen (crown), 2026-11-21.** Factory 2019 LK (`c4de3f1-20190928_003805`), amonet-crown v2.0.2, Apple Silicon Mac. The download was accepted, `flash:brick` answered `FAIL ... restricted on locked hw`, then the device went silent and rebooted into TWRP 3.7.0_9-0. Then LineageOS 18.1 (`lineage-18.1-20261101-UNOFFICIAL-crown.zip`) was sideloaded.

**Echo Show 5 1st gen (checkers, model H23K37), 2026-12-01.** The unit had been updated to the July 2024 LK (`44072a3-20240709_170103`, preloader `79a3b50-20231019`), so the script picked `fastbrick-20240709.img` from amonet-checkers v2.0.2. Read-only `--dry-run` first, then the real run on an Apple Silicon Mac:

```
Product: CHECKERS
LK build: 44072a3-20240709_170103
Payload: bin/fastbrick-20240709.img
max-download-size: 114294784 bytes; payload: 114468012 bytes (+173228)
Payload sha256: c57acac911b8dc9c... (amonet-checkers v2.0.2 (20240709 LK))
Attempt 1...
Exploit most likely successful (no response after download).
```

It fired on the first attempt: the device went silent right after the download, without the `FAIL` reply crown gives. It came back in TWRP 3.7.0_9-0 (`checkers`) about 40 seconds later, and then took `lineage-18.1-20261101-UNOFFICIAL-checkers.zip` with the same sideload flow (install took 127 s). The bundled Linux `bin/fastboot` in the checkers zip is byte-identical to crown's, and the emulator confirms this script sends the same command sequence and payload bytes to a checkers unit.

The device had never been set up or connected to Wi-Fi before the unlock.

**Echo Show 5 2nd gen (cronos), 2026-12-07 (reported in [issue #3](https://github.com/DavidClawson/fastbrick-mac/issues/3)).** Model C76N8S family, July 2024 LK (`44072a3-20240709_162755`), amonet-cronos v2.0.2, Apple Silicon Mac. The reporter pinned the zip's `fastbrick.img` sha256 (`8217adc6…dcb20`) locally; the payload was accepted, the device went silent after the download (no `FAIL` reply), and the exploit fired on attempt 1. The unlock took about 10 to 20 seconds, then the device rebooted into TWRP on its own. The reporter backed up Fire OS, then installed LineageOS, and everything worked. The unit was on Fire OS NS6573/7595N, so this says nothing about later builds such as NS65751/8892. The hash is now pinned here. The zip's `profile.sh` ships a single payload, so pre-2024 LKs use the same image — but only the 2024 LK has a hardware-verified run so far.

## Credits and license

The exploit is by **k4y0z** and **r0rt1z2** and contributors; see the XDA threads for [crown](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-8-1st-gen-2019-crown.4766687/), [checkers](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-5-1st-gen-2019-checkers.4762900/) and [cronos](https://xdaforums.com/t/unlock-root-twrp-unbrick-amazon-echo-show-5-2nd-gen-2021-cronos.4772596/). This repository contains only an independent macOS client implementation. It is not affiliated with, endorsed by, or supported by Amazon, amonet, or XDA. No firmware, payload, or device-unique data is distributed here.

Licensed under the MIT License — see [LICENSE](LICENSE) and [NOTICE](NOTICE).
