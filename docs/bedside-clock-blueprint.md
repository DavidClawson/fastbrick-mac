# Blueprint: a bedside alarm clock for an unlocked Echo Show

After unlocking an Echo Show 8 1st gen and installing LineageOS, we built a single-purpose bedside alarm clock app for it. This is a description of what worked, written so you (or your AI coding agent) can build your own version, not a finished app to install. It's about 1,900 lines of Kotlin in total, and every piece below was tested on real hardware. The same build also runs on the Echo Show 5 1st gen, and its clock fits that screen without changes.

## What it does

- **Home screen clock.** A large, dim clock with the date, a one-line weather summary and the next alarm. At night it turns dim red and drops to minimum backlight. It shifts a few pixels every minute so the screen doesn't burn in.
- **Gentle alarms.** Ocean, rain or brown noise fades in over a few minutes. Then a spoken greeting with the weather plays, followed by an audio track. Big Snooze and Stop buttons appear.
- **Smart-light sunrise.** Over the same fade, a Home Assistant light ramps up from off.
- **Light panel.** Tap the clock to open toggles and brightness sliders for room lights, plus a reading timer: the light stays on for the first half of the time, then fades to off over the second half.
- **Audio playlist.** Plays one track per alarm from a folder on the device, shuffled without repeats until all have played. A snoozed track picks up where it stopped.

## Stack

- Kotlin, no AndroidX, with views built in code. That keeps the APK small and builds fast on a Mac.
  - Our build: AGP 8.11, Kotlin 2.1, Gradle 8.14, compileSdk 36, targetSdk 34, **minSdk 30** (LineageOS 18.1 is Android 11 / API 30).
  - ABI is armeabi-v7a, so don't ship arm64-only native libraries.
- Settings are stored in `SharedPreferences`, with alarms as a JSON list.
- Install and update with `adb install -r` over Wi-Fi ADB (see [after-unlock.md](after-unlock.md)).
- **Commit the signing key** (or keep it somewhere safe). `adb install -r` only updates an app signed with the same key, and a key that differs between machines forces an uninstall, which wipes the settings.

## Architecture

```
ClockActivity (HOME + LAUNCHER, singleTask)   <- the home screen
   |  tap -> LightPanel (Home Assistant tiles, reading timer)
   |  gear -> SettingsActivity
Scheduler.reschedule()  -- AlarmManager.setAlarmClock(next alarm or snooze)
   -> AlarmReceiver -> startForegroundService(AlarmService)
        AlarmService (foreground, mediaPlayback, partial wakelock)
          - noise generator (AudioTrack), fade-in
          - greeting TTS rendered in a background thread
          - Home Assistant light ramp in a background thread
          - queue: greeting -> track, noise ducked underneath
          - full-screen intent -> RingActivity (Snooze / Stop)
BootReceiver (BOOT_COMPLETED, TIME_SET, TIMEZONE_CHANGED, MY_PACKAGE_REPLACED) -> reschedule
```

Lessons from building it:

- **Use `AlarmManager.setAlarmClock`**, not `setExact`. It fires reliably from deep idle, and Android shows the alarm icon. Schedule only the *next* alarm, and reschedule whenever an alarm fires, settings change, the device boots, the time changes or the app updates.
- **Force-stopping the app clears its alarms.** So does installing a new build over adb with a force-stop. Call `reschedule()` in the home activity's `onCreate` as well, so the next alarm always comes back.
- **A single snooze slot:** store `snoozeUntil` in prefs and treat it as one more candidate in "next alarm" (we use id `-1`). One-shot alarms (no repeat days) switch themselves off when they fire.
- **Alarm audio** uses `AudioAttributes.USAGE_ALARM` and sets the alarm stream's volume, so media volume or Do Not Disturb doesn't mute it.
- **Full-screen intent vs heads-up notification:** if your own activity is already in front (the clock is the home screen, so it usually is), post the foreground notification on a quiet channel. A heads-up notification would otherwise cover the ring screen.
- **Procedural noise** beats shipping audio files:
  - Generate it with xorshift white noise, a pink-noise filter (Paul Kellet's) and a brown-noise integrator.
  - **Ocean:** a slow wave envelope on pink/brown noise. **Rain:** hiss plus random droplets.
  - Fade in decibels (−45 dB to 0 dB), not linearly, or the start sounds abrupt.
  - Smooth the gain per sample to avoid zipper noise.

## Weather and spoken greeting

- **Weather:** [Open-Meteo](https://open-meteo.com/) needs no API key. Use its geocoding endpoint once to turn a city or ZIP code into latitude and longitude, then fetch `current` plus `daily` (`forecast_days=2`).
  - For the clock line, show tomorrow's high and low after about 6 PM.
  - Refresh every 20 minutes, retry about 5 minutes after a failure, and keep showing the last good value.
- **Greeting:** build a short script along the lines of *"Good morning, Name. It's 6:00 on Tuesday, December 1st. Right now it's 31 degrees and overcast…"*, then render it to MP3 with a text-to-speech API. We used OpenAI's `/v1/audio/speech` with `gpt-4o-mini-tts` and a "calm, unhurried" instruction, falling back to `tts-1`.
  - Render it while the noise is fading in, wait for it with a timeout, and skip it if it fails. The alarm must never depend on the network.
  - Keep the API key in the app's settings on the device, never in source.

## Home Assistant lights

- Use the REST API with a long-lived access token: `POST /api/services/light/turn_on` with `brightness_pct`, and `GET /api/states/<entity_id>`.
- **Android 11 can't resolve `homeassistant.local`.** Use the IP address (and reserve it on the router).
- **Plain-http Home Assistant needs `android:usesCleartextTraffic="true"`** in the manifest. Otherwise requests fail silently.
- **Ramp brightness yourself** in steps (we used 10-second steps with a quadratic ease) instead of Home Assistant's `transition`. Some Z-Wave dimmers (a Jasco/GE one in our case) handle `transition` badly: they overshoot to near full brightness and report stale levels.
- A light that's too bright at its lowest level ruins a sunrise. Let the user pick which lights the alarm uses, separate from the lights shown in the panel.

## Display on this hardware

- `FLAG_KEEP_SCREEN_ON` plus window `screenBrightness` give you day and night brightness levels. Brightness 0 is the panel's dim floor, which is still visible in a dark room. Use red text on black at night.
- Avoid colour emoji at night. They render at full brightness and don't take on your text colour. Use plain text labels.
- Set the app as home (`cmd package set-home-activity`), and turn off the lock screen and screensaver (commands in [after-unlock.md](after-unlock.md)).
- Size text in `sp`/`dp`, and test on both screens. 960×480 at 195 dpi is about 790×395 dp; 1280×800 at 213 dpi is about 960×600 dp.

## Debugging tips

- **Edit settings without a UI** on a debug build:
  ```sh
  adb shell run-as <pkg> cat shared_prefs/<name>.xml
  ```
  To write them, use `run-as` to copy an edited file back, then force-stop the app, then re-arm its alarms with `am broadcast -n <pkg>/.BootReceiver`.
- **Add a "Test alarm" button** that runs the whole sequence with a 15-second fade. You'll use it constantly.
- **Read logs over Wi-Fi:** `adb logcat -s <YourTag>`.
