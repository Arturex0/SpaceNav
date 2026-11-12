# SpaceNav for iPhone

The iPhone app connects to the ground station over its Wi-Fi network, the same way the desktop app does. **It is in development:** this page describes what works today. The full plan, with what an iPhone can and can't do (no USB to the boards), is in [ios-app-plan.md](ios-app-plan.md).

| Works today | Coming |
|---|---|
| Finds ground stations on the network, or connects by address | Commands and modem settings (phase 3) |
| Live vehicle dashboard: flight state, GPS, battery with time left, faults, link quality | Plots, map and recovery arrow (phase 4) |
| Station status: clock, modem, GPS, recording, where to point, tracker | Tracker control (phase 5) |
| Frame and event log | Recording and replay on the phone (phase 6) |
| Reconnects by itself after a Wi-Fi dropout and catches up on what it missed | |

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

**On your iPhone:** connect it by cable, pick it at the top of the Xcode window, and in the SpaceNav target's **Signing & Capabilities** tab choose your **Team**. If Xcode says the bundle identifier is taken, change `space.spacenav.app` to something of your own. The first time, the phone asks you to trust the developer: Settings → General → VPN & Device Management.

**From the command line** (simulator build, no signing):

```bash
xcodebuild -project ios/SpaceNav.xcodeproj -scheme SpaceNav -destination 'generic/platform=iOS Simulator' build CODE_SIGNING_ALLOWED=NO
```

### Local Network permission

The first time it starts, iOS asks whether SpaceNav may find devices on your local network. Say **Allow**: without it the app can't see or reach the ground station. If you said no, turn it on in Settings → Privacy & Security → Local Network → SpaceNav. The app tells you when this is the problem.

### Joining the ground station's network

Join **SpaceNav-GS** in the iPhone's Wi-Fi settings ([ground-station.md](ground-station.md)). iOS warns that it has no internet; that's expected. Your phone keeps using mobile data for the internet while it talks to the station over Wi-Fi. Being on SpaceNav-GS is also what allows you to send commands, exactly as for a laptop.

## Using it

**Connecting.** The first screen lists the ground stations it finds on the network. Tap one, or type an address and press **Connect** (on SpaceNav-GS the station is `192.168.4.1`; the app remembers the last one). If the station can't be reached you get the reason and **Try again**.

Once connected there are three tabs:

| Tab | Shows |
|---|---|
| **Vehicle** | The flight state in large letters and when the rocket was last heard (red after 10 s of silence), then position, flight values, system health (battery, faults, temperature, log space), link quality (signal, SNR, margin, lost frames) and, after landing, the recovery summary. With more than one vehicle, a picker at the top. |
| **Station** | The station's name, whether you may command, its vehicle key, clock source, recording, connected clients; the modem and its radio counters; the station's GPS position; azimuth, elevation and range to the vehicle; the antenna tracker; notices such as reconnections. |
| **Log** | The last 500 frames received (newest first, with signal and a one-line summary), or the flight events. |

A coloured bar at the top appears only when something needs attention: connecting, **reconnecting** (red: the Wi-Fi dropped; it keeps trying every 2 seconds and then fills in what it missed from the station's history), catching up on history, or **watch only** (you're not on SpaceNav-GS, so commands will be refused). **Disconnect** (top right) goes back to the first screen. The screen doesn't lock while you're connected.

### Trying it without the hardware

`ios/SpaceNavKit/Tests/fake_station.py` runs the real station server with a fake modem and a fake rocket on your Mac. The simulator can connect to it as `127.0.0.1:8765`:

```bash
.venv/bin/python ios/SpaceNavKit/Tests/fake_station.py --port 8765 --no-stdin
```

It needs `websockets` (the repo's `.venv` has it, see [setup.md](setup.md)). Stop it with Ctrl-C.

## Where the code is

```
ios/
  SpaceNav.xcodeproj        the Xcode project (files in SpaceNav/ are picked up automatically)
  SpaceNav-Info.plist       the few Info.plist keys that can't be build settings (Bonjour, local networking)
  SpaceNav/                 the app: SwiftUI screens (Connect, Vehicle, Station, Log)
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
- **parity with Python:** a recording of a synthetic flight, damaged on purpose (lost frames, duplicates, bad CRCs, failed LoRa CRCs, reboots), goes through `VehicleCore`; every count and last value must equal what the Python core got

To regenerate the parity recording and the Python results (after changing `core.py` or `ground/tests/sample_recording.py`):

```bash
python3 ios/SpaceNavKit/Tests/make_parity_fixture.py
```

CI runs the Swift tests on a macOS machine.
