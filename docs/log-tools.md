# Flight log tools

The flight computer records sensor data to its NAND flash during every session. These tools turn those logs into plots, maps and readable summaries.

## Getting a log off the board

1. Hold the flight computer's button while powering it up. It starts in CONFIG mode and appears on your computer as a USB drive.
2. Copy the `LOGxxxxx.TXT` files you want into `log_analyzer/data/`.

Each line of a log is a comma-separated record tagged by its first field:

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

These live in `tests/` and are for debugging the flash log format.

| Script | Use |
|---|---|
| `tests/meta_read.py` | Decodes a hex dump of the log metadata page (the session table) and checks its CRC. Paste the dump into `raw_data_hex` at the top of the file, then run `python3 tests/meta_read.py`. |
| `tests/crc32_slicing.py` | A Python copy of the firmware's log CRC (`crc32_slicing8`), for checking CRCs in flash dumps. Note: for inputs of 8 bytes or more this is *not* standard CRC-32, but it's what the log format uses. |
| `tests/crc32.py` | Regenerates the CRC lookup tables used by `common/core/crc32.c`: `python3 tests/crc32.py` |

## Live telemetry recordings

Recordings made with `spacenav monitor --log` aren't flash logs. Play them back with `spacenav replay` ([spacenav-cli.md](spacenav-cli.md#spacenav-replay)).
