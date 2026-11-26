# The flight log viewer (`spacenav-viewer`)

`spacenav-viewer` replays a flight from the flight computer's log: the path in 3D over real satellite imagery and terrain, the rocket's attitude, exhaust and parachute, playback at any speed, synchronised charts of every sensor, a flight summary, and trimming the log to just the part you want to keep.

![The viewer during the boost of FLT00025](images/log-viewer-main.jpg)

It's a separate program from the ground app (`spacenav-app`), so a big log never slows down live telemetry. It reads both log formats: the binary logs the board writes (`FLTnnnnn.BIN`, `LOGnnnnn.BIN`) and text logs (`.TXT`, old firmware or `spacenav log export`).

## Install

Do this once. If you already installed the ground app ([app.md](app.md#install)), you have everything and can skip to [Start it](#start-it).

```bash
python3 -m venv .venv
```

```bash
.venv/bin/python -m pip install -e "ground[gui]"
```

`[gui]` brings PySide6 (Qt, including its built-in web engine that draws the viewer's window) and numpy. The viewer's 3D library (three.js) is included in the repository, so nothing is downloaded when it runs, apart from map tiles (see [Maps and working offline](#maps-and-working-offline)).

## Start it

With the environment activated (`source .venv/bin/activate`):

```bash
spacenav-viewer
```

That opens the **log library**. To open a log right away:

```bash
spacenav-viewer log_analyzer/data/FLT00025.TXT
```

Without activating the environment, use `.venv/bin/spacenav-viewer` instead.

| Option | What it does |
|---|---|
| `FILE` | Open this log right away (`.BIN` or `.TXT`) |
| `--browser` | Show the viewer in your normal web browser instead of its own window. Useful if PySide6 isn't installed (then only numpy is needed: `pip install -e "ground[viewer]"`), or on a computer where the window doesn't work. It prints the address; press Ctrl+C in the terminal to stop it. |
| `--no-open` | With `--browser`: only print the address, don't open a browser |
| `--port N` | The local port the viewer uses internally (default: any free one). Only needed with `--browser` if you want a fixed address. |

## The log library

![The log library](images/log-viewer-library.jpg)

The start screen lists:

- **On the flight computer**: when a SpaceNav board is plugged in in CONFIG mode (it shows up as a USB drive, see [log-tools.md](log-tools.md#getting-a-log-off-the-board)), its logs appear here and open straight from the drive.
- **Recent**: logs you opened before.
- **Library**: every log in `log_analyzer/data/` and in folders you add with **Add folder** (remove one with the ✕ on its chip).

A card shows the apogee, top speed and flight time once the log has been opened once. Type in the filter box to find a log by name. **Open log…** (⌘O) picks any file, and you can drop a `.BIN` or `.TXT` file anywhere on the window.

The first time a log is opened it's decoded and cached (in `~/.spacenav/viewer/cache/`), so it opens in about a second after that. A 90 MB, 3-hour text log takes about 2 seconds the first time; binary logs are faster.

## The main window

| Area | What's there |
|---|---|
| Top bar | The log's name, session, firmware, start time (UTC) and length. **Split / 3D / Charts** switch the layout (⌘1 / ⌘2 / ⌘3). **Open**, **Trim & Export**, settings (⚙). |
| 3D view | The flight. Top left: the mission clock and the current phase (PAD, BOOST, COAST, DESCENT, MAIN, LANDED). Bottom left: altitude, speed, vertical speed, acceleration. Bottom right: the attitude dial and tilt, heading and roll rate. |
| Charts | Synchronised charts of the flight (see [Charts](#charts)). Drag the bar between the 3D view and the charts to change their sizes. |
| Sidebar | **Live**: every value at the current moment. **Summary**: the flight report. **Events**: everything that happened, click one to jump to it. **Log**: file, session, record counts and rates, damaged pages. |
| Timeline (bottom) | Playback controls, the time in three forms (mission time, seconds since the board booted, UTC) and the whole log as a strip: altitude in orange, handling/vibration in blue, flight phases shaded, event diamonds, the chart range as a bracket, and the playhead. |

### Time

The **mission clock** counts from launch: T−00:05 is five seconds before liftoff, T+01:30 ninety seconds after. Click it to switch between mission time, time since the board booted and UTC (needs a GPS fix in the log). Logs without a launch (bench sessions) show the time since boot.

### Playback

| Control | Does |
|---|---|
| ▶ / Space | Play / pause |
| Speed buttons, `−` / `+` | 0.1× to 100× real time |
| ⏮ ⏭, Home / End | The start / end of the chart range |
| ⟨⟨ ⟩⟩, `[` / `]` | The previous / next event |
| ← → | Step 0.1 s (Shift: 1 s, Alt: 10 s) |
| `L` `A` `D` | Jump to launch, apogee, landing |
| Loop (Shift+L) | Play the chart range over and over |
| Click or drag on the timeline strip | Jump there / scrub |
| Click on a chart, on the 3D path or on an event marker | Jump to that moment |

### The 3D view

![Chase camera during the boost](images/log-viewer-chase.jpg)

**Cameras** (buttons at the top right, or `C` to cycle):

| Camera | Shows |
|---|---|
| Orbit | Free camera. Drag to rotate, right-drag to pan, scroll to zoom. It starts framing the whole flight; once you press play (or double-click the view, or press `F`) it follows the rocket. Clicking Orbit again flies back to the overview. |
| Chase | Beside and behind the rocket, looking along its path. Scroll to move closer or further. |
| Ground | A tracking camera standing near the pad, zooming to keep the rocket in frame, like launch footage. |
| Top | Straight down, north up, following the rocket. Good for the drift under the parachute. |
| Onboard | A camera on the side of the rocket looking back at the fins and the ground, turning with the rocket. |

The **layers** button (stacked squares) turns parts of the scene on and off: satellite map, terrain relief, range rings, the flight path, the path still ahead (faint), the ground track (the path's shadow), the line from the rocket down to the ground, the velocity arrow, event markers, exhaust and smoke, and the rocket's body axes. **Colour path by** colours the path by phase, speed, altitude, acceleration or Mach number. **Rocket size**: *Visible* enlarges the rocket with distance so you can always see it and its attitude; *True scale* shows it at its real size.

The camera button saves the 3D view as a PNG. It opens a small menu where you choose what goes into the picture:

| Option | Adds |
|---|---|
| Event markers | The launch, burnout, apogee, deployment and landing labels, as on screen (on by default) |
| Flight data | A band under the picture with the mission time, phase, altitude, speed, vertical speed and acceleration at that moment (on by default) |
| Log name, date & logo | A band above the picture: the log, its apogee, the UTC time, session and pad position (on by default) |
| Range ring labels | The distance labels on the rings and the compass points |
| Resolution | *Window* (as big as the 3D view), *2× sharper* or *3×*, for prints and slides |

**Save PNG** saves it as e.g. `FLT00025_T+3.0s.png`. The choices are remembered, and ⌘⇧S saves straight away with them. The bands go around the picture rather than over it, so they never hide part of the flight.

The expand button hides the sidebar for a bigger view (Esc brings it back).

What the scene shows:

- **The path**, reconstructed from all the sensors (see [How the trajectory and attitude are computed](#how-the-trajectory-and-attitude-are-computed)).
- **The rocket's attitude**: its orientation from the gyro, so you see it pitch over, weathercock or tumble.
- **Exhaust and smoke** while a motor burns. The smoke drifts with the wind the parachute drift implies.
- **The parachute** opening at each deployment, trailing up the relative wind.
- **Event markers**: launch, burnout, Max-Q, apogee, deployment, landing, with their values.
- **The pad** (orange ring), range rings and compass points.
- **The sky and sunlight** for the real date, time and place of the flight (from GPS), so a late-afternoon launch looks like one.

### Charts

Each chart has its current values in the header; hovering shows a tooltip with exact values and a line through every chart at that time.

| Do | To |
|---|---|
| Drag across a chart | Zoom to that range |
| Scroll | Zoom in and out around the mouse |
| Scroll sideways (trackpad) or Shift+scroll | Pan |
| Double-click | Back to the flight (and again: the whole log) |
| **Flight / Ascent / All** | Launch−6 s to landing+15 s / launch to apogee / the whole log (⌘F, ⌘0) |
| **+ Charts** | Pick which charts are shown. ✕ on a chart's top right removes it. Your choice is remembered. |

Available charts: altitude (fused, raw baro, GPS), velocity, acceleration (axial, total, lateral, with the sensor limit marked), Mach, dynamic pressure, tilt, nose heading, gyro rates (with the limit marked), roll rate, raw accelerometer, raw magnetometer, position (range, east, north), pressure, temperatures, GPS satellites and fix, battery.

Flight phases are shaded behind the curves and detected events are dotted lines. Charts draw every sample, however long the log: where many samples fall on one pixel, the pixel shows their full range, so short spikes never disappear.

### Summary

![Ground camera under the parachute, with the Summary tab](images/log-viewer-ground.jpg)

The **Summary** tab is the flight report: apogee (AGL and MSL, time to apogee, with a profile), max speed and Mach, max acceleration, burn and coast time, Max-Q, descent rate, flight time, landing distance and direction, max tilt and roll rate, battery. Click a number to jump to that moment.

**What the data says** explains anything unusual the analysis noticed, for example the accelerometer or gyro hitting its range limit, the baro reading wrong near Mach 1, or GPS losing lock during the boost, and how the viewer dealt with it. **How this was computed** shows which board axis was taken as the rocket's nose and where the heading came from.

## Trim & export

The flight computer keeps logging until it's switched off, so a log often has hours of the rocket lying in the desert after landing. **Trim & Export** (⌘E) writes just the part you want as a new log; the original isn't touched.

1. Pick what to keep: **Flight only** (launch−30 s to landing+30 s, starting at arming instead when the rocket was armed shortly before launch), **From arming**, **Launch → apogee**, the **current chart view**, the **whole log** (to convert it), or a range you marked on the timeline. You can also type the start and end: mission time (`-30`, `T+400`, `T+6:40`) or boot seconds with a `b` (`b712.5`).
2. Pick the format:
   - **Same as original**.
   - **Binary .BIN**: the flight computer's own format, the smallest. Every tool here reads it (`spacenav log`, this viewer).
   - **Text .TXT**: one record per line, the format in [log-tools.md](log-tools.md#spacenav-log-read-a-binary-log).
   - **CSV folder**: one CSV per sensor (`imu.csv`, `baro.csv`, `gps.csv`, ...) with a header row, for spreadsheets and pandas.
3. Check where it's saved (by default next to the original, e.g. `FLT00025_flight.BIN`; **Choose…** for another place) and press **Export log**.

The dialog shows how many records the new log keeps and roughly how big it will be. The session, UTC time and pad records are always kept, even when they're outside the range, so the new log still knows its session, its date and its pad. Timestamps aren't changed (still seconds since the board booted), so a trimmed log lines up with the original. When it's done, **Show** reveals the file and **Open it** opens it in the viewer.

To mark the range on the timeline instead: press **Trim range** (or `T`) at the right of the playback bar, drag the green handles on the timeline strip, then **Export…**.

For example, FLT00025 (a 90 MB text log covering 3 h 13 min) trimmed to the flight as a binary log is 1.1 MB.

**Also export** in the same dialog, for the chosen range:

| Button | Writes |
|---|---|
| Trajectory CSV | The reconstructed flight: time, east/north/up, MSL altitude, latitude/longitude, velocity, speed, Mach, dynamic pressure, accelerations, tilt, heading, roll rate, attitude quaternion and phase, one row per IMU sample |
| Google Earth | The 3D path and the events as a `.kml` file |
| 3D view | The current 3D view as a PNG, with the options chosen in the camera button's menu |
| Flight summary | The summary numbers and the event list as `.json` |

## How the trajectory and attitude are computed

The log has raw sensor readings; the viewer works out the rest when you open it (in about a second, off to one side so the window stays responsive):

1. **Launch** is the first burst above 3 g that the baro confirms with a climb of 20 m or more (so knocks while handling the rocket don't count). If several flights are in one log, the highest is shown.
2. **Pad alignment**: in the 12 seconds before launch, gravity gives the rocket's tilt on the pad and the gyro's bias. The board axis that points along the thrust at liftoff is taken as the nose (it can be set by hand in Settings).
3. **Attitude**: the gyro is integrated from the pad through the flight. Before launch and after landing the accelerometer keeps the tilt right; under the parachute it corrects it gently.
4. **Heading**: the BNO055's magnetometer is used without calibration (raw mode), so it can be far off. Instead, the viewer turns the ascent so that where the IMU says the rocket went matches where GPS says it was when it reacquired. The Summary says which reference was used.
5. **Trajectory**: three Kalman filters (up, east, north) driven by the IMU's acceleration in the world frame, corrected by the baro and GPS, then smoothed backwards in time. The backwards pass means gaps are filled from both sides: GPS lost during the boost, baro readings that are wrong while the rocket is fast. The baro isn't used above 100 m/s (Settings) and GPS isn't used from launch until the rocket has slowed, because both read wrong at high speed.
6. **Sensor limits**: values pinned at the top of a sensor's range are found automatically. While the accelerometer is saturated, the filter lets the baro after burnout decide how hard the boost really was.
7. **Events**: burnout (the axial force turns into drag), apogee (highest point), Mach 1 crossings, Max-Q, deployments (shocks after apogee; a later one that slows the descent is the main), landing (still for 5 s).

All of this is computed from the log and shown, never written into it.

## Settings

⚙ (⌘,). Saved in `~/.spacenav/viewer/settings.json`.

| Setting | What it changes |
|---|---|
| Units | Metric (m, m/s) or imperial (ft, ft/s, miles) |
| Clock | Mission time, time since boot or UTC |
| Board axis along the nose | Detect from launch (default) or a fixed board axis, for a board mounted another way |
| Length, colours | The 3D rocket's length (m), body and accent colours |
| Heading reference | GPS alignment with the magnetometer as fallback (default), GPS only, magnetometer, or none |
| Magnetic declination | Added to the magnetometer heading (east positive) |
| Trust the baro below | The speed above which the baro is ignored (default 100 m/s) |
| Launch detection | The acceleration that counts as liftoff (default 3 g) |
| GPS: minimum satellites | Fixes with fewer satellites aren't used |
| Ground | Satellite imagery, a topographic map, or only a grid (fully offline) |
| Quality | High, medium or low (for laptops on battery): resolution, map detail and glow |
| Terrain relief, exaggeration | Real terrain heights, optionally exaggerated up to 5× |
| Glow | The bloom effect on the flame, the path and markers |

Changing an analysis setting re-runs the analysis right away.

## Maps and working offline

The satellite imagery (Esri World Imagery) and terrain heights (AWS Terrain Tiles) are downloaded the first time an area is shown and kept in `~/.spacenav/viewer/tiles/`. After that the same area works without internet, so open a log of the launch site once at home before a field trip. Tiles `gps_map.py` already cached are used too. Without tiles, or for a log without GPS, the ground is a grid with range rings.

## Troubleshooting

| Problem | Fix |
|---|---|
| `spacenav-viewer: command not found` | Activate the environment (`source .venv/bin/activate`) or run `.venv/bin/spacenav-viewer`. If it's still missing, run the install command again: the command is registered when the package is installed. |
| "The desktop window needs PySide6 with Qt WebEngine" | PySide6 isn't installed in this environment; the viewer opens in your browser instead. Install `ground[gui]` for the window. |
| The map stays a grid | No internet the first time this area was shown, or the log has no GPS fix. The note at the bottom of the 3D view says which. |
| The rocket's attitude looks wrong from the start | Check **How this was computed** in Summary: if the nose axis is wrong, set **Board axis along the nose** in Settings. |
| A log opens slowly every time | The cache folder (`~/.spacenav/viewer/cache/`) isn't writable, or the file keeps changing. |
| Something looks broken | Help → Developer Tools (⌘⌥I) shows the browser console. Run `SPACENAV_VIEWER_DEBUG=1 spacenav-viewer` to print every request and console message in the terminal. |

## Keyboard shortcuts

⌘/ (or `?`) shows them in the window. On Windows and Linux, ⌘ is Ctrl.

| Key | Does | Key | Does |
|---|---|---|---|
| Space | Play / pause | `C` | Next camera |
| ← → | Step (Shift ×10, Alt ×100) | `F` | Follow the rocket |
| `[` `]` | Previous / next event | `T` | Mark a trim range |
| `−` `+` | Slower / faster | ⌘E | Trim & export |
| `L` `A` `D` | Launch / apogee / landing | ⌘O | Open a log |
| Home End | Start / end of the chart range | ⌘L | Library |
| ⌘1 ⌘2 ⌘3 | Split / 3D / charts | ⌘F, ⌘0 | Charts: flight / whole log |
