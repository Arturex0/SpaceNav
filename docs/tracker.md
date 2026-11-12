# The antenna tracker

The tracker points the ground station's antenna at the rocket. It's two stepper motors (azimuth and elevation), each on a TMC2209 driver, controlled by a Raspberry Pi Pico running `firmware/tracker`: the **motion controller**. The Pico plugs into the ground station Pi by USB. The station service tells it where to point, and you control it from the app's **Tracker** panel.

**Status:** built and tested on the bench tracker:
- the driver UART (auto-detected)
- motion on both axes, with smooth retargeting mid-move
- tracking a moving target
- elevation homing on the limit switch
- control from the app through the station

Following a real flight is untested so far.

## The mount and its angles

| Axis | Turns | Angle convention |
|---|---|---|
| **Azimuth** (horizontal) | Forever: there's a slip ring, so no end stops and no limits | Increases **clockwise** seen from above. The station adds a north calibration to turn this into true azimuth. |
| **Elevation** (tilt) | −90° to +90° | **0° = straight up**, −90° and +90° = the two horizons. The home switch is at **−90°**. |

Because elevation goes over the top, every direction can be reached two ways: leaning toward it, or turned round 180° and leaning back over the top. The station picks whichever needs less azimuth movement. A rocket passing almost overhead is then followed smoothly, instead of the mount spinning 180° in azimuth at the top.

## Who does what

| | Ground station Pi (`spacenav-station`) | Pico motion controller (`firmware/tracker`) |
|---|---|---|
| Decides | **Where** to point: from the station's GPS and the rocket's, predicting ahead between frames | **How** to get there: smooth motion within the speed and acceleration limits |
| Knows | Station position, north calibration, which vehicle to follow | Steps per degree, limits, homing, driver settings |
| Timing | Sends a target (position + rate) 10 times a second | Times every step pulse from a hardware timer, to about 1 µs |
| Safety | Stops sending targets when there's nothing to follow | Stops by itself at its limits and when targets stop arriving. Turns the motors off on a driver fault or E-stop. |

### Why not G-code

The Pi talks to the Pico with the same binary USB link protocol as the modem and the flight computer, not G-code:
- **Different shape of problem.** G-code is a queue of moves to positions. Tracking is a stream of targets with velocities that *replace* each other; a queued move to where the rocket *was* is wrong.
- **Feedback.** The link carries typed status 20 times a second, plus faults and driver readings.
- **Integrity.** Every frame has a CRC, requests are matched to responses, and there are heartbeats and version checks.
- **Free tooling.** `spacenav ports` and `spacenav bootloader` work on it, and the existing Python link code drives it.

## Wiring

This is how the bench tracker is wired now (checked with the `PINTEST` console command, below):

| Pico pin | GPIO | Goes to |
|---|---|---|
| 1 | GP0 | UART TX → **1 kΩ resistor** → PDN_UART of **both** drivers |
| 2 | GP1 | UART RX → PDN_UART of both drivers (directly) |
| 4 | GP2 | **Elevation** driver STEP |
| 5 | GP3 | Elevation driver DIR |
| 6 | GP4 | Elevation driver EN (active low) |
| 7 | GP5 | Elevation home switch (normally open) → GND (pin 8) |
| 9 | GP6 | **Azimuth** driver STEP |
| 10 | GP7 | Azimuth driver DIR |
| 11 | GP8 | Azimuth driver EN (active low) |
| 36 | 3V3 (OUT) | VIO / VDD of both drivers (logic supply) |
| GND | GND | Both drivers' GND and the motor supply's negative: **one common ground** |

**Driver addresses:** the two drivers share the UART and are told apart by their MS1/MS2 pins. On this tracker the azimuth driver is **address 2** (MS2 high) and elevation **address 0** (both low).

**Every pin is configurable** (app: Settings → Station & tracker → Drivers & pins). The firmware reads the pins from its saved settings at power-up, so a re-wired tracker needs no new firmware. Pin changes take effect after **Save** and a power cycle of the tracker.

### ⚠ No pull-up resistors on EN yet

The EN lines have no pull-ups. EN is active low, and the Pico's pins idle with weak pull-downs, so **the drivers are enabled whenever the Pico isn't actively holding EN high**: while it's unplugged, resetting, or in its bootloader. The motors don't move then (nothing sends steps), but they're powered at full current and get warm.

The firmware drives both EN pins high as the very first thing it does. To close the gap, add a **10 kΩ resistor from each EN pin to 3V3**.

