# Bench test: flight computer + modem

This walks through checking every part of the radio system on a desk, with one flight computer and one modem. Each step says what you should see. Do them in order: each one relies on the previous one working.

Before you start:

- Both boards are flashed ([setup.md](setup.md#3-flash-a-board)).
- **Both have antennas attached.**
- The `spacenav` command is installed, and you've run `source .venv/bin/activate` in your terminal ([setup.md](setup.md#4-install-the-spacenav-command)).
- Both boards are plugged into the computer by USB, a metre or so apart.

## 1. Both boards are visible

```bash
spacenav ports
```

You should see two lines for `flight` and two for `modem` (a console and a link each). If a board is missing, see [Troubleshooting](#troubleshooting).

## 2. Each board answers over USB

```bash
spacenav info --device modem
```

```bash
spacenav info --device flight
```

Each prints its device type, firmware version, protocol versions, unique id and a status line. In the modem's status:

- `radio_state=5` means the radio is listening.
- `rx_packets` should be climbing, because the flight computer is already transmitting.
- `faults=0` means no health faults.

## 3. The modem hears the flight computer

```bash
spacenav monitor --device modem
```

Within a couple of seconds you should get one line per second like:

```
23:58:27 veh 1 #721   status   STANDBY   rssi  -25 snr   8.8 margin  21.2  battery_mv=0 faults=0 lat=-2147483648 ...
```

| Part | Meaning |
|---|---|
| `veh 1` | Vehicle id 1 (the flight computer's default) |
| `#721` | The frame's sequence number. Gaps mean lost frames. |
| `status` | The message type. STATUS is sent once a second while on the ground. |
| `STANDBY` | The flight state the rocket reports |
| `rssi`, `snr` | Signal strength (dBm) and signal-to-noise ratio (dB) |
| `margin` | How far above the decoding limit the signal is, in dB. Above about 10 dB is comfortable. Near 0, frames start getting lost. |
| the rest | Every field of the message |

`-2147483648` is the "unknown" value. Indoors without a GPS fix, `lat`, `lon` and `gps_alt` show it, which is expected. `baro_alt` is the height above the pad from the barometer, in cm. On a desk it hovers within a few tens of cm of 0. If it's unknown, the barometer isn't working: check `BARO` on the console ([console.md](console.md#baro-barometer)). `battery_mv` is the flight computer's battery voltage in millivolts. It is `0` (unknown) when no battery is connected. With only USB connected it can still read around 5000 if the board feeds USB power onto its battery input. Compare with a multimeter, and use the `BATT` console command ([console.md](console.md#batt-battery-voltage)).

Every 10 seconds a summary line shows frames received, lost, duplicated and rejected. On a desk you should see 0 lost. Leave this running in its own terminal window for the next steps, and press Ctrl-C to stop it.

## 4. Set up command signing (one time)

Commands sent to the rocket are signed with a secret key that both the rocket and your computer know. Until the rocket has one, it refuses every radio command with `AUTH_FAILED`.

1. Create a key file. **Keep it private: anyone who has it can command your rocket.**

   ```bash
   spacenav keygen ~/.spacenav/vehicle1.key
   ```

   It prints a line like `CONFIG KEY 3F9A...` (64 hex digits).
2. Open the **flight computer's console** (port from `spacenav ports`, see [setup.md](setup.md#6-open-a-boards-console)) and type the printed line, then:

   ```
   CONFIG KEY 3F9A...the 64 digits...
   CONFIG CALLSIGN YOURCALL
   CONFIG SAVE
   ```

3. **Reboot the flight computer** by unplugging and replugging it, or power-cycling it. Saved settings take effect at the next boot.
4. Check on the console with `CONFIG SHOW`: it should say `key set / set`.

## 5. Send commands

The rocket must be in STANDBY (its normal state after power-up). **Stop the monitor from step 3 first** (Ctrl-C): only one program can use the modem at a time.

First, measure the command link:

```bash
spacenav linktest --device modem --key-file ~/.spacenav/vehicle1.key --count 20
```

You should get `20/20 acknowledged`, nearly all on the first attempt, about 1 s each. Anything less, see [Troubleshooting](#troubleshooting).

Then single commands:

```bash
spacenav command --device modem --vehicle 1 --key-file ~/.spacenav/vehicle1.key ping
```

Expected: `ping: OK`. Behind the scenes, the modem waits for the rocket's next STATUS, transmits the command 30 ms after it ends (while the rocket is listening), and `spacenav` waits for the rocket's acknowledgement.

**To watch and command at the same time**, run the monitor with your key file and type commands into it ([details](spacenav-cli.md#sending-commands-from-the-monitor)):

```bash
spacenav monitor --device modem --key-file ~/.spacenav/vehicle1.key --hide status
```

Try the others:

| Command | What should happen |
|---|---|
| `status` | Prints `status: OK`, and an extra STATUS frame appears in the monitor |
| `id` | An `id` frame with your callsign appears in the monitor |
| `locate on` / `locate off` | The flight computer's buzzer beeps once a second / stops |
| `arm` | Prints `arm: OK`. The monitor shows `ARMED` and an `event` frame. The rocket refuses to arm (`FAILED`) if it has a critical fault, such as no GPS module. |
| `disarm` | Back to `STANDBY` |
| `reset gnss` | The GPS module is reset (STANDBY only) |
| `beacon 10` | `REFUSED_STATE` in STANDBY: it only works after landing (recovery) |
| `radio beacon 17`, then `ping`, then `radio flight 17`, then `ping` | The rocket announces a switch to the long-range profile and makes it, and the modem follows. The `ping` confirms it within 10 s; without it the rocket switches back by itself. Then back to FLIGHT. |

If you get `AUTH_FAILED`, the key on the rocket and the key file don't match (or the rocket wasn't rebooted after `CONFIG SAVE`). `REFUSED_STATE` means the command isn't allowed in the rocket's current flight state. The full table is in [spacenav-cli.md](spacenav-cli.md#spacenav-command).

## 6. Simulate a flight

Nothing detects launch or landing automatically yet, but you can force the flight states from the **flight computer's console** to watch how the telemetry changes. Watch the monitor while you do this.

| Type on the flight console | What the monitor should show |
|---|---|
| `MODE ARMED` | STATUS twice a second, state `ARMED`, and an `event` frame (it appears 3 times; the copies are marked `(repeat)`) |
| `MODE ASCENT` | `flight` frames 4 times a second, state `ASCENT`, a LAUNCH event. Commands are now refused: the rocket's receiver is off in flight. |
| `MODE DESCENT` | Still `flight` frames, state `DESCENT`, an APOGEE event |
| `MODE RECOVERY` | `flight` frames once a second for 60 s, then the rocket announces a switch to the long-range BEACON profile and changes. The modem follows it by itself. After that, a `beacon` frame every 5 s, with a `summary` frame every 6th time. `rssi`/`snr` change because the radio settings changed. |
| `MODE STANDBY` | Back to STATUS once a second. The rocket switches straight back to the FLIGHT profile without announcing it, so the modem goes quiet for about 15–20 s while it scans, then finds it again. |

In recovery, try `locate on` from the monitor prompt. It still works because the rocket listens for 1 s after every beacon, though each attempt takes a few seconds on the slow profile.

**`MODE` bypasses every safety check, including the arm check. Use it on the bench only.**

## 7. Range and packet-loss test

The test beacon sends numbered frames so the receiver can count losses exactly.

1. On the flight console, stop normal telemetry so it doesn't compete, and start the test beacon (every 250 ms, 50-byte frames):

   ```
   TELEM OFF
   RADIO BEACON 250 50
   ```

2. Watch the **modem's console**: each frame prints as `RX TEST seq=… lost=…/… (…%)` with RSSI and SNR. `spacenav monitor` also shows them as `test` frames.
3. Walk the flight computer away, or add attenuators, and watch the loss and margin change.
4. When you're done, on the flight console:

   ```
   RADIO BEACON OFF
   TELEM ON
   ```

The beacon works in either direction. Run it on the modem console instead to test the uplink path.

## 8. Record a session and play it back

```bash
spacenav monitor --device modem --log ~/spacenav-logs/bench.jsonl
```

Stop it with Ctrl-C after a while, then:

```bash
spacenav replay ~/spacenav-logs/bench.jsonl
```

The replay prints the same frames and the same loss statistics as the live session.

## Troubleshooting

| Problem | What to check |
|---|---|
| `no SpaceNav ... device found` | Is it plugged in, with a data-capable USB cable? Does `spacenav ports` list it? If the board is in BOOTSEL mode (RPI-RP2 drive), it isn't running firmware yet. |
| `write failed: Device not configured` | The board was unplugged (or reset) while `spacenav` was using it. Plug it back in and run the command again. |
| `... is already in use by another program` | Another `spacenav` (or a serial terminal) has that board's **link** port open. Close it, or use the monitor's command prompt instead of a second program. |
| Commands often need several attempts, or time out | Run `spacenav linktest`. On the modem's console, `LINK STATUS` should show `talk guard 30000 us`. On the flight console, `RADIO STATUS` shows `main loop: longest gap between radio_task() calls`: if that's well above 30 ms, the flight computer is too busy to switch back to listening in time. Raise the modem's guard (`LINK GUARD 50`) and report it. |
| `margin` drops by several dB for a few seconds while `rssi` stays the same | Something nearby is adding noise on the channel (another 433 MHz device, or interference on one of the boards). It's been seen on the bench without losing frames, but at long range it would cost packets. Note when it happens. |
| Monitor shows nothing | Is the flight computer powered with an antenna? `TELEM STATUS` on its console should say `on`. Is the modem's `radio_state` 5 (listening)? Was the modem left on the other profile? Wait 20 s for its scan. |
| `no STATUS from vehicle 1` | The modem isn't hearing the rocket: run `monitor` first. Or the rocket's vehicle id isn't 1: check `CONFIG SHOW` on its console. |
| `AUTH_FAILED` | Key mismatch, no key saved on the rocket, or it wasn't rebooted after `CONFIG SAVE`. |
| `REFUSED_STATE` | The command isn't allowed in the current flight state (e.g. most commands need STANDBY). |
| Linux: `permission denied` | Add yourself to `dialout`: see [setup.md](setup.md#5-find-the-serial-ports). |
