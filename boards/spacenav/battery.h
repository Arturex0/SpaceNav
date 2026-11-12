#ifndef BATTERY_H
#define BATTERY_H

#include <stdbool.h>
#include <stdint.h>

// Battery voltage, read through the resistor divider on GPIO 28 (ADC2):
//
//   VBAT ── 10k ──┬── 2k ── GND
//                 └── GPIO 28
//
// so the pin sees VBAT * 2k / 12k (VBAT / 6): the ADC's 3.3 V full scale
// is 19.8 V of battery. If the resistors are the other way round on the
// board, swap the two values - nothing else depends on them.
#define BATTERY_ADC_PIN        28
#define BATTERY_ADC_INPUT      2         // ADC input number for GPIO 28
#define BATTERY_R_TOP_OHMS     10000     // VBAT to the pin
#define BATTERY_R_BOTTOM_OHMS  2000      // the pin to GND
#define BATTERY_ADC_VREF_MV    3300      // ADC_AVDD

// Below this the reading is just noise: no battery connected (e.g. the
// board running from USB alone). Reported as "unknown" (0 mV).
#define BATTERY_PRESENT_MIN_MV 1000

// Sets up the ADC on the battery pin and takes a first reading, so
// battery_get_mv() is valid straight after this returns. The ADC is
// otherwise unused on this board; anything else that starts using it must
// select its own input each time (battery_task() selects ADC2 each time).
void battery_init(void);

// Call from the main loop. Non-blocking: every 10 ms it averages a short
// burst of conversions (~20 us) into a filter with a ~40 ms time constant,
// fast enough to see the sag at motor ignition. While a log session is
// open it also writes `BATT,<time_us>,<mV>` to the flight log at 10 Hz.
void battery_task(void);

// Filtered battery voltage in mV, or 0 if no battery is connected (or
// battery_init() hasn't run) - 0 is the telemetry's "unknown" value.
uint16_t battery_get_mv(void);

// Console report: raw ADC code, pin voltage, battery voltage, divider.
void battery_print_status(void);

#endif
