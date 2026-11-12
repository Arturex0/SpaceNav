# iPhone app - work in progress (handoff)

Read this first if you are picking up the iPhone app work. Keep it current:
update it at every milestone and before pausing.

Last updated: 2026-11-12, phase 2 in progress (kit done, screens next).

## Context

- Plan: [docs/ios-app-plan.md](../docs/ios-app-plan.md) (phases, screens, decisions). User docs: [docs/ios-app.md](../docs/ios-app.md).
- Station protocol (what the app speaks): [docs/ground-station-service.md](../docs/ground-station-service.md#the-protocol). Reference client: `ground/spacenav_ground/station/client.py`, `station/protocol.py`; the desktop app's use of it: `ground/spacenav_ground/app/sessions.py` (StationSession).
- Repo rules (from the user): commit and push to master after changes; update docs/ after major changes, written for newcomers. `tools/gs_sync.sh` only matters when ground/ Python code changes.
- Defaults chosen without the user's answer (they can change them): iOS 17 minimum; bundle id `space.spacenav.app`; no signing team set (simulator builds need none); arming from the phone will be behind an off-by-default setting with slide-to-confirm; BLE direct link only on the roadmap.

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
- Remaining: app screens (Connect, Vehicle, Station), verify in simulator against the real Pi (192.168.4.1, Mac is on SpaceNav-GS), docs, CI step installing websockets for the station tests.

## Original phase 2 plan

1. `SpaceNavKit/StationClient.swift`: WebSocket to `ws://<host>:8765` (Network.framework `NWProtocolWebSocket`, or URLSessionWebSocketTask). Read `hello` (check `protocol == 1`), send `subscribe {since}`, handle `history` (chunks, `final`), `record`, `modem`, `status`, `tracker_status`, `reply` (match by `id`). Requests: `command`, `device`, `set_time`, `tracker`, `settings`, `station`. Reconnect with `since` = last record's `t`. Mirror `station/client.py`.
2. Test it against a real station server: `ground/tests/test_station.py` shows how to run `Station` with fakes; a small Python script in Tests/ could start one on localhost for a Swift integration test (skip if Python/websockets missing).
3. App: Connect screen (Bonjour list + manual address, default 192.168.4.1; resolve Bonjour endpoint to host), Vehicle dashboard, Station status. Port `app/formatting.py` and `app/battery.py` into SpaceNavKit with tests.
4. Send the phone's time (`set_time`) on connect when `may_command`, like the desktop app.

## Open questions for the user

- Minimum iOS version (default 17), Apple account type, arming from phone, BLE roadmap: asked in the plan, not yet answered.
