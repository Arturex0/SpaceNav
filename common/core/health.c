#include "health.h"
#include "cdc_device.h"
#include "event_log.h"
#include "pico/time.h"

#include <stdio.h>

static uint32_t faults = FAULT_NONE;

// Bits that must block arming. Advisory bits (currently just
// LOG_SPACE_LOW) are deliberately left out of this mask - worth warning
// about, never worth grounding the vehicle over on their own. The radio
// is critical: without it the vehicle can't be tracked or found. So is the
// barometer: it's the altitude source for apogee and deployment. And a log
// that isn't recording: a flight without its data can't be analysed.
#define CRITICAL_FAULT_MASK ( \
    FAULT_IMU_0 | \
    FAULT_GPS_0 | \
    FAULT_FLASH_NOT_RESPONDING | \
    FAULT_FLASH_ID_MISMATCH | \
    FAULT_LOG_SPACE_FULL | \
    FAULT_RADIO_0 | \
    FAULT_BARO_0 | \
    FAULT_LOG_NOT_RECORDING \
)

void health_init(void) {
    faults = FAULT_NONE;
}

// Logs a single tagged line per fault transition - same convention as the
// GPS/IMU data lines (timestamp first). Whether it's actually persisted is
// up to the board's event log (see event_log.h): a fault detected during
// early boot still updates the in-RAM state and still reaches
// cdc/LED/buzzer/telemetry either way.
static void log_fault_event(fault_flag_t fault, bool set) {
    char line[48];
    int len = snprintf(line, sizeof(line), "FAULT,%llu,%lu,%d\n",
        (unsigned long long)time_us_64(), (unsigned long)fault, set ? 1 : 0);
    if (len > 0 && (size_t)len < sizeof(line)) {
        event_log_write(line, (size_t)len);
    }
}

void health_report_fault(fault_flag_t fault) {
    if (fault == FAULT_NONE) return;

    bool was_set = (faults & (uint32_t)fault) != 0;
    faults |= (uint32_t)fault;

    if (!was_set) {
        cdc_printf("FAULT SET: 0x%08lx\n", (unsigned long)fault);
        log_fault_event(fault, true);
    }
}

void health_clear_fault(fault_flag_t fault) {
    if (fault == FAULT_NONE) return;

    bool was_set = (faults & (uint32_t)fault) != 0;
    faults &= ~(uint32_t)fault;

    if (was_set) {
        cdc_printf("FAULT CLEARED: 0x%08lx\n", (unsigned long)fault);
        log_fault_event(fault, false);
    }
}

uint32_t health_get_faults(void) {
    return faults;
}

bool health_is_set(fault_flag_t fault) {
    return (faults & (uint32_t)fault) != 0;
}

bool health_has_critical_fault(void) {
    return (faults & CRITICAL_FAULT_MASK) != 0;
}

bool health_fault_is_critical(fault_flag_t fault) {
    return ((uint32_t)fault & CRITICAL_FAULT_MASK) != 0;
}

static const struct { fault_flag_t fault; const char *name; } FAULT_NAMES[] = {
    { FAULT_IMU_0,                "FAULT_IMU_0" },
    { FAULT_GPS_0,                "FAULT_GPS_0" },
    { FAULT_FLASH_NOT_RESPONDING, "FAULT_FLASH_NOT_RESPONDING" },
    { FAULT_FLASH_ID_MISMATCH,    "FAULT_FLASH_ID_MISMATCH" },
    { FAULT_LOG_SPACE_LOW,        "FAULT_LOG_SPACE_LOW" },
    { FAULT_LOG_SPACE_FULL,       "FAULT_LOG_SPACE_FULL" },
    { FAULT_RADIO_0,              "FAULT_RADIO_0" },
    { FAULT_BARO_0,               "FAULT_BARO_0" },
    { FAULT_LOG_NOT_RECORDING,    "FAULT_LOG_NOT_RECORDING" },
};
#define NUM_FAULT_NAMES ((int)(sizeof(FAULT_NAMES) / sizeof(FAULT_NAMES[0])))

const char *health_fault_name(fault_flag_t fault) {
    for (int i = 0; i < NUM_FAULT_NAMES; i++) {
        if (FAULT_NAMES[i].fault == fault) {
            return FAULT_NAMES[i].name;
        }
    }
    return "FAULT_UNKNOWN";
}
