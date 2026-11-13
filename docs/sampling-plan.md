# Step 0: fixed-rate sensor sampling - proposal

Status: **proposal, nothing built yet** (2026-11-12). This is step 0 of the [navigation plan](navigation-plan.md#15-roadmap): what has to change in the flight computer's main loop, sensor reading and logging before any navigation filter can work. It covers what the board does today (measured), how fast each sensor can go, how to run the sampling at a fixed rate, what to log and transmit, and an ordered work list with a "done when" for each item. Numbers in square brackets like [3] point to the [references](#references) at the end.

An illustrated version of this and the navigation plan, with charts and calculators, is in [navigation-plan.html](navigation-plan.html) (open it in a browser).

---

## The short answers

| Question | Short answer |
|---|---|
| **Does fusion need a fixed, predictable rate?** | It needs three things: every sample taken at a **known time** (to ~0.1 ms), **no missing samples**, and a rate **high enough for the motion and the vibration**. A perfectly constant rate is the easiest way to get all three, and the sensor's own anti-alias filter only works if the sampling is regular. |
| **What does the board do today?** | Measured on 2026-11-12: the IMU is read **58 times a second, not the 490 the code asks for**. Each main-loop pass takes ~17 ms (spikes to 29 ms), and the IMU is read once per pass. The barometer gets ~52 samples/s for the same reason. **The flight log is not recording at all** (see [below](#what-the-board-does-today-measured)). |
| **How fast can each sensor go?** | Today's BNO055: its internal processor refreshes the data at an unclear rate (reports range from ~100 to ~160 Hz [6]); one burst read takes ~0.5 ms on I2C. MS5611 baro: ~95 samples/s at the lowest noise. SkyTraq GPS: up to 20 Hz [7], but 9600 baud only carries ~1-2 Hz. Next board: an IMU with a FIFO can sample at 1-2 kHz (the ICM-42688-P can do up to 32 kHz [3]), a high-g accelerometer at 3.2 kHz [5]. |
| **Sample into the IMU's FIFO fast, read it in batches?** | **Yes, that's exactly the right concept** and how serious systems work (PX4 reads its IMUs at the full raw rate, e.g. 8 kHz, and hands the integrated result to its filter at 200 Hz [1][2]). One correction on units: IMUs sample in **kHz**; MHz is the bus clock. Proposed: **IMU at 1-2 kHz into its FIFO, MCU reads every 2-5 ms (200-500 Hz), and every sample is used** (integrated, not thrown away). The BNO055 has no usable FIFO, so on today's board the same idea is done with a hardware timer. |
| **Clean up the main loop how?** | Split the RP2040's two cores: **one real-time core** that only samples sensors, runs the navigation and (later) flight events, driven by a hardware timer or the IMU's interrupt; **one I/O core** for USB, radio, logging, console, GPS parsing and the rest. Plus fixing the slow parts: the BNO055 read (11 bus transactions per sample today), the per-sample console print, text logging, and the 1 MHz flash bus. [Work list](#the-step-0-work-list). |
| **Log and transmit all of it?** | **Log everything raw** at full rate, from arming until after landing. **Transmit about 1%**: the radio carries a few hundred bytes a second; the log needs ~20-60 kB/s. The radio gets the fused state, a few independent raw values and health flags. |
| **Max logging speed? A problem?** | The flash chip (W25N04KV, 512 MB) can take **megabytes per second** [10]. Today it's driven at **1 MHz** (the comment says 50 MHz), so one 2 kB page takes ~17 ms and blocks everything; that caps it at ~120 kB/s with the CPU stuck. At 31 MHz with DMA, a page takes ~0.5 ms and the CPU is free. Capacity isn't a problem: 512 MB holds ~3-4 hours of full-rate binary data. |
| **RTOS needed?** | **No, not now.** The RP2040's hardware does the hard part: two cores, hardware timers, DMA, interrupt priorities. A dual-core split gives the determinism without rewriting every module for thread safety. An RTOS (FreeRTOS supports both cores of the RP2040 [11]) stays an option for the I/O core later. [Options compared](#how-to-run-the-sampling-options). |
| **GPS for a 2-stage spaceshot?** | Every consumer receiver stops working above its limits: SkyTraq's sister modules state 18 km / 515 m/s and 4 g [7]; u-blox M10 states 80 km, 500 m/s and 4 g [8]. A spaceshot passes 500 m/s early in boost, so **GPS is out from boost until well into the descent**, and the barometer runs out of range above ~31 km. **The IMU carries the whole high part of the flight.** That makes IMU quality, timing and pad alignment the most important things on the next board. |

---

## What the board does today (measured)

Recorded from the flight computer's console on 2026-11-12, in STANDBY on the bench, with the current firmware. The console prints one line per IMU sample with its timestamp, so the real timing can be measured without changing any code.

| What | Intended | Measured |
|---|---|---|
| IMU sample interval | 2.04 ms (490 Hz) | **median 17.1 ms (58 Hz)**; 90% within 16.3-18.0 ms; 1% above 27.6 ms; max 28.9 ms (698 samples over 12 s) |
| Barometer rate | up to ~95/s | ~52/s (one step per main-loop pass) |
| Longest gap between radio services | - | 30.7 ms (`RADIO STATUS`) |
| GPS | - | 1 fix per second, NMEA at 9600 baud |
| Flight log | recording in STANDBY | **not recording** (below) |

**Why the loop is slow.** The IMU code only reads when 2 ms have passed, but then it reads once per main-loop pass, and a pass takes ~17 ms. Known contributors, in the order they're likely to matter:

1. **The BNO055 read is 11 separate I2C transactions per sample**: three calibration-status reads, four reads of unit-selection registers (the Bosch driver checks the units every time), then accelerometer, magnetometer, gyro and temperature separately. Each has its own start, address and stop. The BNO055 can also hold the bus while its internal processor is busy (clock stretching) [6]. Accelerometer, magnetometer and gyro are 18 consecutive registers, so **one burst read would do the job in ~0.5 ms**.
2. **Double-precision maths and text formatting on a CPU without a floating-point unit**: the driver converts to `double`, then each sample is printed to the console (`imudata: ...`) and, when logging, formatted into a 13-field CSV line.
3. **Everything else in the loop**: radio, telemetry, GPS parsing, battery, LED and buzzer, USB commands. The once-a-second spikes to ~28 ms line up with the 1 Hz GPS fix and STATUS frame.

The split between these isn't measurable without adding timing probes, so that's the first item of the work list.

**The flight log isn't recording.** The log keeps a table of at most 63 sessions, and this board's table was already full on 2026-10-31. When it's full, `log_start_new_session()` skips creating a session and prints a warning with `printf`, which isn't connected to anything, so nobody sees it. Every sensor then skips logging (`log_is_active()` is false), and no fault is raised. The console capture confirms it: no `Flushing full page` messages in 12 s, where logging would produce several per second. **A flight flown today would not be recorded.** The 17 ms loop was measured with no flash writes at all; with logging on, every 2 kB page would add another ~17 ms (at 1 MHz), and every 16th page a block erase for the metadata.

---

## Why regular timing matters

Inertial navigation adds up thousands of small rotation and velocity increments. Four things go wrong when sampling is slow or irregular:

1. **Missing motion.** At 58 Hz with gaps up to 29 ms, short events (motor ignition, staging, separation, ejection) are seen as one or two samples or not at all.
2. **Aliasing.** Motor and airflow vibration (hundreds of Hz to kHz) above half the sample rate folds into the measurement as fake slow motion. The sensor's internal low-pass filter prevents that only if its cutoff is below half the sample rate *and* the samples are evenly spaced [14]. At 58 Hz, anything above 29 Hz aliases: a 200 Hz vibration would appear as a ~26 Hz wobble.
3. **Coning and sculling.** When a rocket rolls and wobbles at the same time, integrating sampled rates naively drifts even if every sample is right. The correction uses sub-samples, so it needs a high rate (navigation plan §3.5).
4. **Timestamp errors become velocity errors.** A sample used with the wrong time interval adds acceleration × time-error of velocity error: 10 g × 1 ms = 0.1 m/s per sample.

A rocket's body motion itself (rotation, pitch-over) is slow, tens of Hz at most. That's why ~1 kHz sampling with a good anti-alias filter is the industry norm for this job, and 8-32 kHz isn't needed (PX4 uses 8 kHz on drones to notch-filter propeller noise for its control loop [1]).

---

## How fast each sensor can go

| Sensor | Bus | Fastest useful rate | FIFO | One read costs | Notes |
|---|---|---|---|---|---|
| **BNO055** (today) | I2C, 400 kHz max | Unclear: accel filter set to 500 Hz and gyro to 230 Hz, but measured register refresh reported at ~100-160 Hz [6] | None usable | ~0.5 ms for an 18-byte burst | Its internal processor sits between the sensors and the bus. Measure its real refresh by counting repeated samples (work list item 2). |
| **MS5611** (today) | SPI | ~95/s at OSR 4096 (9.04 ms each, ~10 cm noise); OSR 256 is 0.6 ms but ~6× noisier | None | Two bus operations per sample | Range 10-1200 mbar: **below 10 mbar (above ~31 km) it's out of its specified range** |
| **SkyTraq S1216F8-BD** (today) | UART | Up to 20 Hz [7] | - | - | At 9600 baud only ~960 bytes/s fit: barely 1-2 Hz of NMEA. Needs 115200 baud and its binary messages [7]. |
| **ICM-42688-P** (candidate) | SPI, 24 MHz | ODR up to 32 kHz [3] | 2 kB (128 samples of 16 bytes) | ~80 µs for 10 samples | Internal anti-alias filter, sample timestamps, **CLKIN** input to run it from the MCU's clock [3] |
| **BMI088** (candidate) | SPI, 10 MHz | Accel 1.6 kHz, gyro 2 kHz [4] | Accel 1 kB; gyro has its own | small | Built for vibration; common in drone autopilots |
| **ADXL375** high-g (candidate) | SPI, 5 MHz | 3.2 kHz [5] | 32 samples (10 ms at 3.2 kHz) [5] | small | ±200 g |
| **u-blox M10** (possible upgrade) | UART/I2C | Up to 25 Hz with few constellations [8] | - | - | UBX `NAV-PVT`: position, velocity and accuracy in one 100-byte message |

**Recommended rates** (next board): gyro + accel **1-2 kHz** into the FIFO, read every **2-5 ms**; high-g accel **1.6-3.2 kHz**; baro **50-100 Hz**; GPS **10 Hz**; magnetometer **50-100 Hz**. On today's board: the BNO055 at the fastest rate where it still gives fresh data (to be measured, probably 100-200 Hz), on a fixed timer.

---

## The FIFO idea

```
 IMU's own clock ─► sample every 0.5 ms (2 kHz) ─► internal anti-alias filter ─► FIFO (2 kB)
                                                                                    │
     watermark interrupt every N samples (e.g. N = 4 → every 2 ms) ─────────────────┘
                                                                                    │
 MCU: note the interrupt time ─► DMA burst read of N samples ─► time of sample i = t_irq − (N−1−i)/ODR
                                                                                    │
     strapdown integration uses every sample (coning/sculling sub-samples) ─► filter at 50-200 Hz
```

Why it's the right design:

- **The sensor keeps the time.** Samples are spaced by the IMU's own oscillator, not by how busy the MCU is. The MCU can be late by milliseconds without losing or bending a single sample.
- **Fewer, bigger reads.** Reading 4-20 samples at once costs about the same as reading one, and DMA does it without the CPU.
- **Nothing is thrown away.** Every sample goes into the integration and the log. The MCU-side rate only sets latency (2-5 ms, fine for navigation and for a future control loop).

Two details make or break it:

1. **The IMU's clock isn't exact.** Its internal oscillator is off by a fraction of a percent to a percent or so. Either measure the true rate continuously against the MCU's crystal (count samples between interrupts over seconds), or feed the IMU the MCU's clock through **CLKIN** (ICM-42688-P [3]) so both share one time base.
2. **Size the FIFO margin.** At 2 kHz the 2 kB FIFO holds 64 ms. Reading every 2-5 ms leaves a 10× margin for a late read. On overflow, count it and resynchronise. Never silently lose time.

---

## How to run the sampling: options

| Option | How | Pros | Cons |
|---|---|---|---|
| A. Superloop polling (today) | Everything in one loop; sensors read when the loop gets to them | Simple | Timing depends on everything else in the loop: 17 ms passes measured |
| B. Superloop + interrupts and DMA | A hardware timer (or the IMU's interrupt) starts a DMA read; the DMA-done interrupt timestamps the data into a ring buffer; the loop does everything else | Samples are regular whatever the loop does. Small change. | The navigation computation still shares one core with radio, logging and USB, so it can be late. Interrupt and loop code share data. |
| **C. Dual-core split** | One core does only sampling, navigation and flight events (interrupt-driven, as in B); the other core does all I/O | **Deterministic:** the I/O core can block on flash, USB or a slow command without affecting navigation. Uses the hardware the RP2040 and RP2350 both have. No new framework. The navigation gets a whole core, which the RP2040 needs (no FPU). | Core 1 runs USB today, so USB moves to core 0's loop. Data between cores goes through lock-free queues. On today's board SPI0 is shared by the radio and baro (below). |
| D. RTOS (FreeRTOS SMP, Zephyr, ChibiOS, NuttX) | Tasks with priorities, pre-emption, queues and timers | Scales to many concurrent jobs; well-known tools (per-task CPU statistics, stack checks); used by PX4 (NuttX) and ArduPilot (ChibiOS). FreeRTOS supports the RP2040's two cores [11]. | Every existing module was written for one thread: all would need review for races. More RAM (a stack per task). Integration care with the Pico SDK and TinyUSB. **It doesn't fix blocking drivers**: a 17 ms flash write still blocks its task. Determinism still comes from design, not from the RTOS. |

**Recommendation: C, using B's mechanisms inside the real-time core, and no RTOS for now.** Drone firmware such as Betaflight runs kHz gyro loops on bare metal with exactly these tools (timers, DMA, interrupts and a simple scheduler). If the I/O side grows complex, FreeRTOS can be introduced on that core alone later.

### The two cores

```
 Core 1: real-time (nothing else runs here)              Core 0: I/O (today's main loop, minus sensors)
 ┌──────────────────────────────────────────┐            ┌─────────────────────────────────────────────┐
 │ hardware timer / IMU FIFO interrupt      │            │ USB (moved from core 1), console commands   │
 │   → IMU (+ high-g accel) burst read, DMA │  samples   │ radio, telemetry, uplink                    │
 │   → timestamp, checks, sequence number   │ ─────────► │ logger: binary records → NAND (DMA)         │
 │ strapdown integration (every sample)     │  nav state │ GPS: UART → parse → fix + timestamp ──┐     │
 │ filter A (vertical), later filter B      │ ─────────► │ baro (shares SPI0 with the radio) ────┤     │
 │ flight events (later; pyro lives here)   │ ◄───────── │ battery, LED, buzzer                  │     │
 │ publishes nav state                      │ GPS, baro, │                                       │     │
 └──────────────────────────────────────────┘ commands   └───────────────────────────────────────┴─────┘
```

- **Real-time core rules.** Its code and data run from RAM (`__not_in_flash_func`), so flash cache misses can't stall it. Only its own interrupts are enabled on it: the timer alarm, sensor interrupt pins, its DMA. It never waits for the other core: it pushes into queues and, if a queue is full, drops and counts. It measures its own time per tick, its worst case, and every overrun.
- **Between cores:** single-producer / single-consumer ring buffers in RAM (raw samples → logger, GPS fixes and baro samples → navigation, commands → flight logic), and a "latest value" buffer for the nav state (telemetry reads the newest copy).
- **Buses on today's board.** I2C0 (BNO055) belongs to the real-time core. SPI1 (NAND) belongs to the I/O core. SPI0 is shared by the radio and the baro, so the **baro stays on the I/O core** with the radio. Its samples are timestamped and passed over; the filters handle measurements that arrive a few ms late. The next board should give the sensors their own bus.
- **Who owns the flight state:** the real-time core, because events must be deterministic. The I/O core passes commands (arm, disarm, mode) to it through a queue.
- **Saving the config** (`CONFIG SAVE`, which writes the RP2040's own flash) pauses the other core for tens of ms. That's acceptable only because it's limited to CONFIG and STANDBY. Keep it that way.

On the RP2350 the same split carries over: same SDK, two cores, plus a floating-point unit, so filter B can run at full rate.

---

## Timestamps

One clock for everything: `time_us_64()` (1 µs, from the board's crystal). The rule is **the time the data describes, not the time it was read**:

| Sensor | Timestamp |
|---|---|
| FIFO IMU | Watermark interrupt time, minus (N−1−i) sample periods for older samples; the period measured or locked with CLKIN |
| BNO055 (today) | Start of the burst read. The data is up to one internal refresh old; that's a limit of this chip. |
| Barometer | Middle of the pressure conversion (start + 4.5 ms at OSR 4096): the reading averages over the conversion |
| GPS | The epoch the fix refers to, not when its message arrives. At 9600 baud, a 150-byte burst takes 156 ms to arrive. Best: the **PPS** pulse on a GPIO interrupt (the next board should route it). Without PPS: timestamp the first byte of each burst in the UART interrupt and subtract a measured latency. |

Every sample also gets a **sequence number** so gaps and duplicates are visible in the log.

---

## Logging and the radio

### How fast the flash can go

The flash is a Winbond W25N04KV (512 MB SPI NAND, 2 kB pages, 128 kB erase blocks), rated for 104 MHz [10]. The RP2040's SPI can run at 31.25 or 62.5 MHz (system clock ÷ 4 or ÷ 2).

| SPI clock | One 2 kB page transfer | + program (~0.25 ms [10]) | Ceiling |
|---|---|---|---|
| **1 MHz (today)** | 16.4 ms, CPU blocked | ~16.7 ms | ~120 kB/s, with the CPU doing nothing else |
| 31.25 MHz | 0.52 ms (DMA: CPU free) | ~0.8 ms | ~2.5 MB/s |

Block erases take milliseconds and are the slowest operation. Erase ahead of the write pointer while idle, so none happens on the write path in flight. Confirm the exact program and erase times in the W25N04KV datasheet before sizing buffers. The distributor figure of 250 µs [10] isn't the datasheet table.

### How much data there is

| Stream | Rate | Binary bytes per sample (with a 6-byte record header) | kB/s |
|---|---|---|---|
| IMU accel + gyro | 1000 Hz | 18 | 18 |
| High-g accel | 1000 Hz | 12 | 12 |
| Magnetometer | 100 Hz | 12 | 1.2 |
| Baro | 50 Hz | 12 | 0.6 |
| GPS (binary nav message) | 10 Hz | ~66 | 0.7 |
| Navigation solution + health | 100 Hz | ~46 | 4.6 |
| **Total** | | | **~37 kB/s** |

That's ~18 pages a second. At 31 MHz the flash bus is busy ~1.5% of the time, and with DMA the CPU hardly at all. 512 MB holds ~3.9 hours of it. **Space isn't the problem; how the writes are done is.** Today's IMU text line alone is ~110 bytes (binary: ~24), and formatting it costs CPU time.

### What to log, and when

- **From ARMED until 30 s after landing: everything raw** at its native rate, plus the nav solution and filter health (innovations, rejected updates, phase changes).
- **CONFIG and STANDBY:** a reduced rate (e.g. 50 Hz) is enough for bench work, or full rate if space allows.
- **At every session start:** firmware version, configuration, calibration constants, mounting. A flight can then always be reprocessed.
- **Format:** fixed binary records (type, length, timestamp, payload), described in a schema TOML like the radio protocol, so `protogen` can generate the C encoder and the Python decoder. The log tools convert to CSV.

### The radio

LoRa at SF9 / 250 kHz carries ~3.5 kbit/s raw. A 64-byte frame takes 195 ms on air (measured), and the rocket also has to listen for commands. In practice that's a few hundred bytes per second, about **1% of what's logged**. The radio gets what the [navigation plan §10](navigation-plan.md#10-what-to-send-over-the-radio) proposes: the fused state, independent raw values (GPS always), health flags.

---

## GPS: today's module and the spaceshot problem

**Today: SkyTraq S1216F8-BD** (GPS + BeiDou). It's capable of more than it's asked for:

- Up to **20 Hz** updates [7]. Today it sends NMEA at 1 Hz on 9600 baud.
- SkyTraq's **binary protocol** has commands to set the baud rate, update rate and output messages, and a navigation message with position and velocity [7]. Check the S1216's own message manual for the exact layout and whether it carries accuracy estimates.
- **Limits:** its sister modules' datasheets list 4 g dynamics and the CoCom limit of 18 km / 515 m/s [7]. The S1216F8-BD's own datasheet should confirm which applies, and whether it's "and" or "or".

**Proposed for today's board:** 115200 baud, binary navigation message, 5-10 Hz, the first byte of each burst timestamped in the UART interrupt. Check whether the module's PPS pin is routed to the RP2040.

**u-blox M9/M10 later:** M10 in its "airborne <4 g" model is rated to 4 g, 80 km and 500 m/s [8]. Forum reports say crossing a limit blanks the output until back inside [9]. `NAV-PVT` gives position, velocity and accuracy estimates in one message, at up to 25 Hz [8].

**For a 2-stage spaceshot, plan on no GPS for most of the flight.** Burnout for ~100 km needs well over 1 km/s, past 500 m/s early in the boost, and the boost exceeds 4 g. So GPS is available on the pad, maybe early in the boost, and again in the descent once below the limits. Receivers that work beyond these limits are export-controlled [9] (navigation plan §17). The barometer adds a second gap: below 10 mbar (~31 km) it's out of its specified range. Above ~30 km the navigation is **pure inertial**, from the pad alignment through apogee and most of the descent. Three consequences:

1. **IMU quality and calibration decide everything** at that altitude: bias stability, scale factor, axis alignment, and high-g range through staging shocks.
2. **Pad alignment is the most valuable minute of the flight:** gyro bias, tilt and heading measured while still, right until liftoff.
3. **Timing is non-negotiable:** a pure inertial solution has no way to recover from a dropped or mistimed sample.

---

## Mounting: set by the user or detected

Keep three sets of axes apart:

1. **Sensor axes:** each chip's own x/y/z.
2. **Board axes:** printed on the PCB. Sensor → board is fixed per PCB revision and lives in the firmware, per chip.
3. **Rocket (body) axes:** x out of the nose. Board → body is the **mounting**, stored in the config.

- **Set by the user:** a console/radio command (e.g. `CONFIG MOUNT +Y` = "board +Y points to the nose", plus an optional roll offset), for the 24 axis-aligned mountings. A full rotation can be given for unusual angles.
- **Detected automatically:** on the pad the rocket stands roughly vertical, and the accelerometer reads +1 g along the nose direction (the pad pushes up). That identifies the nose axis and its sign. Snap to the nearest board axis if within ~15° (rails are tilted a few degrees); otherwise use the measured direction and warn. Gravity can't tell the roll angle around the nose axis, and navigation doesn't need it: the filter takes the board's other axes as they are, and heading comes from the magnetometer or a typed-in rail azimuth.
- **Safety:** show the detected nose axis in STATUS and refuse to arm if it disagrees with the configured mounting.
- **Log raw sensor axes always,** and apply the mounting in the navigation, so a wrong mounting can be fixed afterwards in replay.

---

## The step 0 work list

In order. Each item is useful on its own and has a test that says it's done.

| # | Change | Done when |
|---|---|---|
| **0.1** | **Measure first.** A timing probe: min/mean/max time of every main-loop task, loop-period and IMU-interval histograms, a `TIMING` console command (and reset), and a spare GPIO toggled per sample for a logic analyser. | The ~17 ms per pass is broken down by task; a baseline is saved in the docs. |
| **0.2** | **Quick fixes in today's loop.** Drop the per-sample console print. BNO055: one 18-byte burst read (accel + mag + gyro); temperature and calibration status once a second; units set once at start-up, not re-read per sample; keep raw integers (scale later). Count repeated samples to find the BNO055's real refresh rate. | IMU read < 0.7 ms; the loop reaches the commanded IMU rate; the BNO055's true refresh rate is known and written down. |
| **0.3** ✅ built 2026-11-12 | **Make logging work.** Fix the 63-session dead end: recycle the oldest session (or refuse to arm with a fault and a visible console message). Route the warning to the console. Raise the NAND SPI clock from 1 MHz to 31.25 MHz, verified with a full-page write/read-back test (fall back to 20.8 or 15.6 MHz if errors appear). DMA transfers; non-blocking program (start it, poll later); pre-erased blocks; metadata updates out of the write path in flight; a RAM ring buffer sized for the worst erase stall; check bad-block handling. | Logging 60 kB/s for an hour adds < 0.5 ms to any loop pass, with no data lost; a full session table no longer silently stops logging. |
| **0.4** ✅ built 2026-11-12 | **Binary log records** from a schema (generated C and Python, like the radio protocol); log tools decode them to today's CSV columns. | A bench session decodes to CSV identical in content to today's text log. |
| **0.5** | **GPS:** 115200 baud, SkyTraq binary navigation message, 5-10 Hz, first-byte timestamps (PPS if routed). | 10 Hz fixes with velocity reach the navigation with a known latency. |
| **0.6** | **Split the cores.** Core 1 real-time: timer-driven IMU sampling at a fixed rate, checks, sequence numbers, (later) filters and flight logic, code in RAM. Core 0 I/O: USB moved here, radio, telemetry, console, logger, GPS, baro, battery, LED and buzzer. Lock-free queues between them; overrun and drop counters in `TIMING`. | IMU interval jitter < 20 µs and no missed sample over an hour, with radio, logging, USB console traffic and GPS all running. |
| **0.7** | **Data model:** sample structs (raw values, timestamp, sequence, flags) per sensor; the timestamp rules above; sensor→board→body axes with the mounting config and pad auto-detection. | Logged samples carry everything needed to replay them; the mounting is shown in STATUS. |
| **0.8** | **CPU benchmark:** time a quaternion update, a 16-state covariance prediction (dense and sparse) and a scalar update on the RP2040. | The filter rates for steps 1-3 are chosen from measurements. |
| **0.9** | **Host replay harness:** the real-time core's processing code also builds on the computer (like `tests/host`) and runs on decoded logs, giving the same output as on the board. | A recorded bench session replays on the host and matches the board's own output. |

**Status of 0.3 and 0.4 (2026-11-12).** Built: circular log with recycling of bench sessions and kept flights, `FAULT_LOG_NOT_RECORDING` (blocks arming), LOG console commands including delete and format, flash bus at 31.25 MHz (bus test on the board: 0 errors, 2.1 MB/s write, 2.2 MB/s read, up from a ~120 kB/s ceiling), DMA page transfers, programs and erases that never block, erasing ahead, a metadata journal written only on the ground, a 32 kB RAM buffer, bad-block handling, binary records from `schema/log.toml`, and `spacenav log` to read them. Tested on the host against a simulated chip with power cuts and failures. Still to measure on the board: the loop-time cost at full logging rate (needs item 0.1's timing probe).

After 0.6 the radio's longest service gap should drop from 30.7 ms to a few ms, so the modem's 30 ms talk-window guard (`LINK GUARD`) could shrink. Measure it again then.

**Not in step 0:** the filters themselves (steps 1-3) and flight events. You haven't decided the event logic yet, and step 0 doesn't depend on it. It only reserves the place for it: event logic runs on the real-time core, and filter A feeds it first.

---

## What the next PCB needs for this

From the timing side (the [navigation plan §13](navigation-plan.md#13-hardware-recommendations) covers the sensor choices):

- **Separate buses:** a sensor SPI (IMU, high-g, baro, magnetometer) owned by the real-time core; the radio on its own SPI; the NAND on its own SPI, or quad-SPI through PIO for more speed.
- **Interrupt lines to GPIOs:** IMU FIFO watermark (INT1), high-g accelerometer interrupt, magnetometer data-ready, **GPS PPS**.
- **IMU CLKIN** from a pin that can output a clock (the RP2040's GPOUT pins are GPIO 21, 23, 24 and 25; check the RP2350's function table [13]).
- **GPS UART** at 115200 baud or more, with the module's reset line.
- **A test point** on a spare GPIO for a logic analyser.
- **Axis markings** for every sensor on the silkscreen.

---

## References

1. PX4 forum, *What is IMU sampling frequency / time in Pixhawk 4?*, quoting the `IMU_GYRO_RATEMAX` parameter docs: sensor data is read and filtered at the full raw rate (e.g. 8 kHz) regardless of the publication rate. https://discuss.px4.io/t/what-is-imu-sampling-frequency-time-in-pixhawk-4/37362
2. PX4 forum, *V1.16 SensorCombined uORB message rate limited to 200Hz* (`IMU_INTEG_RATE`: integrated IMU data for the estimator at 200 Hz). https://discuss.px4.io/t/v1-16-sensorcombined-uorb-message-rate-limited-to-200hz/47592
3. TDK InvenSense ICM-42688-P: datasheet DS-000347 (ODR up to 32 kHz, 2 kB FIFO, SPI 24 MHz, CLKIN) https://www.farnell.com/datasheets/3045877.pdf ; product page https://invensense.tdk.com/products/icm-42688-p/
4. Bosch BMI088: datasheet https://cdn.sparkfun.com/assets/c/c/e/4/7/BMI088_Datasheet.pdf ; FIFO application note (1024-byte accelerometer FIFO) https://www.bosch-sensortec.com/media/boschsensortec/downloads/application_notes_1/bst-mis-an005.pdf
5. Analog Devices ADXL375 datasheet (±200 g, ODR up to 3200 Hz, 32-level FIFO) https://www.analog.com/media/en/technical-documentation/data-sheets/ADXL375.PDF ; AN-1025, using the FIFO https://www.analog.com/en/resources/app-notes/an-1025.html
6. BNO055 data rate in practice: Bosch community thread (≈160 Hz measured in accelerometer-only mode with the 1000 Hz filter; clock stretching) https://community.bosch-sensortec.com/t5/MEMS-sensors-forum/BNO055-ODR-2/m-p/8139 ; Wolles Elektronikkiste, BNO055 guide (100 Hz accel/gyro, 400 kHz I2C) https://wolles-elektronikkiste.de/en/bno055-9-dof-sensor ; Bosch datasheet (copy) https://git.wmi.amu.edu.pl/s442333/EmpatycznyRobot_v2/raw/branch/master/datasheets/BNO055.pdf
7. SkyTraq: GPS World, *SkyTraq introduces consumer GPS/GNSS receiver* (S1216F8-BD: 20 Hz) https://www.gpsworld.com/skytraq-introduces-consumer-gpsgnss-receiver/ ; S1722F8 datasheet (sister module: 4 g, 20 Hz) https://download.kamami.pl/p211157-s1722v8_v0.8.pdf ; SkyTraq binary message manual AN0037 https://www.skytraq.com.tw/homesite/AN0037.pdf ; Venus6 binary messages AN0003 https://www.mikrocontroller.net/attachment/85417/AN0003_Binary_Messages_SkyTraq_Venus6.pdf
8. u-blox MAX-M10S datasheet (airborne <4 g: 4 g, 80,000 m, 500 m/s) https://content.u-blox.com/sites/default/files/MAX-M10S_DataSheet_UBX-20035208.pdf ; MAX-M10 product summary (up to 25 Hz) https://content.u-blox.com/sites/default/files/MAX-M10_ProductSummary_UBX-20017987.pdf
9. CoCom limits in amateur rocketry: Rocketry Forum, *Highest Altitude GPS?* https://www.rocketryforum.com/threads/highest-altitude-gps.162767/ ; Raspberry Pi Forums, *GPS module for high-altitude, high speed?* https://forums.raspberrypi.com/viewtopic.php?t=67006 ; CoCom overview https://en.wikipedia.org/wiki/CoCom
10. Winbond W25N04KV: DigiKey listing (104 MHz, 250 µs page write) https://www.digikey.com/en/products/detail/winbond-electronics/W25N04KVZEIR/15182086 ; Winbond QspiNAND product brief https://www.winbond.com/productResource-files/Winbond%20QspiNAND%20Flash%20Product%20Brief_EN_20250203.pdf
11. FreeRTOS SMP on the RP2040: Hackster, *Symmetric Multiprocessing Branch of FreeRTOS Gets Ported to the Raspberry Pi Pico* https://www.hackster.io/news/symmetric-multiprocessing-branch-of-freertos-gets-ported-to-the-raspberry-pi-pico-rp2040-7709ab0333d2 ; MCU on Eclipse, *Multi-Core Symmetric Multi-Processing (SMP) with FreeRTOS* https://mcuoneclipse.com/2023/12/29/multi-core-symmetric-multi-processing-smp-with-freertos/
12. TE Connectivity MS5611-01BA03 datasheet (10-1200 mbar, OSR conversion times), as used by `boards/spacenav/ms5611.c`.
13. Raspberry Pi RP2040 datasheet (SPI, DMA, timers, GPOUT, multicore) https://datasheets.raspberrypi.com/rp2040/rp2040-datasheet.pdf ; RP2350 datasheet https://datasheets.raspberrypi.com/rp2350/rp2350-datasheet.pdf
14. Aliasing in MEMS sensors: DigiKey, *How to prevent aliasing in digital MEMS sensors* https://www.digikey.com/en/articles/how-to-prevent-aliasing-in-digital-mems-sensors

A note on sources: the forum threads are field experience, not tests. The datasheets are the authority, and a few figures here (the W25N04KV program time, the S1216F8-BD's own limits, the BNO055's real refresh rate) still need checking against the exact part's datasheet or a measurement on the board.