### Power and motors

- **Motor supply (VM):** 12–24 V. Put a **100 µF or larger** capacitor across VM and GND at each driver, rated above the supply voltage.
- **Pico:** powered by its USB cable from the Pi. Never feed the motor supply into the Pico.
- **Never plug or unplug a motor while its driver is powered.** It destroys the driver.
- **Motor current** is set in software, not with the module's potentiometer: 1000 mA RMS while moving, 400 mA standing still, for the 1.5 A motors.

## Defaults (this tracker)

| | Azimuth | Elevation |
|---|---|---|
| Motor | 200 steps/turn, 16 microsteps (the driver interpolates to 256) | same |
| Gearing (motor turns : axis turns) | 120 : 19 → 56.14 steps/° | 168 : 19 → 78.60 steps/° |
| Max speed / acceleration | 30°/s, 60°/s² | 20°/s, 40°/s² |
| Current moving / standing | 1000 / 400 mA | 1000 / 400 mA |
| Limits | none (slip ring) | −90° … +90° |
| Direction | reversed in software, so positive = clockwise | as wired, positive = away from the switch |
| Homing | — (set by calibration) | toward the switch at 8°/s, back off 3°, return at 1.5°/s; switch = −90° |

Other settings:
- **Quiet mode:** StealthChop always on (`stealth_max_speed` 0)
- **Moving-target watchdog:** 1 s (`target_timeout_ms`)
- **Driver sense resistors:** 110 mΩ

All of these can be changed from the app.

## How the motion controller works

**Step engine (`stepper.c`, `motion_plan.c`).** Each axis has a hardware timer alarm. Its interrupt fires exactly when a step is due: it pulses STEP, counts the step, and plans the next one. The two axes run at the same time and independently, and nothing in the main loop blocks them.

The planner runs after every step. It aims for

    v_des = target_rate + sign(e) · √(2·A·|e|)     (e = target − position, clamped to ± max speed)

`√(2·A·|e|)` is the fastest speed that can still stop in time, so the axis brakes onto the target instead of overshooting. Adding the target's own rate makes it follow a moving target at that target's speed, rather than chasing it in bursts. The speed changes toward `v_des` as fast as the acceleration limit allows: over one step, v² changes by at most 2A, and each step is timed for the speed changing linearly across it.

The result:
- trapezoidal speed profiles between fixed points, arriving within one step of the target
- **a new target takes effect on the very next step**, from the current position and speed: no stop, no detour to the old target
- moving targets followed to within about 0.02°

`tests/host/test_motion.c` simulates this planner step by step and checks:
- the speed and acceleration limits always hold
- moves settle without hunting
- retargets, including direction reversals, stay smooth
- tracking stays accurate

**Drivers (`tmc2209.c`).** The drivers' one-wire UART runs on the Pico's PIO, so it works on any pins, in either order. At start-up each driver is configured:
- UART control, microsteps from the register, interpolation to 256
- StealthChop, motor currents (computed from the sense resistors), automatic hold current after 0.4 s

Every write is verified with the driver's own write counter. Once a second the firmware reads each driver's status:
- **over-temperature warning:** shown in the app
- **over-temperature or short circuit:** a fault, and the motors are turned off
- **a driver that reset** (motor power came on after the Pico): it's configured again

If neither driver answers, the firmware searches every pin order and address again.

**Homing (elevation).**
1. Moves toward the switch at the search speed.
2. Stops when the switch closes.
3. Backs off.
4. Approaches again at the slow speed.
5. Calls that point `home_position` (−90°).

The limits then take effect. If no switch turns up within `home_travel` (200°), or the switch is still pressed after backing off, it stops with a "homing failed" fault. Azimuth has no switch: its zero comes from calibration.

**Safety:**
- A moving target that isn't updated for `target_timeout_ms` stops being extrapolated, and the axis slows to a stop.
- Absolute elevation moves are refused until elevation is homed (relative jogs still work).
- Changing mechanical settings is refused while moving.
- Saving to flash is refused while moving, because flash writes pause the step timers.

## Calibrating

1. **Home elevation:** Tracker panel → **Home elevation**.
2. **Point the mount's front at something whose true azimuth you know:** a distant landmark (read its azimuth off a map), or the Sun (its azimuth for your time and place from any solar calculator). Use the jog buttons.
3. Enter that azimuth next to **Front faces** and press **Calibrate north**. The station stores the offset in its settings.
4. Check: **Point at (sky)** azimuth X, elevation Y should aim where you expect.

