# After the unlock: LineageOS, ADB, and handing a device on

This picks up where `fastbrick_mac.py` stops, with the Echo Show in TWRP. Everything here was done from a Mac with Homebrew `android-platform-tools` (`adb`, `fastboot`). It was tested on an Echo Show 8 1st gen (crown) and an Echo Show 5 1st gen (checkers).

If you're an AI coding agent helping someone with one of these devices, this file and [bedside-clock-blueprint.md](bedside-clock-blueprint.md) are meant for you.

## What's on the device after the unlock

- **Bootloader:** unlocked. amonet keeps working across reboots; nothing needs re-running.
- **Recovery:** TWRP 3.7.0_9-0. Boot it with `adb reboot recovery`. For a button combo, see the device's XDA thread.
- **Fastboot after the unlock:** hold **only Volume Down** while powering on. The three-button combo you used for the unlock now brings up a MediaTek preloader port (shown on USB as "MT8163 Preloader / PWNED") instead. That's expected and isn't a brick (r0rt1z2 in the checkers thread).
- **Fire OS:** still installed until you replace it. It can't undo the unlock while TWRP is in place, but there's no reason to keep it.
- **Before you write anything, back up the device-unique partitions** from TWRP. Do this per device; they aren't interchangeable. The ones worth keeping:

  ```sh
  mkdir backup && cd backup
  for p in kb dkb lk_real tee1_real tee2_real persist boot recovery logo expdb MISC metadata; do
    adb pull /dev/block/by-name/$p $p.img
  done
  adb pull /dev/block/mmcblk0boot0 boot0.img
  adb pull /dev/block/mmcblk0boot1 boot1.img
  shasum -a 256 *.img > SHA256SUMS
  ```

  After the unlock, the by-name links `lk`, `tee1` and `tee2` point to `/dev/null`. Use the `*_real` names.

## Installing LineageOS 18.1

The unofficial LineageOS 18.1 (Android 11) builds are linked from each device's XDA thread. Use the file whose name matches your codename: `crown`, `checkers` or `cronos`. The installer refuses the wrong device (`E3004`), but check the name anyway. The zip only writes `system` and `boot`; it leaves the bootloader and TWRP alone.

From TWRP, with USB connected:

```sh
adb shell twrp format data
adb shell twrp wipe cache
adb shell twrp wipe dalvik
adb shell twrp wipe system
adb shell twrp sideload             # TWRP switches to ADB sideload mode
adb sideload lineage-18.1-<date>-UNOFFICIAL-<codename>.zip
adb reboot
```

Expect:
- `adb sideload` sits at about 47% and then prints `Total xfer: 1.00x`. That's normal and means it finished.
- The install takes about 2 minutes. To confirm it worked, look for `Updater process ended with RC=0` in `adb shell cat /tmp/recovery.log`.
- On boot you'll see the Amazon logo first (it's baked into the bootloader), then the LineageOS animation.
- There are no Google apps. You can install apps with `adb install` or an F-Droid APK.

| | Screen | Density | ABI |
| --- | --- | --- | --- |
| Echo Show 8 1st gen (crown) | 1280×800 | 213 dpi | armeabi-v7a |
| Echo Show 5 1st gen (checkers) | 960×480 | 195 dpi | armeabi-v7a |

## First boot: getting ADB back

A fresh install has USB debugging **off**, so `adb devices` shows nothing once you leave TWRP. On the device:

1. **Settings → About tablet** → scroll to **Build number** (expand *Advanced* if needed) → tap it 7 times until it says "You are now a developer!"
2. **Settings → System → Advanced → Developer options** → turn on **USB debugging**, and allow the Mac when prompted (tick "Always allow").
3. In the same menu, turn on **Rooted debugging** if you want Wi-Fi ADB to survive reboots (next section).

**Clock gotcha:** with no network the clock may be weeks off, and TLS connections then fail, so Wi-Fi looks broken. Connect Wi-Fi and leave *Settings → System → Date & time → Use network-provided time* on. Don't run `settings put global auto_time 0`; it turns network time off, and you can't set the clock with `date` over ADB anyway.

## Wi-Fi ADB

```sh
adb tcpip 5555
adb connect <echo-ip>:5555
```

This lasts until the next reboot. To make it permanent (needs *Rooted debugging*):

```sh
adb root
adb connect <echo-ip>:5555
adb shell setprop persist.adb.tcp.port 5555
```

Notes:
- If `adb connect` later fails with "No route to host" even though the Echo is up, the problem is usually the Mac's adb server. Run `adb kill-server` and connect again.
- Reserve a DHCP address for the Echo on your router so the IP doesn't change.
- Anyone on your network can reach an open ADB port. Turn this off on a device you give away (below).

## Using it as an always-on display

Handy `adb shell` settings for a kiosk, clock or dashboard:

```sh
cmd package set-home-activity <your.package>/.YourActivity   # your app becomes the home screen
locksettings set-disabled true                               # no lock screen
settings put system screen_off_timeout 1800000               # 30 min; your activity can also keep the screen on
settings put secure screensaver_enabled 0
settings put secure doze_enabled 0
```

There's a worked example in [bedside-clock-blueprint.md](bedside-clock-blueprint.md): an alarm clock app that's also the home screen.

## Handing a device on (sale or gift)

Leave it on LineageOS with TWRP, but without your accounts or debug access:

1. Uninstall your own apps: `adb uninstall <package>`. A home-screen override goes away when its app is uninstalled.
2. Turn off Wi-Fi ADB: `adb shell setprop persist.adb.tcp.port ""`. Also turn off *Rooted debugging*, *USB debugging* and *Developer options*.
3. **Settings → System → Advanced → Reset options → Erase all data (factory reset).** This wipes Wi-Fi passwords and app data. LineageOS and TWRP stay, so the next owner starts at the setup wizard.
4. Keep the partition backup you made before installing LineageOS. Only that backup can restore Fire OS, and it's specific to that unit, so pass it on if the new owner might want Fire OS back.

For a listing, something like this sets expectations: *"Bootloader unlocked, running LineageOS 18.1 (Android 11) with TWRP recovery. No Alexa, no Amazon account, no Google apps."*
