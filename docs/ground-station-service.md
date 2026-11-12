# The ground station service

`spacenav-station` is the program that makes the Raspberry Pi a ground station. It starts by itself when the Pi boots and:

- **owns the radio modem:** finds it on USB, and picks it up again if it's unplugged and plugged back in
- **records everything** the modem receives, on the Pi's SD card, from power-on to power-off, whether or not a laptop is connected
- **serves it to any number of laptops** over the network: the desktop app and the `spacenav` command connect to it instead of to a USB modem
- **sends commands** for those laptops, signed with the vehicle key it holds, one at a time
- **keeps the Pi's clock right:** the Pi has no clock battery, so it takes the time from its GPS, or from a connected laptop
- **works out where to point:** azimuth, elevation and range from the station to each vehicle
- **drives the antenna tracker:** finds the motion controller on USB, follows a vehicle 10 times a second, and takes manual commands from the app ([tracker.md](tracker.md))

```
 rocket ──LoRa──► modem ──USB──► Pi: spacenav-station ──Wi-Fi──► laptop: spacenav-app
                                   │      (port 8765)    └──────► laptop: spacenav ... --station
                                   └─ /var/lib/spacenav/recordings/*.jsonl
```

For the Pi itself (its Wi-Fi network, SSH, updating it), see [ground-station.md](ground-station.md).

## Connecting to it

The station listens on **port 8765**. Its address is **192.168.4.1** on its own Wi-Fi network (SpaceNav-GS). On the bench, its Ethernet address works too.

**Desktop app:** pick **ground station · 192.168.4.1** in the Device list and press **Connect**, or use **File → Connect to ground station…** for another address. Or start it connected:

```bash
spacenav-app --station 192.168.4.1
```

Everything works as with a USB modem. The Device panel gains a **Ground station** section: connection, whether you may command, the station's clock, its GPS, where to point, the recording, and how many laptops are connected. See [app.md](app.md#connecting-to-a-ground-station).

**Command line:** add `--station ADDRESS` to `info`, `monitor`, `command` or `linktest`. No `--key-file` is needed, because the station signs commands:

```bash
spacenav info --station 192.168.4.1
```

```bash
spacenav monitor --station 192.168.4.1
```

```bash
spacenav command --station 192.168.4.1 --vehicle 1 locate on
```

