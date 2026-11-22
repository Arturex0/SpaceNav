# Flight log tools

The flight computer records sensor data to its NAND flash during every session. These tools turn those logs into plots, maps and readable summaries.

**To look at a flight, start with the viewer:** `spacenav-viewer` shows the flight in 3D with playback, the rocket's attitude, charts of every sensor and a flight summary, and trims a log down to just the flight. See [log-viewer.md](log-viewer.md). The tools below are for the command line and scripts.

## Getting a log off the board

1. Hold the flight computer's button while powering it up. It starts in CONFIG mode and appears on your computer as a USB drive.
2. Copy the files you want. There's one per session: `FLTnnnnn.BIN` for sessions that were armed (flights), `LOGnnnnn.BIN` for bench sessions. Your computer's copy dialog shows the time remaining. The number is the session id from `LOG LIST` on the console ([console.md](console.md#log-the-flight-log)).
3. For the analysis scripts below, put them into `log_analyzer/data/`. They read `.BIN` files directly. The viewer lists that folder too, and also shows the logs on a board that is plugged in, so you can open them without copying.

Logs from firmware before November 2026 are text files (`LOGnnnnn.TXT`); everything here still reads those too.

## spacenav log: read a binary log

The logs are binary (a few times smaller than text, written much faster, exact values), so they need a program to read. It's part of the `spacenav` command ([spacenav-cli.md](spacenav-cli.md#spacenav-log)):

```bash
spacenav log info /Volumes/ATRIA_SPACE/FLT00012.BIN
```

prints the session, firmware and boot number, how long it covers, when it started (UTC, once GPS time was known), how many records of each kind, and any pages damaged by a power cut or rewritten after a failed write.

```bash
spacenav log export FLT00012.BIN
```

writes `FLT00012.TXT` in the current folder: one line per record in the text format below, the same format older firmware wrote, so any script that read the old logs reads these. `-o file.txt` picks the name. With `--split out/` it instead writes one CSV per record type (`imu.csv`, `baro.csv`, `gps.csv`, ...) with a header row, ready for a spreadsheet or pandas.

In Python, `spacenav_ground.flightlog.read_records(path)` returns the decoded records (dataclasses from `spacenav_ground.proto.log_msgs`) and a summary.

Each exported line is a comma-separated record tagged by its first field:

| Tag | Fields |
|---|---|
| `GPS` | `timestamp_us, lat, lon, alt_m, fix_quality, num_sats, unix_time` |
| `IMU` | `timestamp_us, ax, ay, az (m/s², gravity included), mx, my, mz (µT), gx, gy, gz (rad/s), temp °C, accel/mag/gyro calibration` |
| `FAULT` | `timestamp_us, fault_bit, 1 = set / 0 = cleared` |
| `RADIO` | `timestamp_us, event, detail` (radio init, timeouts, recoveries, profile changes) |
| `EVENT` | `timestamp_us, event_number, value` (the same events the telemetry reports: boot, armed, launch...) |
| `RESET` | `timestamp_us, sensor` (a sensor reset from the console or by radio) |
| `BATT` | `timestamp_us, battery_mV` (10 times a second; `0` = no battery connected) |
| `BARO` | `timestamp_us, pressure_Pa, temp °C, altitude_m` (about 50 times a second; altitude is above the pad reference, see [console.md](console.md#baro-barometer)) |
| `PAD` | `timestamp_us, pressure_Pa, gps_alt_m` (once, when the pad reference freezes at arming; `nan` if there was no GPS fix yet) |
| `SESSION` | `timestamp_us, session_id, firmware, boot_count, vehicle_id, device_type, flash_clock_kHz, callsign` (first record of every session; binary logs only) |
| `TIME` | `timestamp_us, unix_time` (UTC seconds at that moment, once GPS time is known; binary logs only) |

Timestamps are microseconds since the board booted. In binary logs the GPS position has 7 decimals and the gyro 6.

## The file format

For tools and for understanding what survives a power cut. The definitions are in `boards/spacenav/log_store.h` (layout) and `schema/log.toml` (records).

- A file is a sequence of **2048-byte pages** (one NAND page each). Each starts with a 40-byte header: magic `SNL1`, session id, page sequence number, payload length, the page's base time, CRC-32s of the payload and of the header. Then up to 2008 bytes of records.
- A **record** is: type (1 byte), length (1 byte), time offset from the page's base time (4 bytes, signed µs), then the payload from `schema/log.toml`: `SESSION`, `TIME`, `TEXT` (event lines), `IMU`, `BARO`, `GPS`, `BATTERY`, `PAD`. Records never span pages, so a damaged page loses only itself. Unknown record types are skipped, so newer firmware's logs still open in older tools.
- A reader skips pages that aren't valid (never written, which is normal at the end of a file; or torn by a power cut) and pages whose sequence number doesn't increase (a page whose write failed is written again, with the same number, in the next block).
- On the flash, sessions form a circular log of 128 kB blocks with a session table (two alternating copies) that's only rewritten on the ground. In flight only data pages are written. After a power cut, the board finds where each session ended from the page headers at the next boot, so at most the last few seconds (what was still in RAM) are lost.

## Setting up the analysis scripts (once)

They need matplotlib, numpy and pillow. Install those into the repository's virtual environment ([setup.md](setup.md#4-install-the-spacenav-command)):

```bash
.venv/bin/python -m pip install -r log_analyzer/requirements.txt
```

Run the scripts from inside `log_analyzer/`, with the environment activated (`source .venv/bin/activate`).

## gps_trajectory.py: plot the GPS track

```bash
cd log_analyzer
```

```bash
python gps_trajectory.py
```

Without arguments it lists the logs in `data/` and asks which one. Other forms:

| Command | Does |
|---|---|
| `python gps_trajectory.py 39` | Uses `data/LOG00039.TXT` |
| `python gps_trajectory.py path/to/LOG.TXT` | Any file |
| `--speed 20` | Animation plays at 20× real time (default 10) |
| `--trail 30` | Animation shows only the last 30 s of path |
| `--static` / `--animate` | Only the overview plot / only the animation |
| `--save track.gif` | Saves the animation (`.gif`, or `.mp4` with ffmpeg installed) and the overview as `track.png`, instead of opening windows |
| `--no-dr` | Drops dead-reckoning GPS fixes (fix quality 6) |

## gps_map.py: the flight on a real map, in 2D and 3D

Combines GPS with the IMU to colour the path by acceleration, speed, cornering, g-force or altitude.

```bash
python gps_map.py 39
```

| Option | Does |
|---|---|
| `--view 2d` / `3d` / `both` | 2D: matplotlib windows on map tiles. 3D: an interactive page with terrain, opened in your browser and saved as `output/LOGxxxxx_3d.html`. Default both. |
| `--color accel\|lateral\|gforce\|speed\|alt\|time` | What colours the 2D path (the 3D page has its own switch) |
| `--map satellite\|osm\|topo` | 2D background: satellite imagery, OpenStreetMap, or topographic (default satellite) |
| `--zoom N` | Force a map tile zoom level |
| `--speed`, `--trail`, `--static`, `--animate`, `--save FILE`, `--no-dr` | As for gps_trajectory.py |
| `--no-browser` | Write the 3D page without opening it |

Map tiles are downloaded the first time and cached in `log_analyzer/.tile_cache/`, so later runs (and runs in the field) work offline for the same area.

## Flash and CRC helper scripts

These live in `tests/` and were for debugging the **old** flash log format (before November 2026). The current format uses standard CRC-32 and is decoded by `spacenav log`.

| Script | Use |
|---|---|
| `tests/meta_read.py` | Decodes a hex dump of the log metadata page (the session table) and checks its CRC. Paste the dump into `raw_data_hex` at the top of the file, then run `python3 tests/meta_read.py`. |
| `tests/crc32_slicing.py` | A Python copy of the firmware's log CRC (`crc32_slicing8`), for checking CRCs in flash dumps. Note: for inputs of 8 bytes or more this is *not* standard CRC-32, but it's what the log format uses. |
| `tests/crc32.py` | Regenerates the CRC lookup tables used by `common/core/crc32.c`: `python3 tests/crc32.py` |

## Live telemetry recordings

Recordings made with `spacenav monitor --log` aren't flash logs. Play them back with `spacenav replay` ([spacenav-cli.md](spacenav-cli.md#spacenav-replay)).
