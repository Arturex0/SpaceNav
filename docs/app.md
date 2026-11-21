# The ground app (`spacenav-app`)

`spacenav-app` is the desktop program for watching a flight and commanding the rocket. It does what the `spacenav` command does (see [spacenav-cli.md](spacenav-cli.md)), but in a window with live plots, a dashboard of the rocket's latest values, link-quality numbers and command buttons.

It works with every SpaceNav device:

| Connected device | What you get |
|---|---|
| **Modem** (Pico + RFM96W) | Everything: live telemetry from the rocket, plots, link quality, commands, the modem's own radio settings |
| **Handheld** (second SpaceNav board) | The same as a modem |
| **Flight computer** (plugged in directly by USB) | Its identity and health: firmware version, faults, uptime. It has no radio link to the ground on this port, so there is no telemetry to plot, and the radio panels are hidden. |
| **The ground station** (over Wi-Fi) | Everything a modem gives, through the station's modem, plus the station's own state: its clock, GPS, recording and where to point. Several laptops can connect at once. See [Connecting to a ground station](#connecting-to-a-ground-station). |
| **A recording** (no hardware) | A replay of an earlier session, with every panel filled in, at 1×, 10×, 100× or instant speed |

## Install

Do this once. If you already set up the virtual environment for the `spacenav` command ([setup.md](setup.md#4-install-the-spacenav-command)), you only need the second command.

```bash
python3 -m venv .venv
```

```bash
.venv/bin/python -m pip install -e "ground[serial,gui]"
```

`[gui]` adds PySide6 (Qt, the window toolkit), pyqtgraph (the plots) and numpy. The download is a few hundred MB, mostly Qt.

## Start it

With the environment activated (`source .venv/bin/activate`):

```bash
spacenav-app
```

Or without activating:

```bash
.venv/bin/spacenav-app
```

Or, with nothing installed as a command (PySide6, pyqtgraph, numpy and pyserial must be installed in that Python):

```bash
PYTHONPATH=ground python3 -m spacenav_ground.app
```

### Start-up options

All are optional. Everything they do can also be done from the window.

| Option | What it does |
|---|---|
| `--port PORT` | Connect to this link port right away, e.g. `--port /dev/cu.usbmodem1103`. `spacenav ports` lists them. |
| `--station ADDRESS` | Connect to this ground station right away, e.g. `--station 192.168.4.1` |
| `--replay FILE` | Open this recording right away |
| `--speed N` | Replay speed for `--replay`: `1` is real time, `10` (the default) is ten times faster, `0` is instant |
| `--key-file FILE` | The signing key for commands. It's remembered, so you only need this once. |
| `--no-record` | Don't record this session to disk |

Example: replay a recording in real time.

```bash
spacenav-app --replay ~/spacenav-logs/20261031-141500-MODEM.jsonl --speed 1
```

## The window

```
┌ toolbar: Device [▾] Connect  ☑ Record │ Open recording… speed [▾] │ Commands go to vehicle [1] ┐
├──────────────┬───────────────────────────────────────┬──────────────────┤
│ Vehicle      │ Add plot  Show [all ▾]   Reset layout │ Link quality     │
│  / Device    │  Signal        │  Altitude            ├──────────────────┤
│  (tabs)      │  Motion        │  GPS track           │ Commands         │
│              │      (plots: add, switch, move)       │                  │
├──────────────┴───────────────────────────────────────┴──────────────────┤
│ Frames / Events (tabs)                                                  │
└ status bar ─────────────────────────────────────────────────────────────┘
```

Every panel can be dragged to another edge, stacked as tabs, floated as its own window, or closed. **View** in the menu bar brings closed panels back. The plots in the middle are arranged the same way, among themselves: see [Plots](#plots). The app remembers all of it for next time: the panel and plot layout, the window size, the key file, the Record setting and the vehicle number.

### Toolbar

- **Device:** the SpaceNav boards plugged in right now, as `type · serial number · port`, then the ground stations you've used (`ground station · 192.168.4.1` is always there). Only each board's *link* port is listed (the console port is for typing, see [console.md](console.md)). The list refreshes every 2 seconds, so plugging in a board makes it appear.
- **Connect / Disconnect:** opens or closes the selected device. While replaying, this button reads **Stop replay**.
- **Record:** when ticked, everything received is saved to `~/spacenav-logs/` as `DATE-TIME-TYPE.jsonl`. These are the same files `spacenav monitor --log` writes: `spacenav replay` can play the app's recordings, and the app can open the monitor's. Leave it ticked on launch day.
- **Open recording…** (also **File → Open recording…**, Cmd+O): pick a `.jsonl` recording to replay. **speed** picks how fast it plays: 1× is real time, gaps longer than 5 s are shortened to 5 s, and "instant" loads the whole file at once.
- **Commands go to vehicle:** the vehicle id that commands are addressed to. It follows the vehicle you pick in the Vehicle panel.

### Plots

The middle of the window is a board of plots for the selected vehicle, with time in seconds since the session started. It starts with four (Signal, Altitude above pad, Motion, GPS track), but you choose which plots there are and where they go.

**Each plot has a title bar** with:

- **⠿ and the empty space:** drag here to move the plot. Drop it on an edge of another plot to put it beside, above or below that plot, or on another plot's title bar to stack the two as tabs. Double-click to float the plot out as its own window, or to dock it back.
- **The plot-kind list:** switch this plot to another kind.
- **⧉** floats the plot as its own window, for example on a second screen. **✕** removes it.

**Above the plots:**

- **Add plot:** adds a plot of the chosen kind. It takes half of the biggest plot, or, when there's no room for that, becomes a tab on it. Also in **View → Add plot**.
- **Show:** how much history the time plots show: **all** (the whole session), or the last 30 s, 2 min or 10 min, scrolling with the newest data.
- **Center all:** every plot shows all its data again and follows new data. Each plot's **⌖** button does the same for that plot.
- **Reset layout:** back to the four default plots. Also in **View → Reset plot layout**.

**The kinds of plot:**

| Plot | Shows |
|---|---|
| Signal | RSSI (signal strength, dBm), SNR (signal-to-noise ratio, dB) and margin together |
| Link margin | How many dB the signal is above the weakest one this radio profile can still decode, with guide lines at 10 dB (comfortable), 3 dB (marginal) and 0 dB (frames get lost) |
| RSSI | Signal strength alone, dBm |
| Altitude above pad | GPS and barometer, both above the pad |
| Altitude above sea level | GPS and barometer, both above sea level |

The rocket sends the GPS above sea level and the barometer above the pad, plus the pad's own GPS altitude in STATUS frames. The app uses that to put both sensors in both frames, so the two lines in each plot should lie on top of each other. Until the first STATUS from firmware with the pad reference arrives, only the GPS appears in the sea-level plot and only the barometer in the above-pad plot.
| Motion | Axial acceleration (g) and vertical speed (m/s) together |
| Acceleration | Axial acceleration alone, g |
| Vertical speed | Vertical speed alone, m/s |
| Battery | The flight computer's battery voltage, V (from every STATUS, FLIGHT and BEACON frame) |
| Temperature | The flight computer's temperature, °C (from STATUS frames, so once a second on the ground) |
| GPS track | Latitude against longitude, with the latest position as a red dot. Always the whole session. |

A value the rocket reports as "unknown" (no GPS fix yet, barometer not working, no battery connected) isn't plotted, so an empty plot just means that sensor has nothing to report.

The plots are interactive: scroll to zoom, drag to pan, right-click for options (including **Export** to save an image or CSV). Zooming or panning stops a plot following new data. **⌖** (or **Center all**) brings it back. With one of the "last …" choices the time axis keeps scrolling, so use **all** when you want to zoom in on something.

The time axis reads as a clock from the start of the session (`0:45`, `12:30`, `1:05:00` past an hour), with ticks on round seconds, minutes or hours. The plots follow the system's light or dark appearance, and switch when it changes.

### Vehicle panel

The rocket's latest values, decoded:

- **The state** in large letters (STANDBY, ARMED, ASCENT, DESCENT, RECOVERY…), with **last heard N s ago** below it. That line turns red if nothing has arrived for more than 10 seconds.
- **Position (GPS):** latitude, longitude, altitude (above sea level and above the pad), the pad (its averaged GPS altitude and reference pressure), fix type and number of satellites, and how old the fix is.
- **Flight:** barometric altitude (above the pad and above sea level), vertical speed, axial acceleration and the flight events that have happened (launch, apogee, …).
- **System:** faults (red means a critical one such as IMU or GPS; orange is a warning such as low log space), battery (voltage, the pack's estimated charge and the estimated time left, see below), temperature, free log space, status flags, how strong our commands arrive at the rocket ("uplink heard"), and GPS time.
- **Recovery:** after landing, how long ago it landed, the apogee, maximum acceleration, time to apogee and flight time.
- **Identity:** the callsign, the rocket's firmware version and its current radio profile.

"—" means not reported yet, or unknown. If more than one rocket is heard, the **Vehicle** list at the top switches between them. The plots, this panel and the vehicle that commands go to all follow that choice.

**The battery estimate.** From the voltage the rocket reports, the app works out:
- the pack's cell count
- its charge, from a LiPo discharge curve
- once it has a few minutes of readings, the time left at the rate the charge has been falling

For example: `7.73 V, 2S LiPo ~58 %, ~1 h 20 min left`. It shows orange below 40 % and red below 20 %.

The cell count is detected from the highest voltage seen. Set it yourself under **Settings → Vehicle battery…** if detection gets it wrong. A pack that's sitting on a charger, or a board powered from USB, shows "not a LiPo pack".

Voltage sags under load and recovers at rest, so treat it as a guide, not a gauge.

### Device panel

The board plugged into this computer (a tab next to the Vehicle panel):

- **Device:** where the data comes from, the device type, firmware version, protocol versions, the board's unique id and what it can do (RADIO, GNSS, MSC = USB drive…).
- **Status:** updated by the board's heartbeat once a second: uptime, faults, radio state, its current profile, power and auto-follow setting, transmit and receive counters, radio recoveries and dropped USB events.
- **Radio controls** (modem and handheld only):
  - **Profile + Set profile:** switch the modem's own radio between FLIGHT and BEACON. This turns auto-follow off: the modem then stays on that profile until you change it or turn auto-follow back on.
  - **Auto-follow:** when ticked, the modem switches profile by itself whenever the rocket announces a switch, and scans both profiles after 15 s of silence. Keep it on unless you're testing.
  - **TX power + Set power:** the modem's transmit power for commands, 2–20 dBm.
  - **Reset counters:** zero the modem's packet counters.
  - **Bootloader…:** reboot the board into USB flashing mode (the RPI-RP2 drive). See [setup.md](setup.md#3-flash-a-board).

**Restart device…** (under the Device panel) restarts the board you're connected to, after asking. Over USB, the app reconnects by itself once the board is back. A flight computer only restarts in STANDBY: anything else is refused, with that reason. Through a ground station it restarts the station's modem.

### Link quality panel

One row per vehicle heard:

| Column | Meaning |
|---|---|
| Received | Frames received and accepted |
| Lost | Frames the rocket sent that never arrived, counted from gaps in the sequence numbers |
| Loss | Lost as a percentage. Orange above 0, red above 5 %. |
| Dup | Duplicates (the same frame heard twice), ignored |
| Reboots | How often the rocket restarted during this session |
| RSSI, SNR | Of the latest frame |
| Margin | Of the latest frame. Green ≥ 10 dB, orange ≥ 3 dB, red below. |
| Frame every | The average time between frames |
| Rejected | Frames from this vehicle that were thrown away, by reason (bad CRC, unsupported version…) |

The line below the table shows frames that couldn't be tied to any vehicle, the USB link's own counters, and a warning for every vehicle not heard from for more than 10 seconds.

### Commands panel

Commands are signed with a secret key, so the rocket only obeys you. Load the key the rocket was set up with (see [spacenav-cli.md](spacenav-cli.md#spacenav-keygen)): press **Key file…** or use **File → Load signing key…**. The key is remembered.

The command buttons are greyed out, with the reason shown above them, when commands can't be sent: no device connected, a flight computer connected directly, a recording playing, or no key loaded.

| Button | Command | Notes |
|---|---|---|
| Ping | `ping` | Checks that commands get through |
| Request status | `status` | The rocket sends a STATUS frame right away |
| Request ID | `id` | The rocket sends its callsign and firmware version |
| Locate on / off | `locate on` / `locate off` | The locator buzzer, for finding the rocket after landing |
| Camera on / off | `camera on` / `camera off` | The camera (GPIO9 on the flight computer). The Vehicle panel's Flags show `CAMERA_ON` while it's on. |
| Save config | `save-config` | Saves the staged configuration to the rocket's flash |
| Disarm | `disarm` | Back to STANDBY |
| Restart vehicle… | `reboot` | Asks for confirmation. Restarts the flight computer about 2.5 s after it acknowledges (its log is saved first). **STANDBY only**: armed, in flight or recovering, it's refused. |
| **ARM…** | `arm` | Asks for confirmation first. Only on the pad with everyone clear. |
| Reset sensor | `reset gnss` / `radio` / `imu` | Restarts that sensor |
| Set beacon interval | `beacon N` | How often the rocket beacons after landing. RECOVERY state only. |
| Switch radio… | `radio flight|beacon POWER` | Asks for confirmation. The rocket announces the switch and changes profile; the modem follows. **Send any command, such as Ping, within 10 s** to confirm, or the rocket switches back by itself. |

The text box below the buttons takes any command the `spacenav command` tool understands, typed the same way (e.g. `locate on`, `reset gnss`). Hover over the box for the full list. Press Enter or **Send**.

The log at the bottom shows each command (`→`) and its answer (`←`): OK; REFUSED_STATE (the rocket won't do it in its current state, e.g. `beacon` in STANDBY); PENDING_CONFIRM (a radio switch waiting for your confirming command); BAD_ARGS; AUTH_FAILED (wrong key); BUSY; FAILED; or "no answer after every attempt". The app retries a command up to 4 times, waiting longer when the rocket's frames are further apart, and the rocket recognises retries, so a command never runs twice.

### Tracker panel

Shown when connected to a ground station (a tab next to Commands). It controls the antenna tracker through the station. The full guide is [tracker.md](tracker.md).

**What it shows:**
- **The state:** DISABLED, IDLE, MOVING, HOMING, FAULT, or FOLLOWING vehicle N. If following can't point yet, it says why: no station position, no vehicle position, elevation not homed…
- **Azimuth and Elevation** in the mount's angles (elevation 0 = straight up, −90 = the switch side), each with its target and speed
- **Aiming at:** the vehicle's true direction and distance while following
- **Homed**, **Drivers** (OK, not answering, or hot) and **Fault**

**Controls** (need command rights, like Commands):

| Control | Does |
|---|---|
| **Enable / Disable** | Motor power on or off. Enable also clears a fault. Disabled, the axes turn by hand and elevation must be homed again. |
| **Home elevation** | Finds the switch; that point becomes −90° |
| **Stop** / **EMERGENCY STOP** | Smooth stop, or stop at once with the motors off |
| **Jog by** + **Az − / Az + / El − / El +** | Move by that many degrees |
| **Go to (mount)** | Mount angles |
| **Point at (sky)** | A true direction: azimuth from true north, elevation above the horizon |
| **Follow vehicle** / **Stop following** | Track that vehicle continuously |
| **Front faces … Calibrate north** | After pointing the mount's front at something of known true azimuth |
| **Station & tracker settings…** | Every station and tracker setting (also **Settings → Station & tracker…**). Save writes the tracker's settings to its flash and the station's to its settings file. |
| **Restart tracker…** | Restarts the motion controller. It comes back in a few seconds with the motors off and elevation not homed. |

### Frames panel

Every frame received, newest at the bottom: time, vehicle, sequence number, type, flight state, RSSI, SNR, margin and a one-line summary of the contents. Event frames the rocket repeats for reliability are marked "(repeat)". **Hide STATUS** hides the once-a-second STATUS frames, and **Pause** stops the table scrolling while you read it (new frames are still received). The newest frames are kept: older ones scroll off the top once the table is full.

### Events panel

The important moments, in order: connection and replay start and end, flight events from the rocket (launch, apogee, landing…, each listed once even though the rocket repeats them), the modem's radio events (profile changes, auto-follow, scanning, recoveries), and the result of each command and device action.

## Connecting to a ground station

The ground station's Pi runs a service that records everything its modem hears and shares it with laptops over its Wi-Fi network ([ground-station-service.md](ground-station-service.md)).

1. Join the Wi-Fi network **SpaceNav-GS** (password: see [ground-station.md](ground-station.md#connecting-to-it)).
2. Pick **ground station · 192.168.4.1** in the Device list and press **Connect**. For another address (e.g. the Pi's Ethernet address on the bench), use **File → Connect to ground station…**. The app remembers the last few.

Everything then works as with a USB modem, with these differences:

- **The station signs commands** with its own copy of the vehicle key. The app doesn't need a key file, and the Commands panel says the key is "held by the ground station".
- **Commands need the station's Wi-Fi.** Connected any other way (e.g. over Ethernet), the app can watch but not command, and the Commands panel says so. For commanding over Ethernet, see the SSH tunnel in [ground-station-service.md](ground-station-service.md#who-may-send-commands).
- **You see the whole session so far.** When you connect, the station sends what it has recorded (up to a few hours), so the plots and the frame list start full.
- **Dropouts are handled.** If the Wi-Fi drops, the app keeps retrying every 2 seconds. When it's back it fetches only what it missed, so nothing is lost or counted twice. The status bar and the Events panel say when this happens. The station records throughout either way.
- **The Device panel** shows the station's modem (identity, status, radio controls) and a **Ground station** section:
  - Connection
  - You may: watch, or watch and command
  - Clock: where the station's time came from
  - Station GPS
  - Point at: azimuth, elevation and range from the station to the selected vehicle, once both have a GPS fix
  - Recording: the file it's writing
  - Clients: how many laptops are connected
- **The clock:** when the app connects from the station's Wi-Fi, it gives the station its own time. The Pi has no clock battery, so this matters without internet or GPS.
- **Record** saves a copy on the laptop as well, named `…-station.jsonl`.
- **Bootloader…** doesn't work through the station. Reflash boards with `tools/gs_flash.sh` ([ground-station.md](ground-station.md#flashing-boards-on-the-pi)).
- **Restart device…** restarts the station's modem; the station picks it up again by itself. **Settings → Restart ground station service…** restarts the station's software (about 5 s, then the app reconnects).

## Typical uses

**Bench test with a flight computer and a modem.** Plug in the modem, pick it in **Device**, press **Connect**. The rocket's state appears within a few seconds. Load the key, press **Ping**, and the log should show `OK`. [bench-test.md](bench-test.md) has the full checklist; every step that uses `spacenav monitor` or `spacenav command` can be done here instead.

**Launch day with the ground station.** Power up the ground station, join SpaceNav-GS, connect to **ground station · 192.168.4.1**. The station records everything whatever the laptop does.

**Launch day with a modem on the laptop.** Leave **Record** ticked. Watch the Vehicle panel and the margin column. After landing, the rocket switches to BEACON and the modem follows it. Use the GPS position and **Locate on** to find it.

**Looking at an old flight.** **Open recording…**, pick the file, choose a speed.

**Checking a flight computer without a modem.** Plug the board in and connect to it. The Device panel shows its firmware, faults and uptime. For more detail, use its console ([console.md](console.md)).

## Troubleshooting

| Problem | What to do |
|---|---|
| `spacenav-app: command not found` | Activate the environment (`source .venv/bin/activate`), or run `.venv/bin/spacenav-app`. If that doesn't exist either, run the install command above. |
| `No module named 'PySide6'` | The `[gui]` extra isn't installed. Run `.venv/bin/python -m pip install -e "ground[serial,gui]"`. |
| The Device list says "no SpaceNav devices found" | Check the cable (some are charge-only) and that the board is running SpaceNav firmware, not sitting in the bootloader as the RPI-RP2 drive. `spacenav ports` should list it. |
| "Could not open …: … is already in use by another program" | Only one program can use a link port at a time. Close `spacenav monitor`, another `spacenav-app` window, or anything else using that port. The console port is separate and can stay open. |
| Connected, but the Vehicle panel says "no vehicle heard yet" | Check that the rocket is powered and its radio is healthy (its console: `RADIO STATUS`). Check that the modem's Status shows radio RX, and that auto-follow is on so it finds the rocket's profile. |
| Commands always end in "no answer after every attempt" | The rocket may not be hearing the modem: check "uplink heard" in the Vehicle panel and the modem's TX counter. Make sure the vehicle number in the toolbar is right. |
| Every command answers AUTH_FAILED | The key file doesn't match the rocket's key, or the rocket has no key set. Load the right one, or set the rocket's key ([spacenav-cli.md](spacenav-cli.md#spacenav-keygen)). |
| The plots are in a mess | **Reset layout** above the plots |
| The panels are in a mess | Drag them back, or delete all saved settings (layout, key file, plots): `defaults delete com.spacenav.GroundApp` on macOS, then restart the app. |
| The window has no Vehicle, Link, Commands or Frames panels | A flight computer is connected directly, and those panels are hidden on purpose. Connect a modem or handheld. Otherwise, use the **View** menu. |
