#ifndef PAD_REFERENCE_H
#define PAD_REFERENCE_H

#include <stdbool.h>
#include <stdint.h>

// The pad: where "above pad" altitudes are measured from, and how high the
// pad itself is above sea level. Two numbers, both followed slowly while
// the vehicle is on the ground (CONFIG/STANDBY) and frozen from ARMED until
// it's back in STANDBY:
//
//   pressure    the barometer's ground reference (baro.c, ~10 s average)
//   GPS height  the GPS altitude (MSL), averaged over ~30 fixes - one GPS
//               fix jitters by metres; the average is what the pad is
//
// They go out in every STATUS frame so the ground can show both sensors in
// both frames: GPS above pad = gps_alt - pad GPS height, barometer above
// sea level = pad GPS height + baro_alt. Freezing writes a
// `PAD,<time_us>,<pressure_Pa>,<gps_alt_m>` line to the flight log.

// Call from the main loop. Cheap: does nothing until a new GPS fix arrives.
void pad_reference_task(void);

// Freeze (true) or follow (false). Also holds the barometer's reference.
void pad_reference_hold(bool hold);

// Reference pressure in Pa, 0 = unknown.
uint32_t pad_reference_pressure_pa(void);

// Averaged pad GPS altitude in cm above sea level, INT32_MIN = unknown
// (fewer than PAD_GPS_MIN_FIXES fixes averaged so far).
int32_t pad_reference_gps_alt_cm(void);

// Console report (part of BARO).
void pad_reference_print(void);

#endif
