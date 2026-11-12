# The antenna tracker (design)

**Status: planned, not built yet.** This is how the tracker will work and how to wire it, so the hardware can be put together now. The firmware (`firmware/tracker`) and the station's tracker module come next.

## Who does what

The tracker is split between the Pi and a Raspberry Pi Pico (RP2040), the **motion controller**, connected by USB.

| | Pi (`spacenav-station`) | Pico motion controller |
|---|---|---|
| Decides | **where** to point: azimuth/elevation from the station's and the rocket's GPS, predicting ahead when frames are lost | **how** to get there: smooth, acceleration-limited motion that never loses steps |
| Knows | the station's position and heading, the rocket's track, calibration offsets | motor steps, gear ratios, limits, driver settings |
| Timing | sends a target 10 to 20 times a second | generates step pulses in hardware (PIO), microsecond accurate |
| Safety | stops sending targets when there's nothing to track | stops by itself if targets stop arriving, at limits, on a stall or driver fault, or on E-stop |

That split keeps everything time-critical on the Pico, which runs nothing else, and everything that needs the radio data, GPS, maths and configuration on the Pi. Linux on the Pi can't generate clean step pulses itself, which is one reason the old setup's stepper control from the Pi was rough.

### What the motion controller is responsible for

- **Step generation** for two axes (azimuth, elevation) with the RP2040's PIO, so the timing is jitter-free whatever the CPU is doing
- **Motion planning:** follows targets with acceleration and speed limits (a trapezoidal profile). It uses the target's rate (degrees per second, sent by the Pi) as feed-forward, so it tracks a moving rocket smoothly instead of chasing it in jumps.
- **TMC2209 configuration over UART** at start-up: motor current, microstepping (16 with interpolation to 256), StealthChop for quiet slow tracking and SpreadCycle for fast slews, StallGuard sensitivity. It reads them back to confirm.
- **Homing:** finds each axis's zero with a switch, or without one using StallGuard (the driver senses the motor stalling against an end stop), then sets position to zero
- **Limits:** soft limits (elevation 0 to 90°; azimuth within a cable-wrap range such as ±270° unless there's a slip ring). It takes the shorter way round within the wrap.
- **Faults and watchdog:**
  - no target for 500 ms: it slows to a stop and holds
  - driver over-temperature, short or stall: it disables the motors
  - E-stop input: it disables the motors immediately
- **Status** about 20 times a second: position, speed, target, state (idle, homing, tracking, fault), limit and fault flags, driver temperature warnings

## How the Pi talks to it: not G-code

It uses **the same USB link protocol as the modem and the flight computer**: binary messages in COBS framing with a CRC, generated from `schema/` like every other message. G-code doesn't fit for these reasons:

- **G-code is a queue of moves to positions.** Tracking is a continuous stream of *targets with velocities* that replace each other. A queued move to where the rocket *was* is exactly wrong.
- **No structured feedback.** G-code answers `ok`. We want typed status at 20 Hz, faults and driver readings.
- **No integrity or versioning.** Our link has a CRC on every frame, request/response matching, heartbeats and protocol version checks, all already written and tested on both sides.
- **The tooling is free.** The Pico shows up in `spacenav ports`, reboots into its bootloader with `spacenav bootloader`, and the Pi uses the existing `DeviceLink` class. The same fake-device test approach works.

The Pico enumerates like the other boards (USB vendor `0xCAFE`, product `0x4004`, device type TRACKER). On the Pi it appears as `/dev/spacenav/tracker-link` once the udev rule gets that line. The planned messages, added to `schema/device_link.toml`:

| Message | Direction | Contents |
|---|---|---|
| `SET_TARGET` | Pi → Pico | azimuth, elevation (0.01°), azimuth rate, elevation rate (0.01°/s), a validity time (ms) |
| `JOG` | Pi → Pico | move by an offset (manual pointing, calibration) |
| `HOME` | Pi → Pico | home one or both axes |
| `STOP` | Pi → Pico | controlled stop; `ESTOP` cuts the motors |
| `SET_LIMITS` / `SET_MECHANICS` | Pi → Pico | soft limits, steps per degree (gear ratio × microsteps), max speed/acceleration |
| `DRIVER_CONFIG` | Pi → Pico | current, microsteps, StealthChop/SpreadCycle threshold, StallGuard threshold |
| `TRACKER_STATUS` | Pico → Pi (event, 20 Hz) | position, speed, target, state, flags, driver status |

Existing messages (`GET_INFO`, `PING` for clock sync, `HEARTBEAT`, `ENTER_BOOTLOADER`) work unchanged.

On the Pi, the station gets a tracker module that:
- picks the vehicle to follow
- turns its latest GPS position and velocity into a predicted azimuth/elevation (the pointing maths already runs: see [ground-station-service.md](ground-station-service.md#station-gps-and-pointing))
- applies the calibration offsets
- sends `SET_TARGET`
- reports the tracker's status to the app, which gets a Tracker panel (follow, stop, home, jog, calibrate)

## Wiring: Pico + two TMC2209 drivers

This assumes common TMC2209 stepper driver modules ("StepStick" format, e.g. BigTreeTech or FYSETC) and two stepper motors (azimuth, elevation).

### Signals

| Pico pin | GPIO | Goes to | Notes |
|---|---|---|---|
| 1 | GP0 (UART0 TX) | **1 kΩ resistor** → PDN_UART of **both** drivers | The TMC2209 UART is one wire for both directions. The resistor lets the driver answer on the same wire. |
| 2 | GP1 (UART0 RX) | PDN_UART of both drivers (directly, after the resistor) | The Pico hears its own transmissions too. The firmware discards that echo. |
| 4 | GP2 | Azimuth driver STEP | |
| 5 | GP3 | Azimuth driver DIR | |
| 6 | GP4 | Elevation driver STEP | |
| 7 | GP5 | Elevation driver DIR | |
| 9 | GP6 | EN of **both** drivers, plus a **10 kΩ pull-up to 3V3** | Active low. The pull-up keeps the motors disabled while the Pico boots or is unplugged. |
| 10 | GP7 | Azimuth driver DIAG | Stall/fault signal (for sensorless homing). Input. |
| 11 | GP8 | Elevation driver DIAG | |
| 12 | GP9 | Azimuth home switch → GND | Optional. Internal pull-up; switch closes to ground. |
| 14 | GP10 | Elevation home switch → GND | Optional |
| 15 | GP11 | E-stop sense → GND when pressed | Optional, plus the E-stop cutting motor power itself (below) |
| 36 | 3V3 (OUT) | VIO (sometimes labelled VDD) of both drivers | Logic supply. The drivers then speak 3.3 V, matching the Pico. |
| 3, 8, 13, 38… | GND | GND of both drivers, the motor supply's negative | **One common ground** for everything |

**Driver addresses.** Two drivers share one UART, so each needs its own address, set by its MS1/MS2 pins (in UART mode they're address pins, and microstepping is set over UART instead):

| Driver | MS1 | MS2 | Address |
|---|---|---|---|
| Azimuth | GND | GND | 0 |
| Elevation | VIO (3.3 V) | GND | 1 |

**Leave unconnected:** CLK (the internal clock is used), SPREAD if your module has it (set over UART), INDEX.

**Check your module first.** On some modules the PDN_UART pin isn't connected to the header until you close a solder jumper (some BigTreeTech versions), or it's labelled `UART` or `PDN`. Look at your module's documentation or schematic before wiring the UART.

### Power

- **Motor supply (VM):** 12 to 24 V, enough current for both motors (roughly the sum of the configured motor currents, plus margin). Put a **100 µF or larger electrolytic capacitor** across VM and GND at each driver, rated above the supply voltage. Most modules have only a small one, and voltage spikes from the motors can destroy the driver.
- **Pico:** powered by its USB cable from the Pi. **Don't** feed the motor supply into the Pico. If the Pico ever needs its own supply, use a 5 V regulator into VSYS through a Schottky diode.
- **E-stop:** a switch that breaks the motor supply (VM), plus GP11 so the firmware knows. Cutting VM always stops the motors, whatever the software does.
- **Never connect or disconnect a motor while the driver is powered.** It destroys the driver.

### Motors

Each driver's A1/A2 to one motor coil and B1/B2 to the other (check the motor's datasheet for the coil pairs: a multimeter shows a few ohms across a pair). If an axis turns the wrong way, the firmware's direction setting fixes it; no rewiring is needed.

### Setting the motor current

With UART, the current is set in software (`DRIVER_CONFIG`), not with the module's potentiometer. Start at about 70% of the motor's rated current and raise it if the axis skips under load. The drivers get hot at high current: give them heatsinks and some airflow.

## Pointing the right way: heading and level

The tracker turns relative to its own base, but the rocket's azimuth is relative to true north. The Pi needs the base's heading. Options, best first:

1. **Sight a landmark or the Sun:** jog the dish onto something whose azimuth is known (a distant landmark from a map, or the Sun's azimuth computed for the time and place) and press "this is azimuth X". This is exact and needs no extra parts.
2. **The BNO055 on the Pi:** there's one on the Pi's I2C bus (address 0x28), which the old setup used as a compass in its fusion (NDOF) mode. That's fine for a stationary ground station (the rocket's flight computer is a different case). But a magnetometer next to steppers, steel and a battery is easily off by many degrees, and it reads *magnetic* north, which needs your site's magnetic declination (look it up with the NOAA magnetic field calculator). Use it for a first rough heading and a tilt (level) check, then refine with option 1.
3. **Two GPS antennas** (moving-baseline RTK) give heading directly. They're more expensive; something for later.

The elevation zero comes from homing plus a known offset. A bubble level on the base, or the BNO055's tilt, confirms the base is level.

## Build order

1. Wire one driver and one motor; flash a bare test firmware that configures the driver over UART, reads its version register back, and turns the motor. This proves the UART and power wiring.
2. Add the second axis, homing and limits.
3. Add the device-link messages to the schema, `firmware/tracker`, and the station's tracker module, tested against a fake tracker first, then the real one.
4. Calibration (heading, elevation offset), and the app's Tracker panel.
5. Field test: track the flight computer carried by someone walking (its GPS on, telemetry running), then on a drone, then a rocket.
