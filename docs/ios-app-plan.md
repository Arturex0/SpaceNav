# iPhone app (SpaceNav for iOS) - plan

Status: **phases 0-5 done** (monitoring, control, plots, map, recovery, tracker), phase 6 (recording, replay, polish) next (see [ios/HANDOFF.md](../ios/HANDOFF.md) for the live state of the work).

## Summary

- **Monitoring and control through the ground station over Wi-Fi is fully feasible** and is the whole first release. The station already serves everything on port 8765 (WebSocket + JSON, history catch-up, station-signed commands), so the phone never holds the vehicle key.
- **USB to the modem / handheld / flight computer is not possible on iPhone.** iOS gives apps no access to USB CDC serial devices; External Accessory needs MFi-certified hardware (an Apple auth chip); USB DriverKit exists only on M-series iPads and needs an Apple-granted entitlement. The Pi stays the USB host; the phone is a network client.
- A future direct link without the Pi would be **Bluetooth LE** (see Later).
- Native **Swift / SwiftUI**, no third-party dependencies. The protocol codecs are **generated from `schema/*.toml` by `tools/protogen`**, like the C and Python ones.

## Where the code lives

```
ios/
  SpaceNav.xcodeproj
  SpaceNav/                  the app: SwiftUI screens, Info.plist, assets
  SpaceNavKit/               Swift package with all logic (testable with `swift test` on the Mac)
    Sources/SpaceNavKit/
      Generated/             RadioMsgs.swift, DeviceLinkMsgs.swift (protogen output, committed)
      CRC32.swift, RadioFrame.swift, Recording.swift, VehicleCore.swift, ...
    Tests/SpaceNavKitTests/  golden vectors, Python parity check
  HANDOFF.md                 work-in-progress state for whoever picks the work up next
docs/ios-app.md              user/developer documentation (written as features land)
```

## Feasibility

| Capability | iPhone | How |
|---|---|---|
| Live telemetry, link quality, events, frames | yes | station WebSocket, decoded on the phone |
| Vehicle commands (incl. two-step arm) | yes | `command`; the station signs. Command rights come from being on SpaceNav-GS (192.168.4.0/24) |
| Modem settings (profile, TX power, auto-follow, stats, reboot) | yes | `device` requests |
| Antenna tracker (jog, home, goto, point, follow, stop, calibrate, config) | yes | `tracker` messages |
| Station status, settings, restart, clock | yes | `status`, `settings`, `station`, `set_time` |
| Find the station automatically | yes | Bonjour `_spacenav._tcp` (the Pi announces it via Avahi) |
| Record, replay `.jsonl` recordings | yes | same record format; Files / AirDrop |
| Map; distance and bearing from the phone to the rocket | yes (phone extra) | MapKit, CoreLocation heading |
| Modem / handheld / FC over USB | **no** | iOS restriction |
| Streaming while backgrounded | partly | iOS suspends the app; it reconnects with `since` and catches up from the station's history |
| Raw TX, bootloader, SSH maintenance | no | not exposed by the station on purpose |

## Architecture

```
 rocket -LoRa-> modem -USB-> Pi: spacenav-station -Wi-Fi ws://192.168.4.1:8765-> iPhone app
                                                                                 |- SpaceNavKit
                                                                                 |    generated radio codecs + CRC-32
                                                                                 |    StationClient (WebSocket, Network.framework)
                                                                                 |    VehicleCore (port of ground/spacenav_ground/core.py)
                                                                                 '- SwiftUI screens
```

The station forwards `rx_frame` records raw (hex), so the phone decodes them with the same rules as the desktop app: frame validation (length, version, CRC-32), the generated payload codecs, and per-vehicle state (dedup, sequence/boot accounting, loss ratio). It needs no command signing: the station does that.

## Tools

| | Choice |
|---|---|
| IDE / SDK | Xcode 26.5 (iOS 26.5 simulator). `sudo xcode-select -s /Applications/Xcode.app/Contents/Developer` once, or use `DEVELOPER_DIR` |
| Language / UI | Swift 6, SwiftUI, Observation |
| Networking | Network.framework: `NWConnection` + WebSocket, `NWBrowser` (Bonjour), `NWPathMonitor` |
| Plots / map | Swift Charts (with decimation), MapKit, CoreLocation |
| Alerts | haptics, UserNotifications; ActivityKit (Live Activity) later |
| Tests | Swift Testing in the package; golden vectors from `tests/vectors/*.json`; parity with the Python decoder on a recording |
| Code generation | Swift backend in `tools/protogen/protogen.py`; CI's `--check` covers it |
| Dependencies | none |

