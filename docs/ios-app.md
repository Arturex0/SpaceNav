# SpaceNav for iPhone

The iPhone app connects to the ground station over its Wi-Fi network, the same way the desktop app does. **It is in development:** this page describes what works today. The full plan, with what an iPhone can and can't do (no USB to the boards), is in [ios-app-plan.md](ios-app-plan.md).

| Works today | Coming |
|---|---|
| Finds ground stations on the network, or connects by address | Recording and replay on the phone (phase 6) |
| Live vehicle dashboard: flight state, GPS, battery with time left, faults, link quality | |
| Live plots, a map of the flight, and a recovery arrow from your phone to the rocket | |
| The antenna tracker: follow, jog, point, home, calibrate north (with the phone's compass), stop and emergency stop | |
| Commands to the rocket, slide to arm / slide back to disarm, a toast and haptics for every action | |
| Station status, the modem's radio settings, the station's position, restarts | |
| Frame and event log; reconnects by itself after a Wi-Fi dropout and catches up | |

## What you need

- A Mac with **Xcode** (26.5 is what it's built with). Xcode's iOS simulator is enough to try it.
- To put it on your own iPhone: an Apple ID added in Xcode (Xcode → Settings → Accounts). A free account works, but the app stops opening after 7 days and has to be installed again. The paid Apple Developer Program removes that limit.

If `xcodebuild` says it "requires Xcode, but active developer directory ... is a command line tools instance", point the command-line tools at Xcode once:

```bash
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
```

## Run it

**In Xcode:** open `ios/SpaceNav.xcodeproj`, pick an iPhone simulator (or your phone) at the top, press ▶.

```bash
open ios/SpaceNav.xcodeproj
```

**On your iPhone:** see [Install it on your iPhone](#install-it-on-your-iphone) below.

**From the command line** (simulator build, no signing):

```bash
xcodebuild -project ios/SpaceNav.xcodeproj -scheme SpaceNav -destination 'generic/platform=iOS Simulator' build CODE_SIGNING_ALLOWED=NO
```

## Install it on your iPhone

The app isn't on the App Store; you build it with Xcode and Xcode installs it on your phone. You need your iPhone, its USB cable, and an Apple ID. Do steps 1-4 once.

1. **Add your Apple ID to Xcode.** Xcode → Settings… → **Accounts** → **+** → Apple Account, and sign in. A normal (free) Apple ID shows up as "*Your Name* (Personal Team)".
2. **Connect the iPhone** by cable and unlock it. When it asks "Trust This Computer?", tap **Trust** and enter its passcode.
3. **Turn on Developer Mode on the iPhone.** Settings → Privacy & Security → **Developer Mode** → on. The phone restarts; after it starts, unlock it and tap **Turn On**. (The Developer Mode switch only appears after the phone has been connected to a Mac running Xcode, so do step 2 first. If it still isn't there, open `ios/SpaceNav.xcodeproj` and pick the phone as in step 5; that makes it appear.)
4. **Set up signing in the project.** Open the project:

   ```bash
   open ios/SpaceNav.xcodeproj
   ```

   In the left sidebar click **SpaceNav** (the blue project icon), then the **SpaceNav** target, then the **Signing & Capabilities** tab:
   - leave **Automatically manage signing** ticked
   - **Team:** pick your Personal Team
   - **Bundle Identifier:** change `space.spacenav.app` to something only you use, such as `com.yourname.spacenav`. Every app identifier must be unique across all Apple developers, and Xcode shows a red error here until it is.

5. **Run it on the phone.** At the top of the Xcode window, click the device name next to "SpaceNav" and choose your iPhone, then press **▶** (or ⌘R). The first time takes a few minutes while Xcode prepares the phone. The app opens on the phone when it's done.
6. **Trust yourself as a developer (first time only).** If the phone says "Untrusted Developer", go to Settings → General → **VPN & Device Management**, tap your Apple ID under Developer App, and tap **Trust**. Then open SpaceNav from the home screen.
7. When the app asks to **find devices on your local network**, tap **Allow**. Join **SpaceNav-GS** in the phone's Wi-Fi settings and connect (below).

**After that:** to update the app after pulling new code, plug the phone in (or use Wi-Fi, below) and press ▶ again. Your settings are kept.

**Without the cable:** with the phone plugged in once, open Window → **Devices and Simulators**, select the phone and tick **Connect via network**. From then on Xcode can install over Wi-Fi when the Mac and the phone are on the same network (not while the phone is on SpaceNav-GS and the Mac isn't).

**With a free Apple ID** the installed app stops opening after **7 days**; press ▶ in Xcode again to renew it for another 7 days. A free account can also have at most 3 such apps on a phone. The paid **Apple Developer Program** (99 USD a year) makes installs last a year and lets you share the app with others through **TestFlight**. Nothing in the project needs to change for that, only the Team.

Don't commit your Team and bundle identifier change if others use the repo with their own accounts; or do, if it's only you. Both are in `ios/SpaceNav.xcodeproj/project.pbxproj`.

### Local Network permission

The first time it starts, iOS asks whether SpaceNav may find devices on your local network. Say **Allow**: without it the app can't see or reach the ground station. If you said no, turn it on in Settings → Privacy & Security → Local Network → SpaceNav. The app tells you when this is the problem.

### Joining the ground station's network

Join **SpaceNav-GS** in the iPhone's Wi-Fi settings ([ground-station.md](ground-station.md)). iOS warns that it has no internet; that's expected. Your phone keeps using mobile data for the internet while it talks to the station over Wi-Fi. Being on SpaceNav-GS is also what allows you to send commands, exactly as for a laptop.

## Using it

**Connecting.** The first screen lists the ground stations it finds on the network. Tap one, or type an address and press **Connect** (on SpaceNav-GS the station is `192.168.4.1`; the app remembers the last one). If the station can't be reached you get the reason and **Try again**.

Once connected there are five tabs:

| Tab | Shows |
|---|---|
| **Vehicle** | The flight state in large letters and when the rocket was last heard (red after 10 s of silence), then position (with **Show on the map**), flight values, system health (battery, faults, temperature, log space), link quality (signal, SNR, margin, lost frames, with **Frames and events**: the last 500 frames received and the flight events) and, after landing, the recovery summary. With more than one vehicle, a picker at the top. |
| **Plots** | One chart per quantity: altitude above the pad and altitude above sea level (each with both the GPS and the barometer, the barometer dashed, with both values shown above the chart), vertical speed, axial acceleration, link margin (with the comfortable / marginal / frames-lost lines), signal strength, battery and temperature. Each shows its latest value large; charts with no data yet are hidden. Pick the time window (1 min, 5 min, 15 min, all). **Drag on any chart** to read every chart at that moment; let go to go back to live. |
| **Map** | The rocket's track (orange), the rocket (coloured by flight state, pulsing), the station and you. At the bottom, the **recovery card**: a big arrow that points to the rocket as you turn the phone (it uses the compass), the distance and direction from you ("1.1 km, NE, 48° from you"), the flight state, altitude and how old the fix is, plus **Buzzer on / off** and **Fit** (show everything). Top right: your position, **follow the rocket** (the map keeps it centred until you move the map yourself) and satellite / map. The arrow and distance only need GPS, so they work in the field without internet; the map itself needs tiles (open the Map tab once at the field while you have signal, or before you leave). |
| **Control** | A grid of command tiles: Ping, Status, Identity, Buzzer on/off, Save config; **Camera on / Camera off**, with a line underneath showing whether the rocket reports the camera on (from its last STATUS); and Restart vehicle (asks first). Vehicle settings: beacon interval, sensor reset, switching the rocket's radio (asks first), or any command typed as for `spacenav command` (the keyboard hides with the button above it, by scrolling, or after sending). Then **Arm** (below), and a log of everything sent from this phone with the answer (OK, REFUSED_STATE…) and how many tries it took. Greyed out when this phone may only watch. |
| **Station** | At the top, the **Antenna tracker** (its state and where it points; tap it for the tracker screen, below). Then the station's name, whether you may command, its vehicle key, clock source, recording, connected clients; the modem and its radio counters; the station's GPS position; azimuth, elevation and range to the vehicle; notices such as reconnections. Below that, **modem controls** (the station's own modem: profile, auto-follow, TX power, reset counters, restart), **Station position…** (type it, or take this phone's location when the station has no GPS fix) and **Restart station service…**. |

### The antenna tracker

Station tab → **Antenna tracker**. **Stop** (smooth) and **EMERGENCY STOP** (stop at once, motors off) are pinned to the bottom of the screen, so they're always one tap away whatever you've scrolled to, and messages never cover them.

| Part | What it does |
|---|---|
| Status | A top-down dial of where the antenna points (the dot moves toward the centre as it looks higher), the state (IDLE, MOVING, HOMING, DISABLED, FAULT with the reason in words), "Points at 204.5° SW, 12.0° up" (a sky direction, using the north calibration), Motors / Homed / Drivers checks, the speed, and the mount's angles and target. Every line stays in place (only the values change), so nothing jumps while it moves or follows. |
| Follow | **Follow vehicle N**, then what it's aiming at, or what it's waiting for (no station position, no recent fix…). **Stop following**. Any manual move also stops following. |
| Jog | Pick a step (0.5° to 45°), then **Left / Right** (azimuth, seen from above) or **Tilt − / Tilt +** (0° is straight up, ±90° the horizons). Only with the motors on. |
| Point at a direction | Type an azimuth (from true north) and an elevation above the horizon, or **Point at vehicle N now** (the station's current direction to it) |
| Setup | **Motors** switch (on also clears an E-stop or a fault), **Home elevation**, **Calibrate north**, **Restart tracker…** |

**Calibrating north:** turn the mount's front toward something whose true azimuth you know and type it next to *Front faces*. Or hold the phone with its top pointing the same way as the mount's front and tap **Phone …°** to take the compass reading (it shows its accuracy; keep the phone away from the motors and metal, and treat it as a starting point). Then **Save calibration**; the station keeps it.

When this phone may only watch, everything except the status is greyed out. The motor and driver settings (currents, gearing, speeds) stay in the desktop app.

### What every button does when you press it

Every button gives a light tap you can feel and shrinks slightly while pressed. Anything that goes to the station or the rocket then shows a **toast** above the tab bar: "Sending…" with a spinner, then a green check and the answer ("OK (1 attempt)", "Modem transmits at 14 dBm") or a red mark and the reason ("REFUSED_STATE", "no answer from the vehicle", "this phone may only watch"), with a matching success or error vibration. Tap or swipe a toast down to close it. While a command is on its way its tile shows a spinner and can't be pressed twice. Steppers and pickers tick as you change them. Values you set (beacon interval, sensor, radio profile and power) are remembered.

### Arming and disarming

Arming from the phone is protected three ways:

1. **It's off on a phone until someone turns it on**: gear icon (top left) → **Allow arming on this phone**. It stays on, also after the app restarts, until you turn it off; the Arm section says when it's on. Turn it off before handing the phone to someone else.
2. **The app checks before it lets you arm** and shows each reason it won't: not on the station's Wi-Fi, the station has no vehicle key or no modem, the rocket isn't in STANDBY, it doesn't report arm-ready (with the fault that blocks it, e.g. GPS), or its last STATUS is more than 5 s old.
3. **You slide to arm**: drag the red knob all the way to the right. While you drag, the phone rumbles more strongly and sharply the closer you get, with a click every 10 %; at the end it gives one hard thump. Letting go early springs back with a soft bump and sends nothing. Typing `arm` in the command box is refused.

The station then does the two-step arming with the rocket (ARM_REQUEST, then ARM_CONFIRM with the rocket's token), and the rocket itself still refuses unless it's ready. Once the rocket reports ARMED, the Arm section shows **slide back to DISARM**: drag the green knob from the right all the way to the left. Disarming doesn't need the "allow arming" switch, only command rights.

A coloured bar at the top appears only when something needs attention: connecting, **reconnecting** (red: the Wi-Fi dropped; it keeps trying every 2 seconds and then fills in what it missed from the station's history), catching up on history (with how many records so far; the screens fill in as it goes, and "last heard" says "catching up on history…" until it's done), or **watch only** (you're not on SpaceNav-GS, so commands will be refused). **Disconnect** (top right) goes back to the first screen. The screen doesn't lock while you're connected.

### Trying it without the hardware

`ios/SpaceNavKit/Tests/fake_station.py` runs the real station server with a fake modem and a fake rocket on your Mac. The simulator can connect to it as `127.0.0.1:8765`:

```bash
.venv/bin/python ios/SpaceNavKit/Tests/fake_station.py --port 8765 --no-stdin
```

It has an antenna tracker too, which moves at the real tracker's speeds. Add `--flight` for a whole flight on a loop (15 s on the pad, a ~950 m flight drifting north-east, then recovery beacons), which fills the plots and the map. In the simulator, set where "you" are with Features → Location → Custom Location in the Simulator app (e.g. 35.3440, −117.8120, about 400 m from the fake pad).

It needs `websockets` (the repo's `.venv` has it, see [setup.md](setup.md)). Stop it with Ctrl-C.

## Where the code is

```
ios/
  SpaceNav.xcodeproj        the Xcode project (files in SpaceNav/ are picked up automatically)
  SpaceNav-Info.plist       the few Info.plist keys that can't be build settings (Bonjour, local networking)
  SpaceNav/                 the app: SwiftUI screens (Connect, Vehicle, Control, Station, Log, App settings);
                            Feedback.swift has the haptics, the button press style and the toasts;
                            SlideToArm.swift the slide control and its haptics
  SpaceNavKit/              a Swift package with everything that isn't UI
    Sources/SpaceNavKit/
      Generated/            radio and device link codecs, written by tools/protogen - don't edit
      Wire.swift            the field reader/writer the generated code uses
      CRC32.swift           the CRC-32 both protocols use
      RadioFrame.swift      radio frame checks (length, version, CRC), like radio_frame.py
      Recording.swift       recordings / station records (the .jsonl format), like rawlog.py
      VehicleCore.swift     per-vehicle state, loss counting, dedup: the receive half of core.py
      StationClient.swift   the station's WebSocket protocol, like station/client.py
      StationSession.swift  what the screens show, kept up to date; reconnects (like StationSession in app/sessions.py)
      Formatting.swift      values to text (Fmt), like app/formatting.py
      Battery.swift         charge and time left from the voltage, like app/battery.py
      ArmCheck.swift        the pre-arm checks
      Geo.swift             position fixes, distance and bearing, chart decimation (min/max per bucket)
      Tracker.swift         the tracker's state (TrackerModel) and mount angles -> sky direction
    Tests/
      SpaceNavKitTests/     the Swift tests, and Fixtures/ (the parity recording)
      make_parity_fixture.py  writes Fixtures/
      fake_station.py       a real station server with a fake modem and rocket (tests, simulator)
  HANDOFF.md                where the work in progress stands
```

All logic goes in **SpaceNavKit**, so it can be tested on the Mac without a simulator. The app target only holds screens.

**The protocol code is generated.** After changing `schema/*.toml`, run `python3 tools/protogen/protogen.py` as usual ([developer-tools.md](developer-tools.md)); it rewrites the Swift files too, and CI's `--check` fails if they're stale. Each protocol is a namespace: `Radio.StatusMsg`, `DeviceLink.RxFrameEvt`, `Radio.MSG_STATUS`. Field names are the schema's in camelCase (`battery_mv` → `batteryMv`). Enums are small structs that also accept values the app doesn't know: `Radio.FlightState(3).description` is `"ASCENT"`, and `Radio.FaultBits(rawValue: 0x41).names` is `["IMU", "RADIO"]`.

**The phone decodes everything itself.** The station sends received radio frames raw, so `VehicleCore` has to make exactly what the Python `StationCore` makes of them. If you change `ground/spacenav_ground/core.py`, change `VehicleCore.swift` the same way and regenerate the parity fixture (below).

## Tests

```bash
swift test --package-path ios/SpaceNavKit
```

They check:

- **golden vectors:** every generated Swift codec decodes and re-encodes the vectors in `tests/vectors/*.json` (the same ones the C and Python tests use)
- **frames:** CRC-32, building and parsing frames, each rejection reason
- **formatting and battery:** the same answers as the Python originals for the same inputs
- **the station client:** against `fake_station.py` (the real server code): hello, history, live frames, a command answered by the fake rocket, refusals, and the station going away and coming back (skipped if no Python with `websockets` is found)
- **catching up:** 50 000 records (a full station history) go through, and the cost per record stays the same however much is already stored
- **geo:** distances and bearings against known values, position fixes, decimation that keeps peaks such as apogee
- **tracker:** the sky-direction maths, parsing the station's tracker status, and driving the fake station's tracker: jog (it moves), calibrate north, emergency stop and clearing it, follow
- **control:** the pre-arm checks, arming through the station (the fake rocket goes to ARMED), refused commands in the log, modem requests, reading and changing station settings
- **parity with Python:** a recording of a synthetic flight, damaged on purpose (lost frames, duplicates, bad CRCs, failed LoRa CRCs, reboots), goes through `VehicleCore`; every count and last value must equal what the Python core got

To regenerate the parity recording and the Python results (after changing `core.py` or `ground/tests/sample_recording.py`):

```bash
python3 ios/SpaceNavKit/Tests/make_parity_fixture.py
```

CI runs the Swift tests on a macOS machine.