## Using it

**From the app** (connected to the ground station, see [app.md](app.md#tracker-panel)): the Tracker panel shows the state, both axes' position, target and speed, what it's aiming at, homing and driver health, and has the controls:
- enable, disable, home, stop, emergency stop
- jog
- go to mount angles, or point at a sky direction
- follow a vehicle
- calibrate north

**Settings → Station & tracker…** has every parameter.

**Following a vehicle:** press **Follow** with the vehicle's number. 10 times a second the station:
- works out the direction to the vehicle from its own position and the vehicle's last GPS positions, extrapolated `follow_lead_s` ahead
- converts that to mount angles (shortest azimuth path, over the top when that's shorter)
- sends it with the angular rates

Any manual command ends following. Following needs:
- elevation homed
- the station's position: its GPS fix, or a manual position in the settings
- a vehicle position less than 10 s old

The Tracker panel says which of these is missing.

**The console** (the tracker's text serial port, `/dev/spacenav/tracker-console` on the Pi):

| Command | Does |
|---|---|
| `STATUS` | State, both axes, drivers, the switch |
| `PROBE` | Finds the driver UART: which pin is TX/RX, which addresses answer, one-wire or not |
| `REG <address> <register hex>` | Reads one raw TMC2209 register, e.g. `REG 2 6F` for the azimuth driver's DRV_STATUS |
| `PINTEST` | Wiring check: pulses each STEP/DIR/EN pin and shows which driver input it reaches. The motors twitch by a few microsteps. |

## Flashing it

The Pico is on the Pi, so flash it from your Mac in one step (build first with `cmake --build build`):

```bash
tools/gs_flash.sh tracker
```

The script reboots the tracker into its bootloader over USB, copies the firmware onto it on the Pi, and waits for it to come back. A brand-new Pico, or one without SpaceNav firmware, needs its BOOTSEL button held while it's plugged in, once.

## The protocol messages

Defined in `schema/device_link.toml` (device link protocol 1.1). The tracker enumerates as USB product `0x4004`, device type TRACKER.

| Message | What |
|---|---|
| `TRACKER_GET_CONFIG` / `TRACKER_SET_CONFIG` / `TRACKER_SAVE_CONFIG` | All the settings above. Set takes effect at once; save keeps them across power cycles. |
| `TRACKER_TARGET` | Azimuth and/or elevation, absolute or relative, each with an optional rate. Replaces the previous target. |
| `TRACKER_STOP` | Smooth stop, or emergency (stop now, motors off) |
| `TRACKER_HOME` | Home elevation |
| `TRACKER_SET_POSITION` | "This axis is at this angle now" |
| `TRACKER_ENABLE` | Motors on or off (on also clears a fault) |
| `TRACKER_DRIVER_STATUS` | One driver's registers |
| `TRACKER_PROBE_UART` | Find the UART wiring and addresses |
| `REBOOT` (common to all boards) | Restart the controller (app: **Restart tracker…**) |
| `TRACKER_GET_STATUS`, `TRACKER_STATUS` (event, 20 Hz) | State, fault, flags (homed, switch, moving, drivers OK, over-temperature, at limit, tracking), positions, targets, speeds, step counts |

## Troubleshooting

| Problem | What to do |
|---|---|
| The Tracker panel says "no tracker" | Is the Pico on the Pi's USB? Does `ls /dev/spacenav/` on the Pi show `tracker-link`? Check `journalctl -u spacenav-station`. |
| "Drivers: not answering" | Is the motor supply on? (The drivers' UART runs from VM.) Run `PROBE` on the console. Check the 1 kΩ resistor and that both PDN_UART pins are on the line. |
| An axis moves the wrong way | Settings → Azimuth/Elevation → **Reverse direction** |
| An axis goes the same way whether jogged + or − | Its DIR wire doesn't reach the driver: run `PINTEST` |
| The wrong motor moves | Swap the axes' pins in Settings → Drivers & pins (then save and power-cycle), or swap the motor plugs (power off) |
| Moves are the wrong size | Check the gear ratio and microsteps in the settings |
| Homing fails "no switch within home_travel" | Is the switch connected to GP5 and GND, and does `STATUS` show it change when pressed? Is `home_dir` the way to the switch? |
| Motors hot while idle | Lower the standing current. Add the EN pull-ups if it's while the Pico is unplugged. |
