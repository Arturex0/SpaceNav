#ifndef HEALTH_H
#define HEALTH_H

#include <stdint.h>
#include <stdbool.h>

// Fault bits are kept sensor-agnostic (FAULT_IMU_0, not e.g. "IMU not
// found" vs "IMU init failed") so this doesn't need to change if the
// underlying hardware changes later - a given sensor slot either has a
// fault right now or it doesn't. The specific cause of a fault belongs in
// whatever log/cdc message reported it, not in the fault bit itself.
//
// FAULT_NONE is 0, not a shifted bit - in a bitmask, "no faults" is
// already the all-zero value for free. It exists only for readable
// comparisons/initialization (`faults == FAULT_NONE`), never as something
// passed to health_report_fault().
//
// One fault namespace for every firmware (flight, handheld, modem): a
// board simply never reports the bits for hardware it doesn't have, so
// the codes mean the same thing wherever they show up.
typedef enum {
    FAULT_NONE                 = 0,

    FAULT_IMU_0                = 1u << 0,  // primary IMU: not found, or found but failed to init
    FAULT_GPS_0                = 1u << 1,  // primary GNSS: no serial activity at all - not "no fix yet"

    FAULT_FLASH_NOT_RESPONDING = 1u << 2,
    FAULT_FLASH_ID_MISMATCH    = 1u << 3,

    FAULT_LOG_SPACE_LOW        = 1u << 4,  // advisory - plenty of room for now, time to offload soon
    FAULT_LOG_SPACE_FULL       = 1u << 5,  // critical - not enough room left to trust a flight's data

    FAULT_RADIO_0              = 1u << 6,  // primary radio: can't be brought up, or a background recovery failed
    FAULT_BARO_0               = 1u << 7,  // primary barometer: PROM CRC bad, or repeated bad/implausible readings
    FAULT_LOG_NOT_RECORDING    = 1u << 8,  // the flight log isn't being written (not formatted, no space, writes failing)
} fault_flag_t;

void health_init(void);

// Idempotent and edge-triggered: calling with a fault that's already set
// (or clearing one that's already clear) is a cheap no-op - the cdc/log
// report only fires on an actual state transition, so a check that keeps
// re-detecting the same condition every loop iteration doesn't spam the log.
void health_report_fault(fault_flag_t fault);
void health_clear_fault(fault_flag_t fault);

uint32_t health_get_faults(void);
bool     health_is_set(fault_flag_t fault);

// True if any *critical* fault is currently set - the one call the arm
// gate actually needs. Advisory faults (currently just LOG_SPACE_LOW)
// never cause this to return true.
bool health_has_critical_fault(void);

// Whether a specific fault bit is in the critical set - lets consumers
// (e.g. the LED/buzzer indicator) pick a severity per-fault without
// duplicating the critical/advisory classification outside this module.
bool health_fault_is_critical(fault_flag_t fault);

// Human-readable name for a single fault bit (e.g. "FAULT_IMU_0"), for
// cdc/log output. `fault` must be exactly one bit - callers with a
// multi-bit mask from health_get_faults() should test/print bit by bit.
// Returns "FAULT_UNKNOWN" for a bit not in fault_flag_t.
const char *health_fault_name(fault_flag_t fault);

#endif
