# iPhone app - work in progress (handoff)

Read this first if you are picking up the iPhone app work. Keep it current:
update it at every milestone and before pausing.

Last updated: 2026-11-12, end of phase 4.

## Context

- Plan: [docs/ios-app-plan.md](../docs/ios-app-plan.md) (phases, screens, decisions). User docs: [docs/ios-app.md](../docs/ios-app.md).
- Station protocol (what the app speaks): [docs/ground-station-service.md](../docs/ground-station-service.md#the-protocol). Reference client: `ground/spacenav_ground/station/client.py`, `station/protocol.py`; the desktop app's use of it: `ground/spacenav_ground/app/sessions.py` (StationSession).
- Repo rules (from the user): commit and push to master after changes; update docs/ after major changes, written for newcomers. `tools/gs_sync.sh` only matters when ground/ Python code changes.
- Defaults chosen without the user's answer (they can change them): iOS 17 minimum; bundle id `space.spacenav.app`; no signing team set (simulator builds need none); arming DECIDED by the user: slide-to-arm behind 'Allow arming on this phone' (off by default, PERSISTED across launches since the user asked), blocked with reasons unless pre-checks pass (ArmCheck.swift); BLE direct link only on the roadmap.

## Toolchain notes

- `xcode-select` points at Xcode 26.5 (switched 2026-11-11), so plain `xcodebuild` / `swift` work; the `DEVELOPER_DIR=...` prefixes below are no longer needed.
- Package tests: `DEVELOPER_DIR=... swift test --package-path ios/SpaceNavKit` (7 tests, all pass).
- App build: `DEVELOPER_DIR=... xcodebuild -project ios/SpaceNav.xcodeproj -scheme SpaceNav -destination 'generic/platform=iOS Simulator' -derivedDataPath <scratch>/dd build CODE_SIGNING_ALLOWED=NO`
- Simulator: iPhone 17 Pro (iOS 26.5). The simulator on this Mac sees the real Pi station by Bonjour when the Mac is on its network.
- The .xcodeproj was written by hand (objectVersion 77, synchronized folder `SpaceNav/`, local package `SpaceNavKit`). New files in `ios/SpaceNav/` are picked up without editing the project.

## Done

- Phase 0: `ios/` project; app builds and runs in the simulator; Bonjour browse of `_spacenav._tcp` (found "SpaceNav ground station on spacenav-gs"); Local Network usage string, NSBonjourServices, NSAllowsLocalNetworking.
- Phase 1: Swift backend in `tools/protogen/protogen.py` (`gen_swift`) -> `ios/SpaceNavKit/Sources/SpaceNavKit/Generated/{Radio,DeviceLink}Msgs.swift`; `Wire.swift`, `CRC32.swift`, `RadioFrame.swift`, `Recording.swift` (JSONValue, Record, replay), `VehicleCore.swift` (port of core.py receive side); tests: golden vectors (both protocols), frame checks, Python parity on a damaged recording (`Tests/make_parity_fixture.py`).
- CI: `ios` job (macos-15) runs `swift test`. Docs: ios-app.md, ios-app-plan.md, README and developer-tools links.

## Phase 2 progress

- Done in SpaceNavKit: `StationClient.swift` (URLSessionWebSocketTask actor; hello/subscribe/history/record/status/tracker_status/modem/reply; request/command/device/setTime), `StationSession.swift` (@MainActor @Observable model: connection state, reconnect every 2 s with `since`, VehicleModel per vehicle with latest frames + series, events, frames, set_time on connect), `Formatting.swift` (Fmt), `Battery.swift`.
- Tests: `StationTests.swift` runs `Tests/fake_station.py` (real Station server + fakes) - connect, decode, ping command, error kinds, drop + reconnect. 17 tests pass.
- App screens done: `ConnectView` (Bonjour list resolved via NWConnection to host:port, manual address in @AppStorage), `MainView` tabs Vehicle / Station / Log with `ConnectionBanner`, `ConnectionFailedView`. iOS 17 target, so `.tabItem` not `Tab(...)`.
- Verified in the simulator against the real Pi (Bonjour -> 192.168.4.1:8765, vehicle 1 live in STANDBY, station status, pointing, tracker, frames). Commands from the UI not built yet (phase 3); the kit's `StationSession.command` is tested.
- CI ios job installs websockets so the station tests run there; not verified (no `gh` here).
- Simulator screenshots lag one action behind - take a second screenshot to see the result of a tap.

## Phase 3 (done)

- Kit: `ArmCheck.swift` (pre-arm blockers), `StationSession.run(vehicle:words:)` / `perform(label:type:fields:)` / `noteLocally` with `commandLog`; JSONValue literals. `fake_station.py` now sends an arm-ready STATUS (GPS fix, 2S battery) and ARMED after arming.
- App: `ControlView` (Control tab: command grid, vehicle settings, typed command, Arm section, log), `SlideToArm.swift` (SlideToConfirm), `AppSettingsView` (gear, top left; allowArming reset in `SpaceNavApp.init`), `StationControls.swift` (modem controls, station position with CoreLocation one-shot `PhoneLocation`, restart service). NSLocationWhenInUseUsageDescription added to the pbxproj build settings.
- Tests: 22 pass (ControlTests: arm via station, refusals, set_profile, settings read/write, restart refused by the fake). The shared fake modem (ground/tests/fakes.py) doesn't implement SET_TX_POWER, so that's not covered by tests.
- Verified in the simulator: against the fake station - ping, half slide springs back without sending, full slide arms (ARMED shown, control replaced by the blocker); against the real Pi - ping to vehicle 1 OK (1 attempt). The real rocket was NOT armed.
- Known: catching up on a long station history (~50k records) takes a few seconds on the main actor and the Vehicle tab shows "No vehicle heard yet" meanwhile; decode history off the main actor (phase 4, plots will need it too).

## Phase 3 polish (done, after user feedback)

- Disarm is a slide-back control in the Arm section (no button in the grid); shown when the vehicle reports ARMED; needs command rights only.
- Every action: press haptic + scale animation (`PressableStyle`), toast with pending → success/failure and notification haptic (`Toaster` in Feedback.swift, injected with `.environment`, shown by `.toasts()` on the TabView). `StationSession.run/perform` now return the finished `CommandLogEntry` (with `result` / `reply`).
- Slide haptics (`SlideHaptics`): Core Haptics continuous rumble with intensity ~p² and rising sharpness, plus impact detents every 10 %; rigid thump at the end, soft bump on cancel. Haptics can't be felt in the simulator - unverified on a device.
- Keyboard: keyboard toolbar button (keyboard.chevron.compact.down), `.scrollDismissesKeyboard(.interactively)`, unfocus on send. Verified in the simulator with the software keyboard on.
- allowArming persists (resetForLaunch removed); beacon/sensor/radio values in @AppStorage.
- Command grid redesigned: 3-column equal tiles (icon over label, tinted rounded rects), full-width red Restart tile; `CommandTile` in ControlView.swift.
- fake_station.py: DISARM now returns the fake rocket to STANDBY.
- Simulator screenshots via the tool lag; `xcrun simctl io booted screenshot <file>` right after an action is reliable.

## Phase 4 (done)

- Catch-up speed: `ingest` mutates vehicles in place (was copying every series per record: 20 s for 50k records in debug); series/track trim in batches (`Series.slack`); frame-log text only for kept rows; `Task.yield()` between station chunks so screens fill progressively; `recordsReceived` shown in the banner. 50k records: ~7.7 s debug, ~1.5 s release on the Mac. Test: IngestTests (cost per record must stay flat).
- Kit: `VehicleModel.track` (TrackPoint) + `position`; series "margin", "temperature"; `Geo.swift` (PositionFix, distance, bearing, compassPoint, formatDistance, `StationSession.stationPosition`, `Decimate.minMax`). GeoTests.
- App tabs: Vehicle, Plots, Map, Control, Station (`AppTab`, @SceneStorage). Log moved under Vehicle (NavigationLink "Frames and events"); Vehicle links to the map and plots.
- `PlotsView`: one card per quantity, empty ones hidden, window picker (@AppStorage), shared scrub via `chartXSelection` across all cards, min/max decimation to ~600 points.
- `RecoveryMapView`: track polyline, station, pulsing vehicle badge, user location; frames everything once (fitAll) when the phone's position arrives; follow mode (stops on manual pan); satellite toggle; `RecoveryCard` with compass arrow (CLHeading true heading, continuous angle), distance/bearing, buzzer on/off, Fit. Toasts lift above the card (`Toaster.bottomInset`).
- fake_station.py `--flight`: loops pad / flight / recovery beacons.
- Verified in the simulator against the fake flight (plots, map, recovery card, buzzer toast) and the real Pi (progressive catch-up). Compass arrow rotation and haptics need a real phone - unverified.

## Next: phase 5 (tracker)

1. Tracker tab or section: live state from `session.tracker` (tracker_status: status fields az/el/targets/state/fault/flags, follow, follow_note, flipped, aim), big emergency stop (`tracker` action `stop` {emergency: true}), enable, home, jog az/el (step picker), goto/point, follow vehicle / stop following, get/set/save config, drivers.
2. Calibrate north with the phone: point the phone along the tracker's front, read true heading (LocationTracker already gives it), offer it for `calibrate_north` {true_az} (show accuracy; suggestion only).
3. Desktop reference: `ground/spacenav_ground/app/panels/tracker.py`, docs/tracker.md, station/server.py tracker actions (TRACKER_READ_ONLY for watch-only).
4. Extend fake_station.py with a fake tracker (ground/tests/test_tracker.py has fakes) for tests.

## Original phase 2 plan (done)

1. `SpaceNavKit/StationClient.swift`: WebSocket to `ws://<host>:8765` (Network.framework `NWProtocolWebSocket`, or URLSessionWebSocketTask). Read `hello` (check `protocol == 1`), send `subscribe {since}`, handle `history` (chunks, `final`), `record`, `modem`, `status`, `tracker_status`, `reply` (match by `id`). Requests: `command`, `device`, `set_time`, `tracker`, `settings`, `station`. Reconnect with `since` = last record's `t`. Mirror `station/client.py`.
2. Test it against a real station server: `ground/tests/test_station.py` shows how to run `Station` with fakes; a small Python script in Tests/ could start one on localhost for a Swift integration test (skip if Python/websockets missing).
3. App: Connect screen (Bonjour list + manual address, default 192.168.4.1; resolve Bonjour endpoint to host), Vehicle dashboard, Station status. Port `app/formatting.py` and `app/battery.py` into SpaceNavKit with tests.
4. Send the phone's time (`set_time`) on connect when `may_command`, like the desktop app.

## Open questions for the user

- Minimum iOS version (default 17), Apple account type, arming from phone, BLE roadmap: asked in the plan, not yet answered.