## Defaults chosen (change any time)

- **Minimum iOS 17.**
- **Signing:** builds for the simulator need none; installing on a phone needs your Apple ID team chosen in Xcode (free: installs expire after 7 days; paid: TestFlight / 1 year).
- **Arming from the phone (decided 2026-11-12):** a slide-to-arm control (and slide back to disarm) behind "Allow arming on this phone" (off by default; since 2026-11-12 it is remembered across app starts, at the user's request); arming is blocked, with the reasons shown, unless the vehicle is in STANDBY, arm-ready, heard within 5 s, and this phone may command.
- **BLE direct link:** kept on the roadmap, not started.

## Screens

1. **Connect** - discovered stations + manual address (default 192.168.4.1); connected / watch only / may command; modem state; auto-reconnect; sends the phone's time like the desktop app.
2. **Vehicle** - flight state, battery + estimate, GPS fix/sats, baro/GPS altitude, temperature, log free, faults in words, last heard, RSSI/SNR/loss; vehicle picker.
3. **Plots** - altitude, signal, motion; time window.
4. **Map / Recovery** - track, station, phone; distance + compass arrow from the phone to the rocket (works without map tiles).
5. **Commands** - ping, status, id, locate on/off, camera, beacon interval, disarm, reboot, arm (guarded); result, result name, attempts.
6. **Tracker** - live state, emergency stop, enable, home, jog, goto/point, follow, config; north calibration assisted by the phone's compass (a suggested value, ±5-10°).
7. **Station** - clock, GPS, recording, clients, uptime, pointing; modem settings; station settings incl. "use my phone's position as the station position"; restart service.
8. **Log** - events and frames.
9. **Recordings** - record to the phone, open/replay `.jsonl`, share.

The screen stays awake while connected; events trigger haptics.

## Phases

| # | Phase | Delivers | Verified by | Effort |
|---|---|---|---|---|
| 0 | Setup | `ios/` app + package, builds and runs in the simulator, local-network permission, Bonjour declaration | app launches in the simulator | ½ day |
| 1 | Protocol core | protogen Swift backend, CRC-32, frame parse, recording reader, `VehicleCore` | golden vectors pass; a recording decoded by Python and Swift gives identical results; CI `--check` | 1-2 days |
| 2 | Station link + monitoring | `StationClient` (hello, subscribe, history, record, status, reply, reconnect with `since`); Connect, Vehicle, Station screens | simulator against a station on the Mac, then the Pi | 2-3 days |
| 3 | Control | commands incl. arm flow, modem requests, settings, set_time, restart | bench: `locate on/off` with ACKs | 2 days |
| 4 | Plots + map / recovery | Charts with decimation, MapKit, compass arrow | long replay is smooth; walk test | 2-3 days |
| 5 | Tracker | tracker screen, compass-assisted north | real tracker: jog, home, follow | 1-2 days |
| 6 | Recording + polish | record/replay/share, `docs/ios-app.md`, CI `swift test` job | docs for newcomers | 1-2 days |

No station changes are required. Optional: let clients send a name so the station's log shows "iPhone".

## Later

- **BLE direct link:** a Pico W / Pico 2 W build of the handheld or modem carrying the existing device-link stream (COBS) over a BLE serial service. CoreBluetooth needs no MFi. Needs hardware (check CYW43 pins vs. RFM96 wiring), firmware and app work; the device-link Swift codecs are generated in phase 1 already.
- USB-C "network adapter" gadget (TinyUSB NCM) - unverified whether iOS accepts it; research only.
- Live Activity, iPad layout, Watch alerts.

## Risks

- Local Network permission denied -> connections silently fail; the app must detect and explain it.
- Plain `ws://` needs `NSAllowsLocalNetworking`. SpaceNav-GS has no internet; iOS warns but keeps using it for 192.168.4.x.
- Background suspension -> catch-up from the station's history (50 000 records).
- Map tiles offline in the field -> pre-load the area; the arrow view works without tiles.
- Compass near tracker motors -> north calibration is only suggested.
- The phone is one more commanding client: the station's "no coordination between clients" limitation applies.
