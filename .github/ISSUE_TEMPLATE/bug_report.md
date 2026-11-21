---
name: Something didn't work
about: Report a failed run on a real device
title: ''
labels: ''
assignees: ''
---

**Please redact serial numbers and any personal data from logs.**

- Device: Echo Show 8 1st gen (CROWN)? How do you know?
- Fire OS / LK build string (`fastboot getvar lk_build_desc`):
- Payload sha256 (`shasum -a 256 bin/fastbrick.img`):
- amonet package version:
- macOS version and chip (Intel / Apple Silicon):
- Python version and pyusb version:
- Output of `python3 fastbrick_mac.py --amonet <dir> --dry-run`:
- Full `-v` log of the failed run:

**What happened, and what did the device do afterwards?** (Did it stay in fastboot, drop off USB, show the countdown, or reboot?)
