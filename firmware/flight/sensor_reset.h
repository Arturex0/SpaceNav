#ifndef SENSOR_RESET_H
#define SENSOR_RESET_H

#include <stdbool.h>

typedef enum {
    RESET_SENSOR_GNSS,
    RESET_SENSOR_IMU,
    RESET_SENSOR_RADIO,
    RESET_SENSOR_BARO,      // no reset pin - a software reset (MS5611 RESET command)
} reset_sensor_t;

// Pulses the sensor's dedicated hardware RST pin (active-low) and
// re-runs its own init sequence afterward to restore configuration - a
// reset wipes a chip back to power-on defaults, so init is not optional
// cleanup here, it's required for the sensor to work again at all.
//
// Only honored in CONFIG_MODE or STANDBY_MODE - refused (and reported
// over cdc) in any mode where losing a sensor mid-operation would be
// dangerous. Callers from any transport (USB today, radio uplink later)
// share this one gate instead of each re-checking flight mode
// themselves. Returns false if refused, or if `sensor` isn't wired to a
// pin yet.
bool sensor_reset_trigger(reset_sensor_t sensor);

// Case-sensitive match against each target's reporting name (e.g.
// "GNSS", "RADIO") - shared by any command parser that needs to turn
// user-typed text into a reset_sensor_t. Returns false (and leaves
// *out untouched) if nothing matches.
bool sensor_reset_from_name(const char *name, reset_sensor_t *out);

#endif
