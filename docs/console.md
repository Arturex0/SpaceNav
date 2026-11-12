# Board consoles

Every SpaceNav board has a text **console** on its first USB serial port. You see its debug messages there and can type commands. To find the port, run `spacenav ports` (it's the line marked `console`). Open it with any serial terminal, for example:

```bash
python -m serial.tools.miniterm /dev/cu.usbmodem14301
```

[setup.md](setup.md#6-open-a-boards-console) has more options.

Type a command and press Enter. Commands are case-sensitive (upper case) and at most 95 characters long. Unknown input is answered with `Unknown command: ...`.

## Commands on every board

### RADIO: radio bench tools

| Command | Does |
|---|---|
| `RADIO STATUS` | Radio state, settings, airtimes for common frame sizes, and every counter |
| `RADIO TX <text>` | Transmits the text as a raw packet (not a protocol frame). Useful for checking against other LoRa equipment. |
| `RADIO BEACON <ms> [bytes]` | Sends a numbered test frame every `<ms>` milliseconds (50–600000), optionally padded to `[bytes]` (21–255). The receiving board's console prints each with its loss count. |
| `RADIO BEACON OFF` | Stops the test beacon |
| `RADIO MODE STANDBY` / `LISTEN` / `SLEEP` | What the radio does between transmissions. LISTEN is needed to receive. |
| `RADIO WINDOW <ms>` | Listens once for up to `<ms>` milliseconds |
| `RADIO PROFILE FLIGHT` / `BEACON` | Switches the radio profile. FLIGHT is fast (SF9, 250 kHz); BEACON is long-range (SF11, 125 kHz). Both ends must match to hear each other. |
| `RADIO POWER <2-20>` | Transmit power in dBm. Above 17 dBm the radio chip is only rated for 1% transmit time. |
| `RADIO PRINT ON` / `OFF` | Whether every received packet is printed on this console (default on) |
| `RADIO RESETSTATS` | Zeroes the counters shown by `RADIO STATUS`, to measure from now on |

`RADIO STATUS` also shows `main loop: longest gap between radio_task() calls`: the longest the board's main loop has gone without servicing the radio. On the flight computer in STANDBY it's about 20 ms, mostly flash-log writes. The modem's talk-window guard (below) has to be longer than this for commands to be heard reliably.

Every received packet is printed (unless `RADIO PRINT OFF`):

- `RX TEST seq=… lost=…/… (…%)`: a test beacon frame, with the running loss count
- `RX frame type=0x01 down veh=1 seq=…`: any other protocol frame
- `RX raw … "text"`: something that isn't a protocol frame, e.g. from `RADIO TX`
- `RX BAD-CRC`: only if a corrupted-packet forwarding diagnostic was turned on

On the flight computer, all RADIO commands except `STATUS` and `PRINT` work only in CONFIG and STANDBY, never armed or in flight.

## Modem and handheld only

### LINK: the link to your computer

| Command | Does |
|---|---|
| `LINK STATUS` | The talk-window guard, whether auto-follow is on (following the rocket's profile switches) and scanning, and how many transmissions are queued |
| `LINK GUARD <0-500>` | How many milliseconds after the end of the rocket's frame the modem sends a queued command (default 30). The rocket needs a moment after transmitting before it's listening again. Too short, and commands get missed. It must stay well under 100 ms, the window the rocket keeps open. Resets to 30 at reboot. |

## Flight computer only

### Power-up and the button

- **Power up normally:** the board starts in **STANDBY**. It starts a new flash log session, sends STATUS once a second and listens for radio commands.
- **Hold the button while powering up:** the board starts in **CONFIG** mode. Its flight logs are available as a USB drive, and nothing is logged.
- **Press the button in STANDBY:** power-down. The log is flushed, a power-down chime plays, the radio sleeps, and the board halts until power is cycled.

### CONFIG: settings that survive power-off

Changes are *staged* first. `CONFIG SAVE` writes them to flash, and they take effect at the **next boot**, so a change can't cut off the radio session you're using.

| Command | Sets | Default |
|---|---|---|
| `CONFIG SHOW` | Prints the active and staged settings (the key is shown only as set / not set) | - |
| `CONFIG VEHICLE <1-254>` | Vehicle id, used in every radio frame | 1 |
| `CONFIG CALLSIGN <max 10 chars>` | Your callsign, sent in ID frames | NOCALL |
| `CONFIG KEY <64 hex digits>` | The command-signing key (create one with `spacenav keygen`) | not set |
| `CONFIG KEY CLEAR` | Removes the key (all radio commands then refused) | - |
| `CONFIG BEACON <1-3600>` | Seconds between recovery beacons | 5 |
| `CONFIG POWER <2-20>` | Transmit power, dBm | 17 |
| `CONFIG RATE <1-6>` | FLIGHT frames per second in flight | 4 |
| `CONFIG STATUSINT <0-3600>` | Seconds between STATUS frames in CONFIG mode (0 = silent) | 5 |
| `CONFIG SAVE` | Writes the staged settings to flash | - |

Settings can only be changed in CONFIG or STANDBY.

### TELEM: telemetry on/off

| Command | Does |
|---|---|
| `TELEM STATUS` | Shows whether telemetry is on, frames sent, queued events, the vehicle id, boot number, session nonce |
| `TELEM OFF` | Stops **all** transmissions (telemetry, acknowledgements). Use it on the bench without an antenna, or during range tests. |
| `TELEM ON` | Resumes |

TELEM resets to ON at every boot.

### BATT: battery voltage

`BATT` prints the battery voltage the flight computer measures, and how it got there:

```
Battery: 7.412 V
  ADC code 1534.25 of 4095, 1235 mV at GPIO 28
  divider 10000 / 2000 ohm (x6.000), full scale 19795 mV
```

The battery is measured through a resistor divider on GPIO 28: 10 kΩ from the battery to the pin and 2 kΩ from the pin to ground, so the pin sees a sixth of the battery voltage. The highest battery voltage it can measure is 19.8 V. The reading is averaged over about 40 ms. It goes out in every STATUS, FLIGHT and BEACON frame, and into the flight log 10 times a second (`BATT` lines, see [log-tools.md](log-tools.md)). Anything below 1 V counts as "no battery connected" and is sent as unknown.

To check it, measure the battery with a multimeter and compare. The ADC's reference is the board's 3.3 V supply, so expect it to be within a few percent. If the board's resistors turn out to be the other way round, swap `BATTERY_R_TOP_OHMS` and `BATTERY_R_BOTTOM_OHMS` in `boards/spacenav/battery.h` and rebuild.

The board also prints this once at power-up.

### BARO: barometer

`BARO` prints what the barometer (an MS5611 on the radio's SPI bus, chip select GPIO 21) is measuring:

```
Barometer (MS5611, SPI0, CS GPIO 21): ok
  PROM CRC ok: C1 40127 C2 36924 C3 23317 C4 23282 C5 33464 C6 28312
  pressure 100009 Pa (1000.09 hPa), temperature 20.07 C, 4 ms ago
  pressure altitude 110.13 m (ISA), 0.12 m above reference
  reference 100010.4 Pa (tracking), 18233 samples, 0 bad reads, 0 recovery resets
```

- **PROM**: the chip's factory calibration (C1-C6). `CRC BAD`, especially with every value 65535, means the chip isn't answering at all.
- **pressure, temperature**: the latest reading, compensated with the calibration (the datasheet's first- and second-order formulas). It measures about 90 times a second.
- **pressure altitude**: altitude in the standard atmosphere (1013.25 hPa at sea level). It shifts with the weather, so don't compare it with GPS altitude.
- **above reference**: height above the pad. This is what goes out as `baro_alt` in STATUS and FLIGHT frames. While on the ground (CONFIG or STANDBY) the reference follows the pressure slowly (about 10 s), so weather drift doesn't build up. From ARMED until the rocket is back in STANDBY it is frozen, so the whole flight is measured from the pad.

`BARO ZERO` sets the reference to the current pressure right away (CONFIG or STANDBY only).

The barometer also gives the board temperature in STATUS frames (the IMU's is used if the barometer isn't working), the `apogee` in SUMMARY frames (the highest `baro_alt` since arming), and the value of the APOGEE event. Every reading goes into the flight log as a `BARO` line ([log-tools.md](log-tools.md)).

If the barometer doesn't answer at power-up, or gives 5 bad readings in a row, `FAULT_BARO_0` is set (6 red pulses, blocks arming). It then retries the chip once a second without stopping anything else, and the fault clears by itself at the next good reading. `RESET BARO` retries straight away.

#### Testing the barometer in I2C mode

The MS5611's PS pin picks its interface: GND = SPI (what the firmware uses), 3.3 V = I2C. If PS ended up at 3.3 V on a board wired for SPI, `spacenav_baro_i2c_test.uf2` checks whether the chip works in I2C mode anyway. It's a separate test image (`firmware/baro_i2c_test/`), so the flight firmware is untouched. Flash it like any firmware ([setup.md](setup.md)) and open the console. It runs by itself after 3 seconds:

0. It checks its own bit-banged I2C on the IMU's bus first. The BNO055 must answer at 0x28, or the rest means nothing.
1. Levels of the four barometer lines with nothing driving them, and whether GPIO 21 can pull CSB low.
2. A scan of every I2C address, with the chip's SCLK on GPIO 18 as SCL and its SDI on GPIO 19 as SDA (then the two swapped), and CSB low (address 0x77) then high (0x76).
3. If the chip answers: its calibration with the CRC check, then a reading every 500 ms.

Commands: `SCAN` (run it again), `READ`, `STREAM ON|OFF`, `NOISE` (50 readings, standard deviation), `HALF <us>` (slower I2C clock), `BOOTSEL`. The radio is held in reset the whole time, because it shares those two lines. Put the flight firmware back afterwards: `spacenav bootloader --device flight` still works, then copy `spacenav_flight.uf2`.

### MODE: force a flight state (bench testing only)

`MODE CONFIG` / `STANDBY` / `ARMED` / `ASCENT` / `DESCENT` / `RECOVERY`

This forces the flight state so you can exercise the telemetry schedule, radio profile switch and recovery beacon on the ground ([bench-test.md](bench-test.md#6-simulate-a-flight)). **It bypasses every safety check, including the arm check.** Normal arming goes through `spacenav command ... arm`.

### RESET: hardware-reset a sensor

`RESET GNSS` or `RESET RADIO`: pulses the sensor's reset pin and re-initialises it. `RESET BARO`: the barometer has no reset pin, so it gets its software reset command, and its calibration is read again. Works only in CONFIG and STANDBY. `RESET IMU` isn't available yet (no reset pin wired).

## Status LED and buzzer

On SpaceNav boards (flight and handheld):

| What you see / hear | Meaning |
|---|---|
| Short green blink every 2 s | Healthy |
| Repeating groups of red pulses (with beeps) | A **critical** fault. The number of pulses says which one (below). Arming is refused. |
| Repeating groups of orange pulses | An **advisory** fault: worth fixing, doesn't block arming |
| One longer green flash | The last fault just cleared |
| A chime at power-up, a second chime a few seconds later | Booted; the second chime only plays if the power-on checks found no critical fault |
| **Two short beeps every 2 s** | **ARMED** (flight computer): waiting for launch. Keep clear. It stops once disarmed, or once it leaves ARMED (launch). |

| Pulses | Fault | Severity | Typical cause |
|---|---|---|---|
| 1 | IMU (`FAULT_IMU_0`, bit 0x01) | critical | BNO055 not answering |
| 2 | GPS (`FAULT_GPS_0`, 0x02) | critical | No data at all from the GPS module (not just "no fix") |
| 3 | Flash (`FAULT_FLASH_NOT_RESPONDING` 0x04 / `FAULT_FLASH_ID_MISMATCH` 0x08) | critical | NAND flash missing or wrong part |
| 4 | Log space (`FAULT_LOG_SPACE_LOW` 0x10 advisory / `FAULT_LOG_SPACE_FULL` 0x20 critical) | see severity | Offload logs soon / no room for a flight |
| 5 | Radio (`FAULT_RADIO_0`, 0x40) | critical | The radio couldn't be brought up. It keeps retrying every 2 s and clears itself if it recovers. |
| 6 | Barometer (`FAULT_BARO_0`, 0x80) | critical | The MS5611 isn't answering (calibration CRC bad) or keeps giving bad readings. It retries every 1 s and clears itself if it recovers. See [BARO](#baro-barometer). |

The hex values are the bits of the `faults` number shown by `spacenav info`, in STATUS frames, and on the console at boot (`Health status: 0x...`).
