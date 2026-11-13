#ifndef BARO_H
#define BARO_H

#include <stdbool.h>
#include <stdint.h>

// Barometer: the MS5611 (ms5611.c) on SPI0, shared with the radio, CS on
// GPIO 21 (SPACENAV_BARO_PIN_CS). This module owns its health bit
// (FAULT_BARO_0), its sampling schedule, the flight log lines and the
// altitude-above-the-pad reference.
//
// Sampling: pressure at OSR 4096 (~9 ms per conversion, ~0.012 mbar /
// ~10 cm RMS noise), with a temperature conversion slotted in before every
// BARO_TEMP_EVERY_N-th pressure one - the die temperature changes far
// slower than pressure does. The chip could give ~95 pressure samples a
// second; in practice it's one step per main-loop pass, so the loop sets
// the rate (~50/s on the bench FC, 2026-11-12). Nothing here ever blocks
// the main loop: baro_task() starts a conversion and comes back for the
// result once it's due.

typedef struct {
    int32_t  pressure_pa;       // compensated pressure, Pa
    float    temperature_c;     // compensated die temperature, degC
    float    pressure_alt_m;    // ISA pressure altitude (1013.25 hPa datum), m
    float    altitude_m;        // above the ground reference (the pad), m
    uint64_t timestamp_us;      // time_us_64() when the pressure result was read
    uint32_t sample_count;      // pressure samples since boot
    bool     valid;             // a good sample exists and the sensor isn't faulted
} baro_data_t;

// Brings up SPI0 (shared with the radio, and safe to run before
// radio_init(): it also drives the radio's CS high so the two chips are
// never selected together), resets the MS5611, reads and CRC-checks its
// calibration PROM, and takes one blocking pressure + temperature reading
// to check it gives sensible numbers. Reports/clears FAULT_BARO_0 itself
// and never halts boot. ~25 ms.
void baro_init(void);

// Call from the main loop. Non-blocking. Publishes a new sample whenever a
// pressure conversion finishes and, while a log session is open, writes
// `BARO,<time_us>,<pressure_Pa>,<temp_C>,<alt_m>` to the flight log for
// every sample. After BARO_FAIL_LIMIT bad readings in a row it sets
// FAULT_BARO_0 and retries the chip once a second; the fault clears on its
// own at the next good sample.
void baro_task(void);

// Latest sample (thread-safe copy).
void baro_get_data(baro_data_t *out);

// Ground reference for altitude_m. While not held, it follows the measured
// pressure with a ~10 s time constant, so weather drift on the pad is
// tracked; while held it is frozen. The flight computer holds it from
// ARMED until it's back in STANDBY, so altitude_m is height above the pad
// for the whole flight.
void baro_hold_ground_reference(bool hold);
// Snaps the reference to the latest pressure now (altitude_m -> 0).
void baro_zero_ground_reference(void);
// The reference pressure in Pa (rounded), or 0 before the first good sample.
uint32_t baro_get_ground_reference_pa(void);

// Soft reset + PROM reload (the MS5611 has no reset pin). Same health
// reporting as baro_init(). For the sensor-reset command.
void baro_reinit(void);

// Console report: PROM, latest reading, reference, rate, error counts.
void baro_print_status(void);

#endif