See [spacenav-cli.md](spacenav-cli.md#through-a-ground-station).

### Who may send commands

Anyone who can reach port 8765 can **watch**. Only these may **command** (and change the modem's settings or set the clock):

- laptops on the station's own Wi-Fi network (192.168.4.0/24). It's password-protected, so joining it is the permission.
- the Pi itself, including SSH tunnels into it.

Anyone else, such as another computer on the Ethernet network, can only watch. The app shows "watch only", and commands are refused with that reason.

**Commanding over Ethernet on the bench:** tunnel through SSH, which needs your SSH key, so it's as safe as logging in:

```bash
ssh -N -L 8765:localhost:8765 spacenav-gs
```

Leave that running, and connect to the station as `localhost` (in the app: **File → Connect to ground station…**, address `localhost`). The station sees the connection coming from itself, so commands are allowed.

To change who may command, edit `command_from` in the settings (below).

## Managing the service

It runs as a systemd service named `spacenav-station`, under its own account `spacenav`.

| To | Run on the Pi |
|---|---|
| See whether it's running, and its last messages | `systemctl status spacenav-station` |
| Follow its log live | `journalctl -u spacenav-station -f` |
| Restart it (after changing settings) | `sudo systemctl restart spacenav-station`, or from the app: **Settings → Restart ground station service…** |
| Stop it (to use the modem directly with `spacenav monitor`) | `sudo systemctl stop spacenav-station` |
| Start it again | `sudo systemctl start spacenav-station` |
| Stop it starting at boot | `sudo systemctl disable spacenav-station` |

While the service runs, it holds the modem's link port. Other programs on the Pi use the station instead (`spacenav monitor --station localhost`), or stop the service first.

The log tells you when the modem connects or disconnects, each laptop that connects, every command (who sent it, and the answer), clock changes and GPS problems.

## Settings

`/etc/spacenav/station.toml`. Restart the service after changing it.

| Setting | Default | Meaning |
|---|---|---|
| `key_file` | `"/etc/spacenav/vehicle1.key"` | The vehicle key commands are signed with: the same key as on the flight computer ([spacenav-cli.md](spacenav-cli.md#spacenav-keygen)). Without it the station can watch but not command. |
| `listen` | `"0.0.0.0"` | Network address to listen on. `0.0.0.0` means every network. |
| `port` | `8765` | TCP port |
| `command_from` | `["127.0.0.0/8", "::1/128", "192.168.4.0/24"]` | Networks whose clients may send commands |
| `modem` | not set | The modem's link port, e.g. `"/dev/spacenav/modem-link"`. Not set: whichever modem is plugged in (or a handheld, if there's no modem). |
| `gps` | not set | The station GPS's serial port, e.g. `"/dev/serial0"` for one on the Pi's header, or `"/dev/ttyACM0"` for a USB one. It must output NMEA. Not set: no station GPS. |
| `gps_baud` | `9600` | The GPS's serial speed |
| `history` | `50000` | Records kept in memory for laptops that connect later (about 2 to 3 hours of telemetry) |

The same settings can be given on the command line when running `spacenav-station` by hand. Run `spacenav-station --help` for the list.

**The vehicle key** is `/etc/spacenav/vehicle1.key`, readable only by root and the service. To replace it, from your Mac:

```bash
ssh spacenav-gs 'sudo tee /etc/spacenav/vehicle1.key >/dev/null && sudo chmod 640 /etc/spacenav/vehicle1.key && sudo chgrp spacenav /etc/spacenav/vehicle1.key && sudo systemctl restart spacenav-station' < ~/.spacenav/vehicle1.key
```

## Recordings

Every time the modem connects, the station starts a new file in `/var/lib/spacenav/recordings/`, named like `20261111-171611-modem.jsonl`. They're in the same format as `spacenav monitor --log` and the app's own recordings, so the app opens them and `spacenav replay` plays them.

Your login user is in the `spacenav` group, so you can copy them off without sudo:

```bash
rsync -av spacenav-gs:/var/lib/spacenav/recordings/ ~/spacenav-logs/station/
```

The app can also record its own copy while connected (its **Record** box). After a Wi-Fi dropout it catches up from the station, so its copy is complete too.

The file name uses the Pi's clock at the moment the modem connected. If the clock wasn't set yet (no internet, no GPS fix, no laptop connected), the name may show the wrong date. The times inside are corrected from then on.

## The clock

The Pi has no battery-backed clock. Without internet it starts with roughly the time it was last shut down. The station sets the clock from the best source it has, and never lets a worse source override a better one:

1. **internet time (NTP):** when the Pi has internet (Ethernet), the system sets it and the station leaves it alone
2. **the station's GPS:** once the GPS has a valid fix and date
3. **a laptop:** the app sends its own time when it connects, if it's allowed to command

The Device panel (Ground station → Clock) and `spacenav info --station` show which one the clock came from. A difference under 2 seconds is left alone. Dates before 2026 are ignored, which protects against old GPS modules that report a date about 20 years off.

A battery-backed clock module (DS3231, on I2C) would keep the time between power-ups. It's a planned add-on.

## Station GPS and pointing

With `gps` set and a fix, every status the station sends includes, for each vehicle whose GPS position it heard in the last 10 minutes:

- **azimuth:** degrees clockwise from **true** north
- **elevation:** degrees above the horizon
- **range:** straight-line distance

The app shows these for the selected vehicle in the Device panel's **Point at** row. The calculation is exact at any distance (WGS-84, local east/north/up frame).

**On this station** the GPS module is on the Pi's serial port: GPS TX → header pin 10 (GPIO15, RX), GPS RX → pin 8 (GPIO14, TX). It's configured as `gps = "/dev/serial0"` at 9600 baud. Another module goes the same way: find its port and speed, set `gps` and `gps_baud`, and restart. A GPS that only speaks SPI or I2C isn't supported.

**Without a GPS fix** (indoors, or no GPS), set the station's position by hand in the app: Settings → Station & tracker → Station → "Use this position instead of the GPS". It's also used if you'd rather not trust the GPS.

## Station settings

Besides `station.toml` (the service's own settings, above), the station keeps settings the app can change over the network: **Settings → Station & tracker…** in the app. They're stored in `/var/lib/spacenav/settings.json`:

| Setting | Default | Meaning |
|---|---|---|
| `tracker_north_deg` | 0 | The true azimuth the tracker's front faces when its azimuth reads 0. Set by **Calibrate north** ([tracker.md](tracker.md#calibrating)). |
| `follow_vehicle` | 0 | The vehicle the tracker follows (0 = none). Set by Follow / Stop following. |
| `follow_lead_s` | 0.3 | How far ahead to aim, to make up for the time a GPS position takes to arrive |
| `follow_rate_hz` | 10 | How often the tracker gets a new target |
| `min_elevation_deg` | −2 | Never aim lower than this |
| `allow_flip` | yes | Lean over the top when that needs less azimuth movement |
| `manual_position`, `station_lat`, `station_lon`, `station_alt_m` | off | The station's position, used instead of the GPS when on |

Changing them needs command rights, the same as sending commands.

## The antenna tracker

When the tracker's Pico is plugged into the Pi, the station finds it (`/dev/spacenav/tracker-link`) and:
- **forwards its live state** to every laptop, 10 times a second
- **passes the app's commands on:** home, jog, go to, point, stop, follow, calibrate, settings
- **follows the selected vehicle:** direction from the station's position and the vehicle's last two GPS positions, extrapolated slightly ahead, converted into the mount's angles, sent with angular rates

Everything about the tracker (wiring, how it moves, calibration) is in [tracker.md](tracker.md). The log shows the tracker connecting and every command sent to it.

## How it works (for developers)

The code is `ground/spacenav_ground/station/`:

| File | Role |
|---|---|
| `server.py` | `Station`: the modem loop, recording, history, the WebSocket server, commands, status |
| `client.py` | `StationClient`: the client side, used by the app (`app/sessions.py`, `StationSession`) and the CLI |
| `protocol.py` | Message names, the device requests clients may make, JSON helpers |
| `service.py` | The `spacenav-station` command: settings file, logging, signals |
| `modem.py`, `gps.py`, `nmea.py`, `clock.py`, `geo.py` | Finding the modem; the station GPS; the clock; pointing |

The service's install files are in `ground/deploy/`: the systemd unit, the default settings, the mDNS announcement and `install.sh`. `tools/gs_sync.sh` copies the code to `/opt/spacenav/src` on the Pi, installs it into `/opt/spacenav/venv`, and runs `install.sh`.

### The protocol

One WebSocket connection per laptop. Each message is one JSON object with a `"type"`.

**The station sends:**

| type | When | Contents |
|---|---|---|
| `hello` | first | `protocol` (1), `station` (name, version), `modem` (connected, port, the modem's identity), `may_command`, `key` (whether the station has a vehicle key), `time` |
| `history` | after `subscribe` | `records`: earlier records, oldest first, up to 500 per message. `final`: true on the last one (sent even when there's no history). |
| `record` | as it happens | `record`: one modem event in the recording format: `rx_frame` (a received radio frame, raw), `heartbeat`, `radio_event`, `tx_result` |
| `modem` | when the modem comes or goes | `connected`, `port`, `info` |
| `status` | once a second | `clock`, `gps`, `modem`, `recording`, `clients`, `key`, `pointing` (per vehicle: `azimuth_deg`, `elevation_deg`, `range_m`, `ground_m`, `age_s`), `position_source` (gps / manual), `tracker`, `uptime_s`, `time` |
| `tracker_status` | 10 times a second while a tracker is connected, and when it comes or goes | `connected`, `port`, `status` (the tracker's TRACKER_STATUS fields), `follow`, `follow_note` (what following is doing or waiting for), `flipped`, `aim` |
| `reply` | answering a request | `id` (the request's), `ok`, then `result`, or `kind` and `error` |

**The laptop sends:**

| type | Fields | Does |
|---|---|---|
| `subscribe` | `since`: a record time, or null | Starts the record stream, beginning with the history newer than `since`. After a dropout, the app passes the time of the last record it has, so nothing is missed or repeated. |
| `command` | `id`, `vehicle`, `words` (e.g. `["locate", "on"]`) | Signs and sends a vehicle command (the words `spacenav command` takes). The result has `result` and `result_name` (OK, REFUSED_STATE, …), `data`, `attempts`. |
| `device` | `id`, `request`, `fields` | A modem request: `get_status`, `reset_stats`, `set_profile` {profile}, `set_tx_power` {dbm}, `set_auto_follow` {enabled, vehicle_id}, `reboot` (restart the modem; the station adds the magic number). Raw transmissions and the bootloader aren't available over the network. |
| `station` | `id`, `action: "restart"` | Restarts the station service: it stops cleanly and systemd starts it again. |
| `set_time` | `id`, `unix` | Offers the laptop's clock (see [The clock](#the-clock)) |
| `tracker` | `id`, `action`, then the action's fields | The antenna tracker. Actions:<br>• `enable` {enabled}, `stop` {emergency}, `home`<br>• `jog` {axis: az/el, deg}<br>• `goto` {az, el} in mount angles, `point` {az, el} as a sky direction<br>• `set_position` {axis, deg}, `calibrate_north` {true_az}<br>• `follow` {vehicle}<br>• `probe`, `get_config`, `set_config` {fields}, `save_config`, `drivers`, `status`, `reboot`<br>Only `status`, `get_config` and `drivers` are allowed for watch-only clients. Any command that moves it ends following. |
| `settings` | `id`, `values` (object, or null to read) | Reads or changes the [station settings](#station-settings) |

Error kinds in a failed reply: `not_allowed` (watch only), `no_modem`, `no_key`, `bad_request`, `timeout` (the vehicle never acknowledged), `failed`.

The records are decoded by the client, using the same code that decodes a USB modem or a recording. So every client decodes, de-duplicates and counts losses exactly the same way, and a newer app can decode an older station's data.

A laptop that stops reading is disconnected after 5000 queued messages, so one stuck laptop can't slow down the others.

## Known limitations

- **One command source per vehicle power-up.** Commands carry a counter, and the flight computer ignores any number not higher than the last one it accepted, which protects against replayed commands. The station and a laptop with its own USB modem keep separate counters. If you command a vehicle directly from a laptop and then through the station (or the other way round) without restarting the vehicle, the second source's commands may be silently ignored. Restart the flight computer when switching, or use only the station. When the station was set up, its counter was started just past the Mac's.
- **No laptop-to-laptop coordination.** Two laptops allowed to command can both send commands. The station sends them one after the other, but nothing stops two people disagreeing.
- **The station GPS must be serial NMEA.**

## Troubleshooting

| Problem | What to do |
|---|---|
| The app can't connect | Is the laptop on SpaceNav-GS (or the same Ethernet network)? Does `systemctl status spacenav-station` on the Pi say `active (running)`? Is anything else using port 8765 (the log says so)? |
| "Watch only" though you want to command | Join SpaceNav-GS, or use the SSH tunnel above |
| "The ground station has no modem connected" | Plug the modem into the Pi. `ls -l /dev/spacenav/` should show `modem-link`. The log says what happened when it tried to open it. |
| "The ground station has no vehicle key" | Install the key (above), check `key_file` in the settings, restart |
| Commands come back AUTH_FAILED | The station's key isn't the one on the flight computer |
| Commands never get an answer, but frames arrive well | See "One command source per vehicle power-up" above |
| Clock shows "not set - may be wrong" | No internet, no GPS fix, and no laptop allowed to command has connected yet. Connecting the app from the station's Wi-Fi sets it. |
