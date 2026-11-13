#include "pad_reference.h"
#include "baro.h"
#include "gnss.h"
#include "log.h"
#include "cdc_device.h"

#include "pico/time.h"

#include <math.h>
#include <stdio.h>

#define PAD_GPS_AVERAGE_FIXES  30     // averaging time constant, in fixes (~30 s at 1 Hz)
#define PAD_GPS_MIN_FIXES      5      // fixes before the average is reported at all
#define PAD_GPS_MAX_AGE_US     (2 * 1000 * 1000ULL)

static bool     held;
static double   gps_alt_m;            // averaged pad altitude, MSL
static uint32_t gps_fixes;            // fixes averaged since boot (while following)
static uint64_t last_fix_us;          // timestamp of the last fix used

void pad_reference_task(void) {
    if (held) return;

    gps_data_t g;
    get_gps_data(&g);
    if (!g.valid || g.timestamp_us == last_fix_us) return;
    if (time_us_64() - g.timestamp_us > PAD_GPS_MAX_AGE_US) return;   // stale: fix lost
    last_fix_us = g.timestamp_us;

    // Exponential average; the first fixes are a plain running mean so it
    // doesn't start out biased towards the very first one.
    gps_fixes++;
    uint32_t n = gps_fixes < PAD_GPS_AVERAGE_FIXES ? gps_fixes : PAD_GPS_AVERAGE_FIXES;
    gps_alt_m += ((double)g.alt - gps_alt_m) / (double)n;
}

void pad_reference_hold(bool hold) {
    baro_hold_ground_reference(hold);
    if (hold == held) return;
    held = hold;

    if (hold && log_is_active()) {
        char line[64];
        int32_t cm = pad_reference_gps_alt_cm();
        int len = snprintf(line, sizeof(line), "PAD,%llu,%lu,%.2f\n",
            (unsigned long long)time_us_64(), (unsigned long)pad_reference_pressure_pa(),
            cm == INT32_MIN ? NAN : cm / 100.0);   // "nan" = no GPS fix yet
        if (len > 0 && (size_t)len < sizeof(line)) {
            log_append((const uint8_t *)line, (size_t)len);
        }
    }
}

uint32_t pad_reference_pressure_pa(void) {
    return baro_get_ground_reference_pa();
}

int32_t pad_reference_gps_alt_cm(void) {
    if (gps_fixes < PAD_GPS_MIN_FIXES) return INT32_MIN;
    return (int32_t)lround(gps_alt_m * 100.0);
}

void pad_reference_print(void) {
    int32_t cm = pad_reference_gps_alt_cm();
    if (cm == INT32_MIN) {
        cdc_printf("Pad (%s): pressure %lu Pa, GPS altitude unknown (%lu of %d fixes)\n",
            held ? "frozen" : "following", (unsigned long)pad_reference_pressure_pa(),
            (unsigned long)gps_fixes, PAD_GPS_MIN_FIXES);
    } else {
        cdc_printf("Pad (%s): pressure %lu Pa, GPS altitude %.2f m MSL (averaged over %lu fixes)\n",
            held ? "frozen" : "following", (unsigned long)pad_reference_pressure_pa(),
            cm / 100.0, (unsigned long)(gps_fixes < PAD_GPS_AVERAGE_FIXES ? gps_fixes : PAD_GPS_AVERAGE_FIXES));
    }
}
