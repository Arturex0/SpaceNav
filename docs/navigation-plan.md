# Navigation - design proposal

Status: **proposal, nothing built yet** (2026-11-12, updated the same day with your answers in [§18](#18-your-answers-and-what-is-still-open)). This is the plan for the flight computer's navigation: working out where the rocket is, how fast it's going and which way it points, from its sensors, in real time. It covers the options, the reasoning, and a recommendation for each decision. Numbers in square brackets like [3] point to the [references](#references) at the end.

If you only read one section, read [the short answers](#the-short-answers) and [the recommended design](#6-the-recommended-design). Step 0, fixing the sampling and timing so that any of this can work, has its own proposal: [sampling-plan.md](sampling-plan.md). An illustrated version of both documents, with charts and calculators, is [navigation-plan.html](navigation-plan.html) (open it in a browser).

---

## The short answers

| Question | Short answer |
|---|---|
| **Send raw IMU data over the radio?** | **No stream of it.** The radio can carry a few dozen bytes a few times a second; one second of raw IMU data at 500 Hz is ~9 kB. Send the **fused result** (position, velocity, attitude, plus how sure the filter is), a few **independent raw values** that don't depend on the filter (GPS position for recovery, baro altitude, axial acceleration), and **health flags**. Log every raw sample at full rate on board, so the whole flight can be recomputed afterwards. See [section 10](#10-what-to-send-over-the-radio). |
| **Which fusion algorithms?** | Two running side by side: **(1)** a small, robust **vertical Kalman filter** (barometer + axial accelerometer: altitude, vertical speed) of the kind proven in hobby altimeters [10], used for flight events such as apogee, and **(2)** a full **error-state Kalman filter** for 3D position, velocity and attitude: inertial navigation corrected by GPS, barometer and (on the pad) magnetometer. It is the standard design in drones, aircraft and sounding rockets [1][2][3][7]. Each checks the other. See [section 5](#5-algorithm-options) and [6](#6-the-recommended-design). |
| **Position, speed, orientation?** | **Position:** GPS + inertial + baro, in a local frame centred on the pad (north/east/down), converted to lat/lon for display. **Velocity:** from the same filter; GPS Doppler velocity is the best correction. **Orientation:** gyro integration, initialised on the pad from gravity (tilt) and the magnetometer or a known rail direction (heading), then corrected in flight only indirectly through GPS velocity. |
| **Quaternions?** | **Yes, inside the filter and on the radio.** Euler angles (yaw/pitch/roll) break down exactly when the rocket points straight up ("gimbal lock" at 90° pitch), which is the launch attitude. The filter keeps a quaternion and estimates small 3-number corrections to it (the "multiplicative" form [3]). The radio already has four 16-bit quaternion fields. The ground converts them to something human, such as tilt from vertical and roll. |
| **Bad sensor data?** | Every measurement is checked against what the filter expects (an "innovation test" [22]) before it's used, plus per-sensor checks: range, stuck values, saturation, the GPS receiver's own accuracy estimates. A sensor is trusted by **flight phase**: the baro is ignored near Mach 1 and right after ejection charges, GPS during boost if it loses lock, the accelerometer while it's saturated. See [section 7](#7-detecting-bad-sensor-data). |
| **Baro when transonic?** | **Gate it out** when the estimated speed is above about Mach 0.6-0.7, using the inertial velocity, and never allow a baro-only apogee then. Shock waves crossing the static port give false readings that have fired real altimeters early [11][12]. |
| **GPS drops out?** | Expected during boost (receiver dynamics limits, typically 4 g [13]) and, for very fast or high flights, the GPS export limits [14]. The inertial solution coasts on its own ("dead reckoning"), the barometer keeps altitude honest, and the filter's uncertainty grows. When GPS comes back, its first fixes are checked hard before they're trusted. |
| **Drift?** | Sensor biases are filter states. They are measured on the pad while the rocket is still (gyro bias exactly, accelerometer bias partly), and kept updated in flight by GPS and baro. Re-align continuously until liftoff, not just at arming. |
| **Magnetometer?** | **On the pad only**, for the initial heading, after a calibration done with the board installed in the rocket. Not during flight: it's slow, easily disturbed (steel, currents, motor), and in flight GPS velocity gives heading better. A known rail azimuth typed in is a good alternative. See [section 8](#8-the-magnetometer). |
| **Calibration?** | Once per board: accelerometer 6-position, gyro scale/axis alignment (needs a spin test), temperature behaviour. Once per installation: magnetometer ellipsoid fit, board-to-rocket alignment. Every flight, automatically on the pad: gyro bias, tilt, baro and GPS pad reference. Filter tuning comes from measured sensor noise (Allan variance [20]), simulation and real flight logs. See [section 9](#9-calibration). |
| **How fast must each sensor be?** | IMU **500-1000 Hz** with regular timing (rockets spin and vibrate); measured today: **58 Hz**, irregular ([sampling-plan.md](sampling-plan.md)). Baro **50-100 Hz** (ours does ~52). GPS **5-25 Hz** with velocity (ours: 1 Hz NMEA today, too slow; the module can do 20 Hz). Magnetometer 20-100 Hz. Filter corrections at 50-200 Hz. See [section 4](#4-the-sensors). |
| **Guided-rocket quality?** | Achievable for **navigation** (the estimate) only with **better hardware**: the BNO055's accelerometer stops at ±16 g, it's on a slow bus, and the RP2040 has no floating-point unit. The plan works on today's board and is designed so better sensors drop in. See [section 13](#13-hardware-recommendations) and [section 17](#17-safety-rules-and-legal-notes) for the rules about guided rockets. |

---

## 1. Where we start from

What the flight computer has today (from the code):

| Part | Today | Navigation-relevant limits |
|---|---|---|
| MCU | RP2040: two Cortex-M0+ cores at 125 MHz. Core 1 runs USB. | **No floating-point unit.** Float maths runs in software (fast ROM routines [19], but tens of cycles per operation). |
| IMU | BNO055 on I2C (400 kHz), raw AMG mode (fusion off, on purpose): accel ±16 g / 500 Hz bandwidth, gyro ±2000 °/s / 230 Hz bandwidth, mag 30 Hz | **Accelerometer saturates at 16 g** (many motors exceed this in boost). Gyro saturates at 2000 °/s (5.6 rev/s). No data-ready interrupt or FIFO, so samples must be polled. Consumer-grade bias and noise [15]. |
| Barometer | MS5611 on SPI, ~50 samples/s, ~15 cm noise | Excellent at low speed. Wrong near Mach 1. Slightly temperature-scale dependent (see console.md). |
| GPS | SkyTraq S1216F8-BD (GPS + BeiDou), NMEA (GGA + RMC) at 9600 baud, about 1 Hz | 1 Hz is too slow, but the module can do up to 20 Hz and has a binary protocol [35]. NMEA gives no vertical velocity and no accuracy figures. 4 g and CoCom limits (§3.7). |
| Radio | LoRa, FLIGHT frames at 1-6 Hz (default 4), about 50 bytes on air each | Tens of bytes per frame; airtime is already a large share at 4 Hz. |
| Main loop | IMU polled "every 2 ms" in the main loop, with a console print per sample | **Measured 2026-11-12: the IMU is actually read at 58 Hz** (one read per ~17 ms loop pass, spikes to 29 ms), and **the flight log isn't recording** (its 63-session table is full). Inertial navigation integrates samples over time, so this is the first thing to fix: [sampling-plan.md](sampling-plan.md). |
| Flight logic | `update_flight_mode()` is empty: no automatic launch / apogee / landing detection yet | Navigation feeds these. |

The radio protocol already has room for what navigation produces: FLIGHT has `vel_z` and a quaternion (`quat_w/x/y/z`, sent as "unknown" today), SUMMARY has apogee.

---

## 2. What navigation has to deliver

**Outputs:**

1. **Altitude above the pad and vertical speed**: for apogee detection, deployment altitudes, telemetry, apogee prediction (for example for air brakes).
2. **3D position** (north, east, up from the pad; and lat/lon): for tracking, recovery, the antenna tracker, and later guidance.
3. **3D velocity**: speed (Mach estimate for baro gating), flight path angle, landing detection.
4. **Attitude** (which way the rocket points): tilt from vertical (safety: abort or skip a stage if it's too tilted), roll, and for later guidance or control.
5. **Uncertainty and health**: how sure the filter is about each of the above, and which sensors it's currently using. Without this the rest can't be trusted.

**Consumers:** flight events (launch, burnout, apogee, deployment, landing), telemetry, the flight log, arming checks ("navigation ready"), and in the future active control.

**One hard rule from industry practice:** the code that fires pyro charges must not depend on a single complex algorithm. Commercial altimeters vote across independent sensors and keep timers as backups [11]. Hence the two-filter design below.

---

## 3. Physics that shapes the design

Facts that decide most of the choices. Each is easy to get wrong.

1. **An accelerometer can't see gravity in flight.** It measures "specific force": everything except gravity. Sitting on the pad it reads +1 g up (the pad pushing). In free fall or coasting it reads only drag, close to zero, whatever the attitude. So the usual drone trick of correcting tilt with "the accelerometer points down" (complementary filters such as Mahony [8] and Madgwick [8]) **works on the pad and fails in flight** [9]. In flight, attitude comes from integrating the gyros, corrected only indirectly by GPS.

2. **Euler angles break at vertical.** Yaw-pitch-roll angles have a singularity at ±90° pitch, and a rocket on the rail sits right there. Quaternions have no singularity [3].

3. **Errors grow in a known way.** A gyro bias of b °/s becomes a tilt error growing by b degrees every second. A tilt error θ during boost at acceleration A puts a sideways velocity error of A·sin θ per second into the solution: at 10 g and 2°, that's ~3.4 m/s every second. A 50 mg accelerometer bias becomes ~15 m/s of velocity error after 30 s. This is why aiding (GPS, baro) and on-pad calibration matter, and why small numbers matter.

4. **Rockets roll, and roll exposes gyro imperfections.** Three separate effects (an earlier version of this plan merged the first two and overstated the misalignment one):
   - **Roll-gyro scale factor:** a 1% error at 2 rev/s (720 °/s) makes the roll angle wrong by 7 °/s, 70° after 10 s. Roll error alone doesn't tilt the solution. But once the rocket also pitches (gravity turn, weathercocking), the pitch motion is put in the wrong direction, so the tilt goes wrong. Scale-factor error at high roll rates is a known dominant error for spinning vehicles [27].
   - **Axis misalignment:** a gyro axis tilted 0.6° (1%) sees 1% of the roll rate as fake pitch or yaw rate, 7 °/s at 2 rev/s. Because the fake rate turns around with the roll, it mostly cancels: pure roll gives a wobble of about twice the misalignment (~1°), not a growing error. Combined with real pitch and yaw motion, and with coning, it does accumulate.
   - **Sample rate:** the coning correction needs many samples per revolution. At 2 rev/s, a 1 kHz IMU gives 500 per turn; today's 58 Hz gives 29.

   Roll rate also saturates a 2000 °/s gyro at 5.6 rev/s. Calibrate the gyros' scale and axis alignment, and detect saturation.

5. **Coning and sculling.** When a body vibrates or wobbles on more than one axis at once, naively integrating sampled rates gives a slow drift even though every sample is right. Strapdown algorithms correct this using high-rate sub-samples [5].

6. **The barometer lies near Mach 1.** Shock waves sweep along the body and across the static port, making pressure jump. Altimeters have fired at the wrong time because of it; the industry fix is a "Mach lockout" [11][12]. Ejection charges and badly sized vent holes cause spikes and resonance too [12][23].

7. **GPS receivers have dynamics and legal limits.** A u-blox receiver in its "airborne <4 g" model is rated for 4 g, 80 km and 500 m/s [13]; SkyTraq's sister modules of today's S1216F8-BD list 4 g and 18 km / 515 m/s [35]. Above that a receiver may lose lock or report rubbish until the acceleration drops. Export rules ("CoCom") make receivers stop reporting above about 515 m/s (1000 knots) and/or 18 km altitude; some do it when either is exceeded, some only when both are [14]. GPS output also arrives tens of milliseconds late. **For a 2-stage spaceshot this means no GPS from early in the boost until well into the descent** (§3.9).

8. **Vibration aliases.** Motor and airflow vibration above half the sample rate folds into the measurement band as fake low-frequency motion. Only filtering before sampling prevents it [28]. Vibration can also shift MEMS accelerometer bias ("vibration rectification") [28].

9. **A 2-stage spaceshot is mostly pure inertial navigation.** Reaching ~100 km needs well over 1 km/s at burnout. That's past every consumer GPS limit early in the boost, and the boost is above 4 g. The MS5611 barometer is specified down to 10 mbar, which is reached at about 31 km. So above ~30 km neither aid works, and the IMU alone carries the solution from the pad alignment through apogee and most of the descent. Errors then grow without correction (the drift calculator in [navigation-plan.html](navigation-plan.html) shows how fast). For these flights the ranking of what matters becomes: **IMU quality and calibration, pad alignment right until liftoff, perfect sample timing**, and a high-g accelerometer through staging. Expect speeds of Mach 4-5, where the "Mach lockout" lasts most of the flight, and possibly spin stabilisation (check the gyro range).

---

## 4. The sensors

### What each one is good for, and when

| Sensor | Measures | Good for | Weak at | Rate it needs |
|---|---|---|---|---|
| Gyroscope | Rotation rate | Attitude: the only source of attitude in flight | Bias drift, scale and alignment errors, saturation at 2000 °/s | **500-1000 Hz**, regular, low latency |
| Accelerometer (low-g) | Specific force | Velocity and position over short times; tilt on the pad; launch detection | Saturates in boost (16 g here); bias; vibration | **500-1000 Hz** (same samples as the gyro) |
| High-g accelerometer (not fitted) | Specific force up to 100-400 g | Boost phase, where the low-g one saturates | Coarse resolution | 500-1000 Hz |
| Barometer | Pressure → altitude | Altitude above the pad to ±0.2 m, vertical speed (with the accelerometer) | Transonic, ejection spikes, vent lag, temperature scale | **50-100 Hz** |
| GPS | Position, velocity (Doppler) | Absolute position; velocity correction (best attitude aid in flight); recovery | Rate, latency, loss in boost, export limits, vertical accuracy (~2× worse than horizontal) | **5-25 Hz**, with velocity and accuracy values |
| Magnetometer | Magnetic field vector | Heading on the pad | Disturbances (steel, currents), calibration, slow | 20-100 Hz |

### What "reliable data" means per sensor

A sensor is usable when it's **sampled at a known time, often enough for the motion it sees, inside its range, and agreeing with the other sensors within its expected noise**. Concretely:

- **IMU:** the timestamp of every sample is known to within ~0.1 ms (inertial integration multiplies timing errors by the rates). Samples are evenly spaced, with no gaps or duplicates. Bandwidth is set so vibration doesn't alias.
- **Baro:** below ~Mach 0.6, more than ~1 s after any ejection charge, and with properly sized vents [23].
- **GPS:** a 3D fix with enough satellites, and its own accuracy estimates (u-blox `hAcc`, `vAcc`, `sAcc`) below thresholds. The filter uses these as the measurement noise directly. NMEA's GGA doesn't carry most of them, which is why UBX `NAV-PVT` is recommended [13].

**Measure before trusting.** The BNO055 sample rate in AMG mode is configurable, but how often its output registers really refresh isn't clear from the documentation [15]; reports range from ~100 to ~160 Hz [36]. Step 0 of the roadmap logs the raw stream and counts duplicate samples. The first measurement (2026-11-12) found a different problem first: the main loop only reads the IMU 58 times a second ([sampling-plan.md](sampling-plan.md#what-the-board-does-today-measured)).

---

## 5. Algorithm options

Three separate problems with different answers: the vertical channel, attitude, and full 3D navigation.

### 5.1 Vertical channel (altitude and vertical speed)

| Option | How | Pros | Cons |
|---|---|---|---|
| A. Baro only, smoothed | Low-pass the baro altitude, differentiate for speed | Trivial | Speed lags and is noisy. Useless near Mach 1. Apogee late. |
| B. **Baro + axial accel, linear Kalman filter** (state: altitude, speed, acceleration) | Accelerometer drives the prediction; baro corrects | Proven in hobby altimeters (AltOS switched to this and got apogee "within a fraction of a second" [10]). Cheap. Can run with fixed precomputed gains. | Assumes the rocket flies vertical: axial acceleration ≠ vertical acceleration when tilted. |
| C. B + accel bias state + tilt correction | Adds a bias state; projects acceleration with the attitude from 5.2 | Handles tilted flights and bias | Depends on attitude being right |

**Recommendation: B now, upgrade to C once attitude exists.** This is the "robust" filter that flight events rely on.

### 5.2 Attitude (orientation)

| Option | How | Pros | Cons |
|---|---|---|---|
| A. Gyro integration after pad alignment | Level from gravity on the pad, then integrate gyros | Simple. Exactly what flight needs, since the accelerometer has no attitude information in flight (§3.1). | Drift grows with gyro bias and scale errors. No correction. |
| B. Complementary filters (Mahony [8], Madgwick [8]) | Gyro integration nudged toward accel/mag directions | Tiny compute. Very good on the pad and for drones. | **Wrong in flight:** pulls attitude toward the "accelerometer = gravity" direction, which is false in boost and coast [9]. Only usable on the pad. |
| C. Attitude MEKF (quaternion + gyro bias) [3] | Kalman filter on attitude errors | Estimates gyro bias properly on the pad; well understood | Still has nothing to correct with in flight |
| D. Attitude inside the full INS filter (5.3) | GPS velocity corrects tilt through the accelerometer whenever the rocket accelerates | **The only option with in-flight correction.** It's what aircraft and sounding rockets use [7]. | More complex |

**Recommendation: D, with A as its fallback.** On the pad, run the filter with "standing still" measurements: this levels the attitude and estimates gyro bias, doing what B and C do, inside the same filter.

### 5.3 Full 3D navigation (position, velocity, attitude)

| Option | Idea | Pros | Cons | Verdict |
|---|---|---|---|---|
| Separate filters (vertical KF + attitude + GPS smoothing) | Independent pieces | Simple, robust | Pieces can't help each other (GPS can't fix attitude) | Fallback only |
| **Error-state / multiplicative EKF, loosely coupled** | Inertial navigation at high rate; a Kalman filter estimates its *errors* from GPS position and velocity, baro and pad constraints, then corrects | Industry standard: PX4 [1], aircraft INS/GNSS [6], DLR's SHEFEX-2 sounding-rocket navigation (400 Hz inertial, slower filter) [7]; NASA used an error-state EKF to analyse a suborbital rocket's navigation [29]. Errors are small, so the linearisation holds; attitude errors are 3 numbers [2][3]. | Needs care deriving the equations (Solà [2] gives them all) | **Recommended** |
| Unscented KF (UKF) | Propagates sample points instead of Jacobians | No derivatives to derive. Handles strong nonlinearity. Used in student rocket work [30]. | ~2-3× the compute (bad for the RP2040). Little accuracy gain when errors are small; an Auburn thesis studies a case where the UKF isn't the right choice [30]. | Not for on-board; fine for analysis |
| Invariant EKF [4] | EKF built on the motion's symmetry (Lie groups) | Provably better behaved with large initial errors such as unknown heading; drop-in structure | Newer, fewer worked examples | Upgrade path once the ESKF works |
| Tightly coupled GNSS | Fuse satellite pseudoranges instead of the receiver's fix | Works with <4 satellites | Needs a raw-measurement receiver and much more compute [6][34] | Not now |
| Particle filter | Many weighted guesses | Any distribution | Far too heavy | No |
| Offline smoother (RTS) | Run the filter forward, then backward over the whole log | Best possible trajectory after the flight; used by DLR [7], ESA [26] and on New Shepard data [26] | Not real-time | **Yes, in the log tools** |

---

## 6. The recommended design

### 6.1 Overview

```
 sensors (timer / interrupt driven, timestamped)
   IMU 500-1000 Hz ─┐
   high-g accel ────┤ preprocessing: calibration, saturation flags,
   baro ~50 Hz ─────┤ low-g/high-g blending, range + stuck checks
   GPS 5-25 Hz ─────┤
   mag 20-100 Hz ───┘
          │
          ├──► [A] Vertical Kalman filter (baro + axial accel)   ──► flight events (with voting + timers)
          │        small, linear, fixed gains, always on
          │
          └──► [B] Strapdown inertial navigation (high rate)
                   quaternion + velocity + position integration, coning/sculling
                          │  ▲ corrections
                          ▼  │
                   Error-state Kalman filter (50-200 Hz)
                   updates: GPS pos+vel (delayed), baro altitude (gated),
                   pad constraints (zero velocity / rate), rail constraint,
                   magnetometer heading (pad only)
                          │
                          ▼
                   nav solution + covariance + health ──► telemetry, log, events (cross-check), later guidance

 cross-check: [A] and [B] must agree within their uncertainties; if not → health flag, fall back to [A] for events
```

### 6.2 Frames and conventions

- **Body frame:** x out of the nose along the airframe, y and z across. A fixed rotation maps the IMU's axes to it (board mounting, measured once; `AXIAL_ACCEL` in the telemetry code is the placeholder for this today).
- **Navigation frame:** local north-east-down (NED) centred on the pad, the point the pad reference already defines. A flat local frame is accurate for flights within a few tens of km of the pad. For anything bigger, switch to Earth-centred coordinates (Groves [6] covers both).
- **Attitude:** a unit quaternion, body → NED, Hamilton convention, written down explicitly because conventions differ between sources [2].
- **Gravity:** a normal-gravity model with latitude and altitude (gravity drops ~0.3% per 10 km), not a constant 9.81.

### 6.3 The error-state filter

**Nominal state** (integrated at IMU rate): position p, velocity v, attitude q, and the bias estimates.

**Error state** (what the Kalman filter estimates), 16 numbers:

| Error state | Size | Why |
|---|---|---|
| δp position | 3 | GPS position / baro altitude correct it |
| δv velocity | 3 | GPS velocity, pad zero-velocity correct it |
| δθ attitude (small rotation) | 3 | Corrected through velocity errors (tilt), magnetometer / rail azimuth (heading) |
| accelerometer bias | 3 | Observable on the pad and with GPS / baro |
| gyro bias | 3 | Observable on the pad (zero rotation) |
| baro bias | 1 | Lets GPS slowly correct baro drift on long flights |

Optional later: gyro scale factors (for spinning rockets), magnetometer bias, GPS antenna offset. They are skipped at first because each state costs compute (§12).

**Two rates**, as DLR [7] and PX4 [1] do:

- **High rate (500-1000 Hz): strapdown integration.** Quaternion update from gyro increments with coning correction, velocity update from accelerometer increments with sculling correction, position update [5].
- **Lower rate (50-200 Hz): covariance prediction**, using accumulated increments, and **measurement updates** whenever a measurement is due.
- **Delayed fusion:** GPS data refers to a moment ~50-150 ms in the past. Keep a short buffer of past states and fuse each measurement at the time it was taken. PX4 does exactly this (its "fusion time horizon" plus "output predictor") [1]. Simpler alternative for a start: a single-lag correction using the GPS timestamp and the buffered inertial increments.

**Measurement updates:**

| Measurement | When used | Notes |
|---|---|---|
| Zero velocity + zero rotation ("ZUPT/ZARU") | On the pad, while still | Levels the attitude, estimates gyro bias and part of the accel bias, holds position. Runs **until liftoff**, not just until arming. |
| Rail constraint | From liftoff until rail exit | Velocity only along the rail; side velocity ≈ 0. Rail exit when distance travelled = rail length. |
| Baro altitude | Always, except when gated (§7) | Scalar update; noise grows with speed |
| GPS position | Valid fix, passes checks | Uses the receiver's own `hAcc`/`vAcc` as noise. Antenna offset from the IMU if it's significant. |
| GPS velocity | Same | The most valuable aid in flight: it corrects tilt whenever the rocket accelerates |
| Magnetometer heading | Pad only (§8) | Or a typed-in rail azimuth |

**Updates one at a time:** fuse each scalar measurement on its own ("sequential updates"). It needs no matrix inversion, is cheap, and each component can be gated individually. This is common practice in autopilot filters.

**Numerical care:** use Joseph-form covariance updates or keep P symmetric explicitly. Float32 throughout, but keep positions relative to the pad (float32 resolves ~1 mm at 10 km). The pad origin itself, which needs lat/lon precision, stays in double and is only touched at low rate.

### 6.4 The vertical filter (robust channel)

States: altitude above pad, vertical speed, vertical acceleration (and accel bias in version C). Inputs: axial acceleration (low-g or high-g, whichever is valid), baro altitude (gated the same way). With fixed sensor noise the Kalman gains settle to constants, so they can be precomputed ("steady-state" gains): a few multiply-adds per step. It runs from boot, needs no attitude, and is what launch / burnout / apogee / landing detection uses first.

### 6.5 What each phase looks like

| Phase | Detected by | IMU | Baro | GPS | Mag | Special |
|---|---|---|---|---|---|---|
| **Pad (STANDBY/ARMED)** | mode | Used: zero-velocity/rate updates | Pad reference (exists) | Pad reference (exists), used | Heading, if calibrated | Continuous alignment, bias estimation. "Nav ready" before arming. |
| **Rail** | Accel > ~3 g for long enough (Raven: 3 g integrating to ~1.3 m/s [11]) | Integrate | Used | Usually still locked | Off | Freeze pad references from just *before* liftoff (keep a short buffer) |
| **Boost** | Thrust present | Integrate; switch to high-g accel if low-g clips | **Gated if > ~Mach 0.6** | Often lost (dynamics) | Off | Watch for accel and gyro saturation |
| **Coast** | Burnout (accel drops below ~0) | Integrate | Re-enabled when the speed falls below the gate | Reacquires; checked first | Off | Apogee: vertical speed crosses 0 (filter A, confirmed by B and baro if subsonic) |
| **Descent** | After apogee | Integrate (noisy under chute) | Used, gated ~1 s after each ejection | Used | Off (optionally gated on) | Main deployment altitude from filter A |
| **Landed** | Speed ≈ 0, baro steady, accel ≈ 1 g | Zero-velocity updates resume | Used | Used | - | Final position for recovery |

---

## 7. Detecting bad sensor data

### 7.1 The general mechanism: innovation checks

For every measurement, the filter predicts what it should read and how uncertain that prediction is. The difference (the "innovation"), normalised by its expected size, should be small. **NIS** (normalised innovation squared) is compared with a chi-square threshold, e.g. 99.9% [22]:

- **Above the threshold → reject** the measurement (count it, log it).
- **Rejected many times in a row →** either the sensor is bad (mark it, fault bit) or the filter is wrong (inflate its uncertainty so it can recover). PX4's EKF2 has configurable innovation gates per sensor for the same purpose [1].
- Monitor NIS statistics over time for tuning. Note that statistics computed only from the accepted measurements look better than they really are [22].

This catches what per-sensor checks miss, such as a GPS jump or a baro spike, without having to know the cause.

### 7.2 Per-sensor checks

| Sensor | Check | Action |
|---|---|---|
| Accelerometer | Any axis within ~2% of full scale (saturated) | Switch that axis to the high-g sensor. With none fitted, inflate process noise and flag "accel saturated". |
| Gyroscope | Near ±2000 °/s | Flag; inflate attitude uncertainty; note that attitude after heavy saturation is suspect |
| IMU | Same value repeated, timestamp gaps or duplicates, I2C errors | Count; on repeated failure fault the IMU (the existing `FAULT_IMU_0`) and fall back to baro-only events |
| Barometer | Range, read errors (exists), **speed gate**, ejection gate, NIS gate | Skip updates; `FAULT_BARO_0` already covers a dead chip |
| GPS | Fix type, satellites, `hAcc`/`vAcc`/`sAcc`, age, NIS | Skip updates when outside thresholds; after an outage, require a few consistent fixes first |
| Magnetometer | Field strength vs the local Earth field (from a model), NIS | Reject when the magnitude is off by more than ~10-15% |

### 7.3 The barometer near Mach 1

1. Estimate Mach from the filter's speed and the standard-atmosphere speed of sound at the current altitude (~334 m/s at 1500 m on a standard day).
2. Above ~Mach 0.6 (with hysteresis): **no baro updates** in filter B. Filter A switches to accelerometer-only, the way Raven uses a 400 ft/s (~122 m/s) threshold by default [11].
3. Apogee may not be declared from baro alone while the inertial speed estimate is high. Use a timer backup as well: the expected time to apogee ± margin.
4. Size and place the vent holes properly: rules of thumb are one 1/4" hole per 100 in³ of bay volume, or the PerfectFlite formula [23]. Undersized vents make the baro lag; oversized ones can resonate [12][23].

### 7.4 GPS outages

- **In flight it's normal.** Mark GPS "lost", keep integrating; the baro holds altitude and the filter's horizontal uncertainty grows (it's in the covariance, and goes into telemetry as a sigma).
- **After reacquisition** receivers often send a few poor or smoothed fixes. Require the accuracy fields to be good and two to three fixes in a row to pass the innovation test before fusing. If they disagree with a still-good inertial solution, fuse position with inflated noise and let velocity lead.
- **Configure the receiver.** Today's SkyTraq S1216F8-BD: 115200 baud, its binary navigation message, 5-10 Hz (it can do 20) [35]. A u-blox: airborne <4 g dynamic model [13], 10+ Hz, UBX `NAV-PVT`. Above the rated dynamics, expect loss of lock.
- **Export limits** (515 m/s / 18 km [14]): if a flight could exceed them, expect no GPS in that part. That's legal and intended; plan the navigation around it rather than trying to avoid it.

### 7.5 Drift

- **Gyro bias:** estimated on the pad by zero-rotation updates, minutes of data, and continuously until liftoff. The Bosch manual notes the BNO055 gyro only needs to be still for a few seconds to estimate its offset [15]. The remaining drift in flight is the bias change since liftoff, mostly with temperature.
- **Accelerometer bias:** partly observable on the pad (the vertical axis well; horizontal axes mix with tilt), the rest in flight from GPS and baro.
- **Temperature:** log IMU temperature with every sample, and characterise bias versus temperature once per board (warm the board up while it sits still and record it). Apply the fitted curve before the filter sees the data.
- **Don't freeze references too early.** The same lesson as the baro pad reference: keep aligning while ARMED, and freeze at liftoff using values from just before it.

---

## 8. The magnetometer

| Option | Pros | Cons |
|---|---|---|
| Don't use it | Nothing to calibrate or go wrong | Heading unknown until the rocket accelerates with GPS; the downrange direction is unknown at liftoff |
| **Pad only** (initial heading) | Gives heading before launch; on the pad everything is static, so calibration holds | Needs an installed calibration; steel motor cases, the rail, nearby cars disturb it |
| Throughout flight | Continuous heading | Motor current and changing configuration disturb it; slow (30 Hz on the BNO055); calibration can't model dynamic disturbances [21] |
| Typed-in rail azimuth instead | Accurate, no sensor | Someone has to measure and enter it |

**Recommendation: pad only, with a field-strength check, plus the option of a typed-in rail azimuth that wins when given.** In flight, heading becomes observable from GPS velocity once the rocket accelerates sideways. A guided vehicle would want heading from the start, and that's what the pad alignment provides.

Calibration: hard- and soft-iron ellipsoid fit with the board **installed in the rocket**, including the motor case if it's steel [21]. Then magnetic declination from a world magnetic model at the pad position.

---

## 9. Calibration

| What | When | How | Who |
|---|---|---|---|
| Accelerometer bias and scale (per axis) | Once per board, check yearly | 6-position test: each axis up and down, still, averaged | Console command plus host script |
| Accelerometer cross-axis alignment | Once per board | Same data, more positions (12-24) | Host script |
| Gyro bias | **Every flight**, automatic | Zero-rotation updates on the pad | Filter |
| Gyro scale and axis alignment | Once per board | Known rotations: a turntable, or rotating the board by exactly 360° around each axis by hand on a jig; a spin rig for high rates | Host script |
| IMU temperature behaviour | Once per board | Log while warming up still; fit bias versus temperature | Host script |
| Board-to-rocket alignment | Once per installation | On the rail at a known angle, or vertical and turned 180° | Console command |
| Magnetometer hard/soft iron | Once per installation, or after changes | Rotate the whole rocket through many orientations; ellipsoid fit [21] | Console command plus host script |
| Baro | Factory calibrated (PROM); pad reference automatic | Already done | - |
| GPS antenna offset from the IMU | Once per installation | Measure with a ruler | Config |
| Filter tuning (process and measurement noise) | Once, refined after flights | Noise densities and bias stability from **Allan variance** of a few hours of still data [20]; check against simulation (NEES/NIS) and real flight logs | Host script |

Calibration constants live in the FC's config (flash), with versions and dates, and go into the log header so a flight can always be reprocessed.

---

## 10. What to send over the radio

### Raw or fused?

| Option | Pros | Cons |
|---|---|---|
| Stream raw IMU | Ground could recompute | Impossible on LoRa (~kB/s needed vs tens of bytes per frame); wasteful |
| Fused only | Compact, directly useful | If the filter goes wrong, the ground sees only the wrong answer |
| **Fused + independent raw + health** | Useful, and the ground can see when the filter disagrees with reality | A few more bytes |

**Recommendation: fused + independent raw + health.** "Independent raw" means values that don't pass through the filter:

- **GPS lat/lon/alt as the receiver reports them: always.** Recovery must never depend on the filter.
- Baro altitude above pad (already sent).
- Axial acceleration (already sent).

Raw IMU goes to the **flight log at full rate**, not the radio. For checking on the ground, a separate "sensors" diagnostic frame on request (STANDBY/CONFIG only) can carry one raw accel/gyro/mag sample and the filter's bias estimates.

### Attitude on the wire

| Option | Bytes | Notes |
|---|---|---|
| Euler angles | 6 | Singular at vertical. No. |
| **Quaternion, 4 × i16** (already in the schema) | 8 | Simple and exact; the ground normalises |
| Quaternion "smallest three" (drop the largest component, 3 × 10 bits + 2) [24] | 4 | Saves 4 bytes per frame, needs care to encode and decode |
| Tilt + azimuth + roll | 6 | Human-friendly, but derivable on the ground anyway |

**Recommendation: keep the 4 × i16 quaternion that's already there.** Switch to smallest-three only if airtime gets tight. The ground app shows tilt from vertical, tilt direction and roll rate, all computed from the quaternion.

### Proposed telemetry additions

Appended to FLIGHT with `since = 3` (radio 1.3), so old receivers and recordings keep working (see [protocols.md](protocols.md)):

| Field | Type | Meaning |
|---|---|---|
| `vel_z` (exists) | i16 dm/s | Filled from the navigation filter |
| `quat_*` (exist) | 4 × i16 | Filled from the navigation filter |
| `vel_n`, `vel_e` | i16 dm/s each | Horizontal velocity |
| `nav_alt` | i32 cm above pad | Fused altitude (`baro_alt` stays the baro-only value) |
| `nav_flags` | u8 | Which sensors are in use: GPS, baro gated, accel saturated, gyro saturated, filters disagree |
| `sigma_pos`, `sigma_vel` | u8 each, log scale | How sure the filter is |

That adds 12 bytes per frame. At 4 Hz, airtime is already significant, so measure the effect, and consider smallest-three or a lower rate for some fields. STATUS can carry the pad-side information: alignment state ("nav ready"), tilt on the rail, estimated gyro bias magnitude. "Nav ready" can become an arm-check condition.

---

## 11. What to log

- **Every raw sample** at its full rate, with its timestamp: IMU (accel, gyro, mag, temperature), high-g accel, baro (pressure, temperature), GPS (UBX `NAV-PVT` as received), and the PPS edge time if wired.
- **The nav solution** at ~50-100 Hz, plus filter health: innovations, NIS, which updates were rejected and why, phase changes.
- **The configuration**: calibration constants, filter parameters, firmware version.
- **Format:** the current log is CSV lines, plus one console print per IMU sample, which costs main-loop time. Navigation at 500+ Hz needs **binary records** (fixed little-endian structs with a type byte, like the radio protocol), converted to CSV by the log tools.

The log analyzer then gets a **replay** (the same C filter compiled for the host, fed from the log) and an **RTS smoother** for the best possible trajectory after the flight [26].

---

## 12. Compute and timing on the RP2040

**Timing comes first.** Sampling must not depend on how busy the main loop is. Options:

| Option | Pros | Cons |
|---|---|---|
| Keep polling in the main loop | No change | Gaps of 20-30 ms measured today. Not acceptable. |
| **Hardware timer interrupt at the IMU rate** reads the IMU and timestamps it into a ring buffer | Regular samples whatever the main loop does | I2C reads in an interrupt (~0.5 ms each at 400 kHz) need care; better done with DMA |
| Dedicated core | Core 1 does sensors and navigation; USB moves to core 0's loop | Clean separation, deterministic | Moving the USB stack is real work |
| IMU with FIFO and data-ready pin (new hardware) | The sensor keeps time; read in batches | Best; needs a new IMU (§13) |

**Recommendation (updated after measuring, see [sampling-plan.md](sampling-plan.md#how-to-run-the-sampling-options)): the dedicated core, as part of step 0.** One core samples and navigates, driven by a hardware timer (or the IMU's FIFO interrupt on the next board); the other does all I/O. No RTOS for now. Whatever is chosen, the console print per IMU sample goes.

**Floating point:** the RP2040 has no FPU. The ROM float routines are decent, but each operation still takes tens of cycles and the time varies [19]. Rough budget for the 16-state filter:

- Strapdown integration (~200-300 float operations per step) at 500 Hz: fine.
- Covariance prediction P = F P Fᵀ + Q: thousands of operations. Done naively at 200 Hz it would eat most of a core. Exploit F's sparsity (most blocks are zero or identity), and run it at 50-100 Hz on accumulated increments.
- Sequential scalar updates: cheap.

**Plan: benchmark on hardware first** (a step-0 deliverable). It decides 100 Hz versus 50 Hz covariance prediction. The **RP2350** (Cortex-M33 with a single-precision FPU, same SDK) [19] removes the problem, but needs a PCB change.

---

## 13. Hardware recommendations

The navigation code should work on today's board, and get better when parts change. For "guided-rocket" quality, these are the upgrades in order of value:

| # | Change | Why | Pros | Cons |
|---|---|---|---|---|
| 1 | **GPS: u-blox M10-class (e.g. MAX-M10S), UBX `NAV-PVT` at 10-25 Hz, airborne model, PPS to a GPIO** | 1 Hz NMEA is the biggest single weakness; velocity and accuracy fields are essential | Up to 25 Hz [13], cheap, low power, documented | Board change. Meanwhile today's S1216F8-BD can do 20 Hz with binary output [35], a firmware-only improvement. |
| 2 | **High-g accelerometer** (ADXL375, ±200 g [18], as on TeleMetrum [10]) | Boost exceeds the BNO055's 16 g | Proper boost velocity; SPI | One more chip |
| 3 | **Navigation IMU with FIFO, data-ready and SPI** | Regular samples, lower noise, vibration-robust | **BMI088:** ±24 g, built for vibration, common in drone autopilots [16]. **ICM-42688-P:** very low noise (2.8 m°/s/√Hz, ~70 µg/√Hz [17]), ±16 g (a ±32 g / ±4000 °/s sibling exists; check its datasheet). | Board change; the BNO055 could stay as a backup IMU |
| 4 | **RP2350 MCU** | Hardware float; more speed and RAM | Same SDK and toolchain [19] | Different package, so a PCB change |
| 5 | Separate magnetometer, away from steel and currents | Better heading on the pad | Cleaner data | Placement constraints |
| 6 | Second barometer | Voting, a backup | Cheap | Small |

**Without hardware changes**, the plan still gives: a good vertical channel (filter A), attitude by gyro integration with pad alignment, and 3D position from slow GPS plus inertial. That's fine for flights that stay under 16 g with modest spin, and about as good as the BNO055 allows.

**For the PCB revision planned later this year** (new accelerometers and IMUs, RP2350; your answer in §18), and because spaceshots are in scope:

- **Gyro range:** ±2000 °/s is 5.6 rev/s. Spin-stabilised stages can exceed it; parts with ±4000 °/s exist (check before choosing).
- **High-g accelerometer:** ±200 g (ADXL375 [18]) covers boost and staging shocks.
- **A second IMU** of a different type, for voting and fault detection in the pure-inertial part of a spaceshot.
- **Buses, interrupt pins, PPS and IMU clock input:** the timing requirements are in [sampling-plan.md](sampling-plan.md#what-the-next-pcb-needs-for-this).

---

## 14. Testing and validation

A navigation filter that's only tested in flight is untested. Proposed test ladder:

1. **Unit tests on the host** (like `tests/host`): quaternion maths, strapdown against analytic motions (constant rotation, coning), each measurement update's Jacobian checked against numerical differences.
2. **Simulated flights:** a 6-DOF trajectory (RocketPy [25] supports rockets, Monte Carlo and sensor noise) → synthetic sensor data with modelled noise, bias, saturation, transonic baro error, GPS loss → **the same C filter** compiled for the host → compare with the true trajectory. Hundreds of Monte Carlo runs give error statistics. The filter's own uncertainty must match its actual errors (the NEES/NIS consistency tests).
3. **Replay real logs:** every bench session and flight is reprocessed after each filter change, as a regression test.
4. **Bench tests:** still for hours (Allan variance [20], bias versus temperature); rotations on a jig (scale, alignment); a turntable or drill for high rates.
5. **Moving tests:** walk and drive with the FC and GPS (dead reckoning during forced GPS outages); an elevator or drone for the baro and vertical channel.
6. **Hardware-in-the-loop:** feed simulated sensor data to the real FC over USB and check its outputs and timing.
7. **Flights:** low-power first, logging only (navigation drives nothing), then compare onboard estimates with the post-flight smoothed trajectory; only after several good flights do events rely on filter B.

---

## 15. Roadmap

| Step | Deliverable | Done when |
|---|---|---|
| **0. Foundations** | Fixed-rate sampling on a dedicated core, timestamps, working binary logging, faster GPS, mounting config, float benchmark, host replay. Full work list: [sampling-plan.md](sampling-plan.md#the-step-0-work-list) | Even samples at the target rate, no gaps over an hour; logs replay on the host |
| **1. Vertical channel** | Filter A (baro + axial accel); launch / burnout / apogee / landing detection with Mach lockout, voting and timers; `vel_z` in telemetry | Correct events in simulation and on replayed logs; then logging-only flights |
| **2. Attitude** | Pad alignment (zero-velocity/rate updates), gyro bias estimation, strapdown quaternion; quaternion in FLIGHT; tilt in the apps; "nav ready" | Attitude matches jig rotations; drift on the bench within budget |
| **3. Full navigation** | 16-state error-state filter with GPS (UBX if the module allows), baro, rail constraint, delayed fusion; new telemetry fields | Simulation Monte Carlo consistent; replay of flights agrees with the smoother |
| **4. Integrity** | Innovation gating everywhere, per-sensor checks, health flags, cross-check A ↔ B, faults | Injected faults (GPS jump, baro spike, saturation) are caught in simulation |
| **5. Post-flight tools** | Host replay + RTS smoother in the log analyzer, plots of innovations | Best trajectory from every flight |
| **6. Hardware upgrade** | New GPS, high-g accel, nav IMU, maybe RP2350 | Same filter, better numbers |
| Later | Invariant EKF variant [4]; gyro scale states; apogee prediction for air brakes | As needed |

Each step ships on its own and is useful before the next starts.

---

## 16. Expected performance (rough, to set expectations)

These are estimates from the error-growth rules in §3, not measurements.

| Quantity | Today's hardware | With the upgrades |
|---|---|---|
| Altitude above pad, subsonic | ±0.3-1 m (baro-limited) | Same |
| Apogee time | Within ~0.1-0.5 s | Same, better on fast flights |
| Vertical speed, boost | Wrong when the accel saturates (>16 g) | ±1-2% of speed (high-g accel) |
| Tilt at apogee, 20-30 s flight, little spin | A few degrees (gyro bias residual) | ~1-2° |
| Tilt with fast roll (>2 rev/s) | After a pitch-over, the tilt direction can be off by tens of degrees unless the roll gyro's scale is calibrated | Degrees, with calibration |
| Horizontal position, 2-stage spaceshot, no GPS or baro above ~30 km | Not meaningful (16 g clipping, 58 Hz sampling) | Hundreds of metres to kilometres at apogee, dominated by pad alignment and gyro bias (see the drift calculator in the HTML version) |
| Horizontal position with GPS | ~5-10 m, updated at 1 Hz | ~2-5 m, 10-25 Hz |
| Horizontal position, GPS lost for 10 s in boost | Tens of metres | Several metres |

---

## 17. Safety, rules and legal notes

- **Events must be robust.** Deployment logic uses filter A with voting and timers. Filter B informs it only after it has proven itself on real flights.
- **Range rules.** Rocketry associations regulate active stabilisation and control; check the current Tripoli Unified Safety Code [31] (and the NAR codes, and your local aviation authority) before flying anything that steers.
- **Export controls.** Guidance and navigation systems for rockets, and GNSS receivers that work above the CoCom / MTCR limits, are export-controlled in many countries [14]. Navigation as described here (estimation for tracking, recovery and stabilisation) is standard published material. Turning it into target guidance is a different legal category. Find out the rules in your country before going there.

---

## 18. Your answers, and what is still open

Answered 2026-11-12:

| Question | Your answer | What it changes |
|---|---|---|
| GPS module | SkyTraq **S1216F8-BD** today; maybe a u-blox M9Q or M10Q with a higher rate later | Today's module can already do 20 Hz binary [35], so a GPS improvement is firmware-only (step 0.5). UBX `NAV-PVT` accuracy fields come with the u-blox. |
| Flights | **Really aggressive, up to 2-stage spaceshots** | No GPS or baro for the high part of the flight (§3.9): IMU quality, alignment and timing become the priorities; high-g accelerometer, gyro range and a second IMU on the new PCB (§13) |
| PCB revision | **Later this year:** new accelerometers and IMUs, RP2350 | Step 0 is designed to carry over unchanged; only sensor drivers change. The timing hardware it needs is in [sampling-plan.md](sampling-plan.md#what-the-next-pcb-needs-for-this). |
| Mounting | **Set by the user or detected automatically** | Sensor → board → body axes, a `CONFIG` mounting setting, and nose-axis detection from gravity on the pad ([sampling-plan.md](sampling-plan.md#mounting-set-by-the-user-or-detected)) |
| Flight events | **Not decided yet** | Fine: step 0 doesn't depend on it. It reserves the place (the real-time core) and filter A feeds it first. |

Still open:

1. **Flight numbers for the spaceshot:** peak acceleration per stage, burnout speed, apogee, expected roll rate. They size the gyro and accelerometer ranges on the new PCB.
2. **Does each stage carry its own flight computer?** This decides whether navigation must survive staging on one board, and whether two boards share data.
3. **Is the S1216F8-BD's PPS pin routed** to the RP2040 on today's board?

---

## References

Papers and books

1. PX4 Autopilot, *Using PX4's Navigation Filter (EKF2)*: delayed fusion horizon, output predictor, IMU used for prediction only, sensor rate minimums. https://docs.px4.io/main/en/advanced_config/tuning_the_ecl_ekf.html
2. J. Solà, *Quaternion kinematics for the error-state Kalman filter*, arXiv:1711.02508, 2017: the error-state filter, quaternion conventions, all Jacobians. https://arxiv.org/abs/1711.02508
3. F. L. Markley, *Attitude Error Representations for Kalman Filtering*, J. Guidance, Control, and Dynamics 26(2), 2003: the multiplicative EKF (quaternion estimate, 3-parameter error). https://ntrs.nasa.gov/citations/20020060647
4. A. Barrau, S. Bonnabel, *The Invariant Extended Kalman Filter as a Stable Observer*, IEEE TAC 62(4), 2017. https://arxiv.org/abs/1410.1465
5. P. G. Savage, *Strapdown Inertial Navigation Integration Algorithm Design*, Part 1 (attitude) and Part 2 (velocity and position), J. Guidance, Control, and Dynamics 21(1) and 21(2), 1998: coning and sculling.
6. P. D. Groves, *Principles of GNSS, Inertial, and Multisensor Integrated Navigation Systems*, 2nd ed., Artech House, 2013: frames, gravity models, loosely / tightly coupled integration. https://insidegnss.com/principles-of-gnss-inertial-and-multisensor-integrated-navigation-systems/
7. S. Steffes, *Development and Analysis of SHEFEX-2 Hybrid Navigation System Experiment*, dissertation, Univ. Bremen / DLR, 2013: IMU + GPS + star tracker, 400 Hz strapdown, slower filter, UKF + RTS smoothing post-flight. https://media.suub.uni-bremen.de/handle/elib/488 , https://elib.dlr.de/82946/
8. R. Mahony, T. Hamel, J.-M. Pflimlin, *Nonlinear Complementary Filters on the Special Orthogonal Group*, IEEE TAC, 2008. https://researchportalplus.anu.edu.au/en/publications/nonlinear-complementary-filters-on-the-special-orthogonal-group/ ; S. Madgwick, *An efficient orientation filter for inertial and inertial/magnetic sensor arrays*, report, 2010. https://courses.cs.washington.edu/courses/cse466/14au/labs/l4/madgwick_internal_report.pdf
9. Attitude estimation of a projectile in free flight (Mines Paris): accelerometers don't give the gravity direction in free fall. https://cas.minesparis.psl.eu/~petit/papers/cep22/main.pdf
26. RTS smoothing: SBG Systems glossary https://www.sbg-systems.com/glossary/rts-rauch-tung-striebel/ ; launch vehicle flight analysis with EKF + RTS (ESA ICATT paper) https://indico.esa.int/event/111/contributions/380/attachments/354/395/MVFLAU_ICATT_Paper_V10.pdf
29. NASA, AIAA SciTech 2022: error-state EKF (UDU) post-flight navigation analysis for a suborbital vehicle. https://ntrs.nasa.gov/api/citations/20210023718/downloads/AIAA_SciTech2022_TP2_NAVDQG.pdf
30. Cornell MAE 6760 report, UKF for high-power rocket state estimation https://govindchari.github.io/assets/pdf/MAE_6760_Final_Report.pdf ; Auburn thesis, *Analysis of an Application where the Unscented Kalman Filter is not Appropriate* https://etd.auburn.edu/handle/10415/1908
34. Loosely vs tightly coupled INS/GNSS (SBG Systems). https://support.sbg-systems.com/sc/kb/integrated-motion-navigation-sensors/inertial-navigation-system-ins

Rocketry practice

10. Altus Metrum: AltOS 1.0 notes on the Kalman filter ("computes apogee much more accurately ... within a fraction of a second") https://keithp.com/blogs/Altos1.0 ; TeleMetrum (ADXL375 high-g accelerometer) https://altusmetrum.org/TeleMetrum/
11. Featherweight Raven: user manual (liftoff detection: >3 g integrating to 3 mph) https://pages.hmc.edu/spjut/AdvRoc/PDF/raven_users_manual_2014may20.pdf ; Blue Raven development thread on Rocketry Forum (400 ft/s default baro-trust threshold, voting) https://www.rocketryforum.com/goto/post?id=2440706
12. Rocketry Forum, *Understanding Mach Delay* (shock waves at the static port, false apogee; forum experience, not lab data) https://www.rocketryforum.com/threads/understanding-mach-delay.153542/
23. Vent hole sizing: FreeCAD Rocket Vent Hole Size Calculator (1/4" per 100 in³) https://wiki.freecad.org/Rocket_Vent_Hole_Size_Calculator/en ; Rocketry Forum thread quoting the PerfectFlite formula https://www.rocketryforum.com/threads/could-someone-help-me-with-vent-holes.185032/
25. RocketPy, 6-DOF rocket trajectory simulation with Monte Carlo and sensors. https://pypi.org/project/rocketpy
31. Tripoli Rocketry Association, Unified Safety Code. https://tripoli.org/safety
32. ICAS 2022 paper comparing a pitot velocity with baro-derived and Kalman-filter velocity on a rocket. https://www.icas.org/ICAS_ARCHIVE/ICAS2022/data/papers/ICAS2022_0414_paper.pdf

Sensors and hardware

13. u-blox: ZED-F9P datasheet (airborne <4 g: 4 g, 500 m/s, 80 km) https://cdn.sparkfun.com/assets/a/8/5/f/5/ZED-F9P-04B_DataSheet_UBX-21044850.pdf ; MAX-M10S datasheet https://cdn.sparkfun.com/assets/7/5/9/a/a/MAX-M10S_DataSheet_UBX-20035208.pdf ; MAX-M10 product summary (up to 25 Hz) https://content.u-blox.com/sites/default/files/MAX-M10_ProductSummary_UBX-20017987.pdf ; M10 rate change notice https://shop.richardsonrfpd.com/docs/rfpd/u-blox_PCN_UBX-23006557.pdf
14. CoCom limits (1000 knots / 18 km; "and" vs "or" implementations; MTCR 600 m/s) https://en.wikipedia.org/wiki/CoCom ; Trimble R7 manual on CoCom behaviour https://www.manualsdir.com/manuals/208376/trimble-outdoors-r7-r8.html?page=22
15. Bosch BNO055 datasheet (copy) https://git.wmi.amu.edu.pl/s442333/EmpatycznyRobot_v2/raw/branch/master/datasheets/BNO055.pdf ; Bosch community thread on BNO055 bias instability https://community.bosch-sensortec.com/t5/MEMS-sensors-forum/THE-bias-instability-of-BNO055/td-p/94733
16. Bosch BMI088. https://www.bosch-sensortec.com/products/motion-sensors/imus/bmi088/
17. TDK InvenSense ICM-42688-P. https://invensense.tdk.com/products/icm-42688-p/
18. Analog Devices ADXL375 (Adafruit guide). https://learn.adafruit.com/adafruit-adxl375/overview
19. RP2040 floating point (Cornell ECE4760) https://people.ece.cornell.edu/land/courses/ece4760/RP2040/C_SDK_floating_point/index_floating_point.html ; RP2350 vs RP2040 (SparkFun) https://news.sparkfun.com/11692
20. Allan variance: MathWorks, *Inertial Sensor Noise Analysis Using Allan Variance* https://au.mathworks.com/help/nav/ug/inertial-sensor-noise-analysis-using-allan-variance.html ; MEMS gyro Allan analysis (Sensors / PMC) https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7506677/ (IEEE Std 952-1997 defines the method)
21. Magnetometer calibration: Vasconcelos et al., *A Geometric Approach to Strapdown Magnetometer Calibration in Sensor Frame* https://typeset.io/pdf/geometric-approach-to-strapdown-magnetometer-calibration-in-46g30tow1n.pdf ; practical walkthrough https://teslabs.com/articles/magnetometer-calibration ; installation and interference (Advanced Navigation) https://docs.advancednavigation.com/certus/Installing/Magnetics.htm
22. Innovation gating: NIS https://kalman-filter.com/normalized-innovation-squared/ ; caveat on statistics after gating, arXiv:2512.18508 https://arxiv.org/abs/2512.18508
24. Quaternion "smallest three" compression (Gaffer On Games). https://www.gafferongames.com/post/snapshot_compression/
27. Roll scale-factor error in spinning vehicles (US patent 10539421). https://uspto.report/patent/grant/10539421
28. Aliasing and vibration in MEMS sensors: DigiKey https://www.digikey.com/en/articles/how-to-prevent-aliasing-in-digital-mems-sensors ; SBG Systems https://www.sbg-systems.com/glossary/how-to-handle-vibrations/
35. SkyTraq: GPS World on the S1216F8-BD (20 Hz) https://www.gpsworld.com/skytraq-introduces-consumer-gpsgnss-receiver/ ; S1722F8 sister-module datasheet (4 g, 20 Hz) https://download.kamami.pl/p211157-s1722v8_v0.8.pdf ; binary message manual AN0037 https://www.skytraq.com.tw/homesite/AN0037.pdf
36. BNO055 output rate in practice: Bosch community thread https://community.bosch-sensortec.com/t5/MEMS-sensors-forum/BNO055-ODR-2/m-p/8139 ; Wolles Elektronikkiste guide https://wolles-elektronikkiste.de/en/bno055-9-dof-sensor

A note on sources: the forum and vendor sources (Rocketry Forum, Featherweight threads, vent-hole rules) are field experience, not controlled tests. The papers, books and datasheets are the authority for the maths and the sensor limits.
