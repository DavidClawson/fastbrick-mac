# AGENTS.md

Instructions for AI coding agents working in this repository.

## What this repo is

An unofficial **macOS** Python client for the amonet `fastbrick` bootloader
unlock on the **MT8163 Echo Shows**: Echo Show 8 1st gen (2019, "crown"),
Echo Show 5 1st gen (2019, "checkers") and Echo Show 5 2nd gen (2021,
"cronos"). It speaks fastboot over USB/pyusb (or TCP for testing). It
**unlocks the bootloader** — it does not install Android. The exploit payload
(`fastbrick.img`; checkers also ships `fastbrick-20240709.img` for July-2024
LK builds) is NOT in this repo.

`KNOWN_IMAGES` pins crown v2.0.2 and both checkers v2.0.2 payloads (crown
and checkers have each unlocked a real unit; see README "Tested devices").
The cronos payload must be pinned the same way after verifying it — until
then the script refuses it.

## Layout

- `fastbrick_mac.py` — the client (transport, preflight, exploit sequence)
- `tests/fake_fastboot.py` — TCP emulator of the device bootloader (poses as
  crown/checkers/cronos via its 6th CLI argument)
- `tests/test_fastbrick.py` — regression tests (harmless fixture image)
- `README.md` — user-facing setup, warnings, scope
- `NOTICE` / `LICENSE` — attribution (k4y0z, r0rt1z2) and MIT license

## Development commands

Run from the repo root:

```sh
python3 -m pip install -r requirements.txt      # brew install libusb first
python3 -m unittest discover -s tests -v        # all tests, no device needed
python3 -m py_compile fastbrick_mac.py tests/*.py
```

Use the venv at `/Users/david/Projects/echo/.venv/bin/python` if the system
Python lacks pyusb. Clean up `__pycache__/` before committing.

## Rules — do not break these

1. **Never add binary artifacts.** No `*.img`, `*.bin`, `*.zip`, firmware,
   device backups, or payloads. `.gitignore` enforces this; keep it that way.
   Link to the XDA thread instead of vendoring the payload.
2. **Never test against real hardware.** All automated verification uses the
   TCP emulator and the harmless fixture image. The real exploit rewrites the
   bootloader and can permanently brick a device if interrupted.
3. **Keep the safety guards intact.** Do not remove or weaken: the `KNOWN_IMAGES`
   sha256 pin, preflight product/unlock-status/LK-build-year checks,
   oversized-payload check, `--dry-run`, `payload_sent` reset per attempt, the
   `SENT` state (never re-send the payload), bounded `MAX_ATTEMPTS`, or the
   `--yes`-only-with-`--tcp` restriction. These exist because the tool runs on
   people's real devices.
4. **`--yes` on real hardware is forbidden by design.** Only TCP test mode may
   skip the confirmation prompt.
5. **Match the captured wire sequence.** Changes to `attempt()` must preserve
   the command order used by the upstream 2018 Linux fastboot; modern Homebrew
   fastboot refuses the intentionally oversized payload, so we do not switch to
   it.

## Conventions

- Python 3.8+, stdlib + `pyusb` only. No new runtime dependencies without a
  good reason (and update `requirements.txt` if you do).
- Keep terminal color helpers (`RED`/`YELLOW`/`GREEN`/`RESET`) consistent.
- When adding behavior, add an emulator-based regression test in
  `tests/test_fastbrick.py` covering both `hang` and `crown` modes where
  relevant.
- Update `README.md` if user-facing behavior or warnings change.

## Repo

Public GitHub repo: `DavidClawson/fastbrick-mac` (default branch `main`, formerly
`amonet-crown-macos` — that URL redirects). The XDA threads and upstream amonet are
credited in `NOTICE` and `README.md`.
