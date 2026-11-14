# Developer tools

For working on the code itself: the repository layout, the protocol generator, the automated tests and CI.

## Repository layout

| Path | Contents |
|---|---|
| `firmware/flight/`, `firmware/modem/`, `firmware/handheld/` | Each firmware's `main.c`, its console commands (`commands.c`) and its own modules |
| `firmware/tracker/` | The antenna tracker's motion controller: step engine (`stepper.c`), its planner (`motion_plan.c`, hardware-free), TMC2209 driver and PIO UART (`tmc2209.c`, `tmc_uart.pio`), the tracker logic and settings (`tracker.c`). See [tracker.md](tracker.md). |
| `common/core/` | Shared by all firmwares: health/faults, CRC-32, SHA-256/HMAC, version number |
| `common/usb/` | The two USB serial ports and the console command queue |
| `common/radio/` | The SX127x radio driver, the radio link layer (`radio.c`) and the `RADIO` console tools |
| `common/proto/` | Protocol framing and authentication; `generated/` is written by the generator |
| `common/link/` | The binary USB link (`device_link.c`) and the radio service for ground boards |
| `boards/spacenav/` | Drivers for the SpaceNav PCB: flash, log, GPS, IMU, LED, buzzer, USB drive |
| `schema/` | The protocol definitions: the single source of truth |
| `tools/protogen/` | The generator |
| `ground/spacenav_ground/station/` | The ground station service and its client ([ground-station-service.md](ground-station-service.md#how-it-works-for-developers)) |
| `ground/deploy/` | The station's systemd unit, default settings, mDNS announcement and `install.sh` |
| `tools/gs_sync.sh` | Pushes the repository to the ground station Pi, reinstalls, restarts the service ([ground-station.md](ground-station.md)) |
| `tools/gs_flash.sh` | Flashes a board plugged into the Pi (`tracker`, `flight`, `modem`, `handheld`) |
| `ground/` | The Python package behind `spacenav` and `spacenav-app` (`spacenav_ground/`) and its tests |
| `ground/spacenav_ground/app/` | The desktop app: see [The desktop app's code](#the-desktop-apps-code) |
| `tests/host/` | C tests that run on your computer |
| `tests/vectors/` | Generated golden test vectors, shared by the C and Python tests |
| `log_analyzer/` | Flight log plotting ([log-tools.md](log-tools.md)) |
| `docs/` | These documents |

Each firmware's `CMakeLists.txt` lists its source files explicitly, so a new `.c` file must be added there (or to the shared library's list in `common/CMakeLists.txt` / `boards/spacenav/CMakeLists.txt`).

## Protocol generator

Every radio and USB message is defined once, in `schema/radio.toml` and `schema/device_link.toml`, and every flight-log record in `schema/log.toml`. `tools/protogen/protogen.py` turns them into:

- C encoders/decoders: `common/proto/generated/`
- Python classes: `ground/spacenav_ground/proto/radio_msgs.py`, `device_link_msgs.py`, `log_msgs.py`
- Swift types for the iPhone app: `ios/SpaceNavKit/Sources/SpaceNavKit/Generated/` ([ios-app.md](ios-app.md)); not for the log (`swift = false` in its schema)
- Golden test vectors: `tests/vectors/*.json` and `tests/host/generated/golden_*.c`

After editing a schema:

```bash
python3 tools/protogen/protogen.py
```

To check that the generated files match the schemas (CI does this):

```bash
python3 tools/protogen/protogen.py --check
```

Never edit generated files by hand: the next run overwrites them.

### Adding a field or a message

1. **Add it to the schema.** Within the current major version, only *append* fields to the end of a message, and only add new message types. Removing, reordering or resizing anything needs a major version bump (`major` in the schema's `[protocol]` table). When you append a field, bump `minor` and mark the field `since = <that minor>` (integer fields only): payloads from older senders, and old recordings, then still decode, with that field at its `unknown` value. Field types: `u8 i8 u16 i16 u32 i32 u64 i64`, `chars` (fixed text), `bytes` (fixed bytes), `blob` (length-prefixed bytes).
2. Run the generator.
3. Fill in the field where the message is built (e.g. `firmware/flight/telemetry.c`) and use it where it's read (e.g. `ground/spacenav_ground/core.py`).
4. Run all the tests below.
5. Update [protocols.md](protocols.md) and whichever user guide describes it.

## Running the tests

None of these need hardware.

**C tests.** These cover the protocol code, the radio driver and `radio.c` against a simulated radio chip, and fuzzing. They're built with AddressSanitizer and UndefinedBehaviorSanitizer:

```bash
make -C tests/host
```

You should see `test_proto: all passed`, `test_radio: all passed`, `test_baro: all passed`, `test_log_store: all passed`, `test_msc: all passed` and `test_motion: all passed`. `test_log_store` runs the flight log store (`boards/spacenav/log_store.c`) on a simulated 64-block NAND (`tests/host/stub/nand_sim.c`) that enforces the chip's rules (each page written once between erases, pages of a block in order, no reads while busy): formatting with factory bad blocks, sessions written and read back record by record, power cuts mid-page, mid-metadata and with no close, program and erase failures, the ring wrapping with bench sessions recycled and kept flights skipped, the metadata journal switching blocks, no metadata writes in flight, the RAM buffer overflowing. `test_log_store` also checks that the firmware still writes exactly `tests/vectors/log_session.bin`, the golden file the Python reader is tested against; after an intentional format change, regenerate it with `UPDATE_VECTORS=1 make -C tests/host`. `test_msc` reads the log's USB drive (`boards/spacenav/msc_device.c`) the way a computer does: boot sector, FAT, directory, then every file through its cluster chain, compared byte for byte with the flash. `test_baro` checks the MS5611 barometer driver (`boards/spacenav/ms5611.c`): the datasheet's worked example (1000.09 mbar, 20.07 °C), cold-temperature compensation, the calibration CRC against Application Note AN520's example, and the SPI command sequence against a simulated chip. `test_motion` simulates the tracker's step planner (`firmware/tracker/motion_plan.c`) step by step. It checks the speed and acceleration limits, settling without hunting or overshoot, mid-move retargets in both directions, and tracking moving targets.

**Python tests.** These cover the generated codecs against the same golden vectors, the flight-log reader (`flightlog.py`) against the golden log file and damaged files, framing, signing, the USB link client against a fake board, the station core against a fake rocket, the ground station service end to end (a real WebSocket server and client in front of a fake modem and vehicle, and a fake tracker for the tracker support; skipped if `websockets` isn't installed), and the desktop app (including the battery estimate and the time axis) (its data model, replay, and the real window drawn off-screen; the window test is skipped if PySide6 isn't installed):

```bash
PYTHONPATH=ground:ground/tests python3 -m unittest discover -s ground/tests
```

**iPhone app tests** (macOS with Xcode). The Swift codecs against the same golden vectors, and the Swift decoder against the Python one on a damaged recording. See [ios-app.md](ios-app.md#tests):

```bash
swift test --package-path ios/SpaceNavKit
```

**Firmware build with extra warnings.** Build normally ([setup.md](setup.md#2-build-the-firmware)). CMake's default flags don't include `-Wall`, so when you've changed C code, also compile those files with `-Wall -Wextra` (the commands used are in the build's `flags.make` files).

## The desktop app's code

`ground/spacenav_ground/app/`, built on PySide6 (Qt) and pyqtgraph:

| File | Role |
|---|---|
| `main_window.py` | The window, toolbar, menus and docks; `main()` is the `spacenav-app` entry point |
| `bridge.py` | Runs an asyncio event loop in a background thread and hands its results to Qt as signals. All device I/O happens on that thread; the Qt thread never blocks. |
| `sessions.py` | `LiveSession` (a device on a serial port: `DeviceLink` + `StationCore`, recording, commands) and `ReplaySession` (a recording file). Both report through the same *sink* interface, so the window treats them alike. |
| `model.py` | Everything the panels show: per-vehicle latest messages, time series for the plots, frame and event lists. No Qt, so it's unit-tested directly. |
| `formatting.py` | Turning raw field values into text: units, "unknown" values, fault and state names |
| `panels/` | One widget per panel. They read the model on a 200 ms timer, rather than redrawing for every frame. |
| `panels/plots.py` | The plot board: a QMainWindow nested in the central area, holding one dock per plot. `KINDS` lists the plot kinds; a new kind is a `PlotKind` entry there, plotting a `VehicleModel` series (add the series in `model.py` if it's new). |

To get a recording to work on without hardware, generate a synthetic flight (standby, arming, a 1 km flight, landing, beacons):

```bash
PYTHONPATH=ground:ground/tests python3 ground/tests/sample_recording.py sample.jsonl
```

```bash
.venv/bin/spacenav-app --replay sample.jsonl --speed 0
```

To run the app with its own saved settings, so you don't disturb your normal layout, set `SPACENAV_APP_PROFILE`, e.g. `SPACENAV_APP_PROFILE=dev spacenav-app`.

## CI

`.github/workflows/ci.yml` runs on every push and pull request on GitHub:

- the generator `--check`
- the C host tests (with clang)
- the Python tests

It doesn't build the firmware, since that needs the Pico SDK and ARM toolchain.

## Keeping the docs current

Every user-facing tool or behaviour is documented in `docs/`. Whenever a change adds or changes a tool, a command, an option, a default or an output, update the relevant guide in the same change, and the tool table in [README.md](README.md).
