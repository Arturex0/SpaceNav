# The `spacenav` command

`spacenav` is the command-line tool for talking to SpaceNav boards from your computer. It uses each board's **link** serial port (the binary one), never the console.

Install it once and activate it in each new terminal ([setup.md](setup.md#4-install-the-spacenav-command)):

```bash
source .venv/bin/activate
```

Every subcommand has built-in help: `spacenav --help` and `spacenav <subcommand> --help`.

**Only one program can use a board's link port at a time.** If you start a second `spacenav` on the same board, it stops with `... is already in use by another program`, and the first one keeps working. To send commands while watching telemetry, type them into [`spacenav monitor --key-file ...`](#sending-commands-from-the-monitor) instead of using a second terminal.


**These are `spacenav` commands:** typed into your computer's terminal. `spacenav command` is the one that sends **radio commands** to the rocket. Commands typed into a board's own serial console (`LOG LIST`, `CONFIG ...`) are a different thing: [console.md](console.md). Overview: [README.md](README.md#three-kinds-of-commands-which-goes-where).

## Choosing a board: `--port` and `--device`

Every subcommand that talks to a board accepts:

| Option | Meaning |
|---|---|
| *(neither)* | Use the one SpaceNav board that's plugged in. If there are several, it lists them and asks you to choose. |
| `--device modem` / `flight` / `handheld` | Use the one board of that kind |
| `--port PORT` | Use exactly this serial port: the board's **link** port from `spacenav ports` |

## Through a ground station

`info`, `monitor`, `command` and `linktest` can also go through the ground station's service instead of a board on your USB ([ground-station-service.md](ground-station-service.md)). Give `--station ADDRESS` instead of `--port`/`--device`. On the station's Wi-Fi the address is `192.168.4.1`, and on the Pi itself it's `localhost`:

```bash
spacenav info --station 192.168.4.1
```

```bash
spacenav monitor --station 192.168.4.1
```

```bash
spacenav command --station 192.168.4.1 --vehicle 1 locate on
```

```bash
spacenav linktest --station 192.168.4.1 --count 20
```

Differences from a USB modem:

- **No `--key-file`:** the station signs commands with its own copy of the vehicle key.
- **Commands are only accepted from the station's own Wi-Fi network**, or from the Pi itself. From anywhere else these commands can watch, and commands are refused with that reason. `info` shows which you have.
- **`monitor` decodes the station's history first** (the session so far), without printing it, so its statistics cover the whole session. Then it prints new frames as they arrive. Typing commands works when you're allowed to command. `--log` saves everything, history included.
- **Several can run at once**, on one laptop or several: the station serves them all.
- `info` shows the station's state: the modem, whether you may command, the clock's source, its GPS, the recording file, and where to point for each vehicle with a GPS position.

## spacenav ports

Lists connected SpaceNav boards and their two serial ports.

```bash
spacenav ports
```

```
flight    console  /dev/cu.usbmodem14301   (serial E462D4404F3A1123)
flight    link     /dev/cu.usbmodem14303   (serial E462D4404F3A1123)
modem     console  /dev/cu.usbmodem1423201 (serial E66540F0A3966921)
modem     link     /dev/cu.usbmodem1423203 (serial E66540F0A3966921)
```

The serial number is unique to each board, so two modems are easy to tell apart. Exit code 1 if nothing is found.

## spacenav info

Identifies a board and prints its status.

```bash
spacenav info --device modem
```

```
device   MODEM  fw 0.2
link     1.0   radio protocol 1.0
id       e66540f0a3966921   capabilities <Capability.RADIO: 1>
status   device_time_us=515864242 faults=0 ... radio_state=5 profile=0 tx_power_dbm=17 ...
```

| Status field | Meaning |
|---|---|
| `device_time_us` | Microseconds since the board booted |
| `faults` | Health fault bits; 0 = healthy. The bits are listed in [console.md](console.md#status-led-and-buzzer). |
| `radio_state` | 0 no radio, 1 fault, 2 recovering, 3 idle, 4 sleep, **5 listening**, 6 transmitting, 7 receive window |
| `profile` | 0 = FLIGHT (fast), 1 = BEACON (long range) |
| `rest_mode` | What the radio does when idle: 0 standby, 1 listen, 2 sleep |
| `auto_follow` | 1 = the modem follows the rocket's radio profile switches by itself |
| `tx_*`, `rx_*` | Counters since boot: transmissions started/done/timed out; packets received, with bad CRC, without CRC, dropped |
| `recoveries` | How many times the radio needed an automatic reset |

The flight computer answers too (`--device flight`), but it has no radio service on this port, so its radio fields read 0.

## spacenav monitor

Prints every frame the modem (or handheld) receives, decoded, as it arrives.

```bash
spacenav monitor --device modem
```

```bash
spacenav monitor --device modem --log ~/spacenav-logs/flight1.jsonl
```

| Option | Meaning |
|---|---|
| `--log FILE` | Also append everything received to FILE (one JSON object per line), for [replay](#spacenav-replay) and later analysis. The file is written line by line, so it survives a crash or a pulled cable. |
| `--hide TYPES` | Don't print these frame types, comma-separated, e.g. `--hide status` to see only events, ACKs and the like. They're still counted and logged. |
| `--key-file FILE` | Lets you type commands while monitoring (below) |
| `--vehicle N` | Which vehicle typed commands go to (default 1) |

Each line has the time, vehicle id, sequence number, message type, the rocket's flight state, RSSI, SNR, link margin, and every field of the message. Lines for EVENT copies already shown end in `(repeat)`. Frames heard twice aren't printed again. [bench-test.md](bench-test.md#3-the-modem-hears-the-flight-computer) explains a typical line.

Message types you'll see: `status` (on the ground), `flight` (in flight), `beacon` and `summary` (after landing), `event` (something happened: armed, launch, apogee, landing, a fault...), `ack` (answer to a command), `id` (callsign, every 5 min), `test` (test beacon).

Every 10 s a summary per vehicle shows frames received, lost (with the percentage), duplicates, reboots seen, and frames rejected (by reason: bad CRC, wrong protocol version, too short...). Stop with Ctrl-C.

### Sending commands from the monitor

Start the monitor with your key file:

```bash
spacenav monitor --device modem --key-file ~/.spacenav/vehicle1.key --hide status
```

Then type any [command](#spacenav-command) (`ping`, `arm`, `locate on`, ...) and press Enter. The result appears in the stream, between the frames:

```
>>> sending locate on to vehicle 1...
03:51:10 veh 1 #546   ack      STANDBY   rssi  -36 snr   6.0 margin  18.5  ack_seq=5107 command=34 result=0 data=
>>> locate: OK
```

`help` lists the commands. Telemetry keeps printing while you type, so the line you're typing may get split by incoming frames; just finish typing and press Enter.
## spacenav command

Sends one signed command to the rocket through the modem and waits for the rocket's answer.

```bash
spacenav command --device modem --vehicle 1 --key-file ~/.spacenav/vehicle1.key ping
```

| Option | Meaning |
|---|---|
| `--vehicle N` | The rocket's vehicle id (`CONFIG SHOW` on its console; default 1) |
| `--key-file FILE` | The key file from [keygen](#spacenav-keygen). The same key must be saved on the rocket. |
| `--wait SECONDS` | How long to wait for the rocket's first STATUS (default 15). A command can't be signed before one has been heard. |
| `--seq-file FILE` | Where the command counter is kept (default `~/.spacenav/uplink_seq`). The rocket ignores commands that aren't newer than the last one it ran, so this file lets the counter keep going up across runs. |

The radio commands:

| Command | Does | Allowed when the rocket is in |
|---|---|---|
| `ping` | Nothing; checks the round trip | STANDBY, ARMED, CONFIG, RECOVERY |
| `status` | Asks for an immediate STATUS frame | STANDBY, ARMED, CONFIG |
| `id` | Asks for an immediate ID frame (callsign, firmware version) | any state with the receiver on |
| `arm` | Arms the rocket, in two steps: request, then confirm with a one-time token. Refused if a critical fault is active. | STANDBY |
| `disarm` | Back to STANDBY | ARMED |
| `locate on` / `locate off` | Beeps the buzzer once a second, to find the rocket | STANDBY, RECOVERY |
| `camera on` / `camera off` | Switches the camera: GPIO9 high = on, low = off. Off at every power-up. STATUS frames report it (`CAMERA_ON` flag). | STANDBY, ARMED, RECOVERY |
| `beacon SECONDS` | Changes the recovery beacon interval (1–3600 s) until reboot | RECOVERY |
| `radio flight DBM` / `radio beacon DBM` | Switches the radio profile and transmit power (2–20 dBm). The rocket announces it, the modem follows, and if your next command doesn't arrive within 10 s the rocket switches back by itself. | STANDBY, RECOVERY |
| `reset gnss` / `reset radio` / `reset imu` | Hardware-resets a sensor (`imu` isn't wired to a reset pin yet, so it answers FAILED) | STANDBY |
| `save-config` | Writes settings changed over radio to flash (they apply after a reboot) | STANDBY |
| `reboot` | Restarts the flight computer about 2.5 s after acknowledging. It saves the flight log first, and cancels itself if the vehicle left STANDBY meanwhile. | STANDBY |

The answer is printed as `<command>: <RESULT>`. Exit code 0 only for `OK`.

| Result | Meaning |
|---|---|
| `OK` | Done |
| `PENDING_CONFIRM` | Internal first step of `arm`; you won't normally see it |
| `REFUSED_STATE` | Not allowed in the rocket's current flight state (table above) |
| `BAD_ARGS` | A value out of range, or an expired arm token |
| `AUTH_FAILED` | Signature didn't check out: wrong key, no key on the rocket, or it wasn't rebooted after saving the key |
| `BUSY` | The rocket is busy with something that conflicts (e.g. a radio switch already in progress) |
| `UNKNOWN_COMMAND` | The rocket's firmware doesn't know this command |
| `FAILED` | Tried and failed (e.g. arming with a critical fault, camera not supported) |

How a command travels: `spacenav` hands it to the modem, which waits for the rocket's next frame, then transmits it 30 ms after that frame ends, while the rocket is listening. In STANDBY that's at most about 1 s away; after landing (beacons every 5 s) it can take several seconds.

If no answer arrives, the identical command is resent, up to 4 attempts in total. Each attempt waits a bit longer than the rocket's frame spacing: about 2.3 s in STANDBY, 1.5 s when armed, 8 s in recovery. The rocket recognises a repeat and only answers again; it never runs a command twice. After the last attempt you get `no ACK ... after 4 attempts`.

Typing the command and its argument as one quoted word works too: `spacenav command ... "locate on"`.

## spacenav linktest

Measures how reliable the command link is: it pings the rocket repeatedly and reports each result.

```bash
spacenav linktest --device modem --key-file ~/.spacenav/vehicle1.key --count 20
```

```
pinging vehicle 1 (STANDBY) 20 times...
    1: OK         attempts 1   1.25 s
    2: OK         attempts 1   0.99 s
  ...
20/20 acknowledged, 20 on the first attempt
round trip: median 1.00 s, worst 1.25 s (includes waiting for the vehicle's next talk window)
downlink meanwhile: 41 frames, 0 lost (0.0%), last margin 16.5 dB
```

| Option | Meaning |
|---|---|
| `--key-file FILE` | Needed: pings are signed commands like any other |
| `--vehicle N` | Default 1 |
| `--count N` | How many pings (default 20) |

What healthy looks like: every ping acknowledged, nearly all on the first attempt, a round trip of about 1 s in STANDBY (0.5 s armed), and 0 downlink frames lost. Exit code 0 only if every ping was acknowledged.

## spacenav keygen

Creates a new random key file and prints the console line that installs it on the rocket.

```bash
spacenav keygen ~/.spacenav/vehicle1.key
```

```
wrote /Users/you/.spacenav/vehicle1.key
on the flight computer console (then CONFIG SAVE and reboot):
  CONFIG KEY 3F9A...
```

The file is readable only by you, and keygen never overwrites an existing file. Keep it private: anyone with it can command the rocket.

## spacenav replay

Plays back a file recorded with `monitor --log`, printing exactly what the monitor would have shown, followed by the loss statistics.

```bash
spacenav replay ~/spacenav-logs/flight1.jsonl
```

It doesn't need any hardware. Because the log keeps every radio frame byte for byte, newer versions of the software can decode old recordings again.

## spacenav log

Reads the flight computer's binary flight logs: the `FLTnnnnn.BIN` / `LOGnnnnn.BIN` files on its USB drive in CONFIG mode ([log-tools.md](log-tools.md)). No hardware needed.

```bash
spacenav log info FLT00012.BIN LOG00011.BIN
```

Per file: session, firmware, boot number, time covered, start time (UTC), records of each kind, damaged or rewritten pages.

```bash
spacenav log export FLT00012.BIN
```

Writes `FLT00012.TXT` (the text log format) into the current folder; `-o name.txt` to choose the name, `--split DIR` for one CSV per record type with headers. Old text logs pass through unchanged.

## spacenav bootloader

Reboots a board into its USB flashing mode, so you can load new firmware without pressing BOOTSEL.

```bash
spacenav bootloader --device modem
```

The board reappears as the **RPI-RP2** drive. Copy a `.uf2` onto it, or use picotool ([setup.md](setup.md#3-flash-a-board)).

## spacenav reboot

Restarts a board, as if its power was cycled:

```bash
spacenav reboot --device modem
```

- **A board on your USB:** `--port` / `--device` as usual. A **flight computer only restarts in STANDBY**; otherwise it refuses, and the command says so. The modem, handheld and tracker always restart.
- **Through a ground station:** restarts the station's modem (`--what modem`, the default), its tracker (`--what tracker`), or the station service itself (`--what station`). Restarting needs command rights, the same as commands.

```bash
spacenav reboot --station 192.168.4.1 --what tracker
```

The station picks a restarted modem or tracker up again by itself, within a few seconds. To restart the **flight computer by radio**, use the `reboot` vehicle command: `spacenav command --vehicle 1 reboot` (STANDBY only).

## Files spacenav uses

| Path | What |
|---|---|
| your key files | 64 hex digits, created by `keygen` |
| `~/.spacenav/uplink_seq` | The command counter (see `--seq-file`). Deleting it is harmless: a random start value is picked, and the rocket accepts the first command after each boot whatever its number. |
| your `--log` files | JSON lines, one per received event |
