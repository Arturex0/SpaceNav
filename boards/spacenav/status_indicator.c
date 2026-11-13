#include "status_indicator.h"
#include "led.h"
#include "buzzer.h"
#include "health.h"
#include "pico/time.h"

// Pulse count identifies *which* subsystem; color (chosen per-tick from
// health_fault_is_critical()) identifies *how bad*. Flash's two distinct
// fault bits deliberately share one pulse count - the LED's job is coarse
// triage ("go check flash"), not full detail, which is always available
// over cdc/log/telemetry.
typedef struct {
    fault_flag_t fault;
    uint8_t pulses;
} fault_pattern_t;

static const fault_pattern_t FAULT_PATTERNS[] = {
    { FAULT_IMU_0,                1 },
    { FAULT_GPS_0,                2 },
    { FAULT_FLASH_NOT_RESPONDING, 3 },
    { FAULT_FLASH_ID_MISMATCH,    3 },
    { FAULT_LOG_SPACE_LOW,        4 },
    { FAULT_LOG_SPACE_FULL,       4 },
    { FAULT_RADIO_0,              5 },
    { FAULT_BARO_0,               6 },
    { FAULT_LOG_NOT_RECORDING,    7 },
};
#define NUM_FAULT_PATTERNS ((int)(sizeof(FAULT_PATTERNS) / sizeof(FAULT_PATTERNS[0])))

#define PULSE_ON_US         (150 * 1000ULL)
#define PULSE_GAP_US        (150 * 1000ULL)
#define CODE_GAP_US         (1000 * 1000ULL)
#define HEARTBEAT_PERIOD_US (2000 * 1000ULL)
#define HEARTBEAT_PULSE_US  (100 * 1000ULL)
#define ALL_CLEAR_FLASH_US  (400 * 1000ULL)

#define COLOR_GREEN_R  0
#define COLOR_GREEN_G  200
#define COLOR_GREEN_B  0

#define COLOR_ORANGE_R 255
#define COLOR_ORANGE_G 100
#define COLOR_ORANGE_B 0

#define COLOR_RED_R    255
#define COLOR_RED_G    0
#define COLOR_RED_B    0

typedef enum {
    IND_NOMINAL_WAIT,
    IND_NOMINAL_PULSE,
    IND_ALL_CLEAR_FLASH,
    IND_FAULT_PULSE_ON,
    IND_FAULT_PULSE_OFF,
    IND_FAULT_CODE_GAP,
} indicator_state_t;

static bool indicator_enabled = true;
static bool buzzer_indicator_enabled = true;
static indicator_state_t state = IND_NOMINAL_WAIT;
static uint64_t next_event_us = 0;

static uint32_t previous_faults = FAULT_NONE;

static fault_flag_t current_fault = FAULT_NONE;
static uint8_t pulses_remaining = 0;

static uint8_t pulses_for(fault_flag_t fault) {
    for (int i = 0; i < NUM_FAULT_PATTERNS; i++) {
        if (FAULT_PATTERNS[i].fault == fault) {
            return FAULT_PATTERNS[i].pulses;
        }
    }
    return 0;
}

// Finds the next active fault in `faults` after `after` in table order,
// wrapping around. `after` doesn't need to still be active itself - it's
// only used as a position to resume cycling from, so a fault that
// disappeared mid-cycle is skipped over naturally with no special case.
// Returns FAULT_NONE if no faults are active.
static fault_flag_t next_active_fault(uint32_t faults, fault_flag_t after) {
    if (faults == FAULT_NONE) return FAULT_NONE;

    int start_idx = -1;
    for (int i = 0; i < NUM_FAULT_PATTERNS; i++) {
        if (FAULT_PATTERNS[i].fault == after) {
            start_idx = i;
            break;
        }
    }

    for (int offset = 1; offset <= NUM_FAULT_PATTERNS; offset++) {
        int idx = (start_idx + offset) % NUM_FAULT_PATTERNS;
        if (faults & (uint32_t)FAULT_PATTERNS[idx].fault) {
            return FAULT_PATTERNS[idx].fault;
        }
    }

    return FAULT_NONE;
}

static void set_color_for_fault(fault_flag_t fault) {
    if (health_fault_is_critical(fault)) {
        led_set_color(COLOR_RED_R, COLOR_RED_G, COLOR_RED_B);
    } else {
        led_set_color(COLOR_ORANGE_R, COLOR_ORANGE_G, COLOR_ORANGE_B);
    }
}

// Always re-asserts the resonant frequency before sounding - guarantees
// the loudest setting this transducer has regardless of whatever
// buzzer_chimes.c may have last left the tone detuned to for a chime
// note. A no-op while muted.
static void beep_on(void) {
    if (!buzzer_indicator_enabled) return;
    buzzer_set_frequency(BUZZER_RESONANT_FREQ_HZ);
    buzzer_on();
}

static void beep_off(void) {
    buzzer_off();
}

// Starts rendering `fault`'s pulse code from its first pulse - shared by
// the nominal->fault transition and by advancing to the next fault after
// a code gap.
static void begin_fault(fault_flag_t fault, uint64_t now) {
    current_fault = fault;
    pulses_remaining = pulses_for(fault);

    set_color_for_fault(current_fault);
    beep_on();
    pulses_remaining--; // this first pulse is the one just shown
    state = IND_FAULT_PULSE_ON;
    next_event_us = now + PULSE_ON_US;
}

void status_indicator_init(void) {
    indicator_enabled = true;
    buzzer_indicator_enabled = true;
    state = IND_NOMINAL_WAIT;
    next_event_us = time_us_64();
    previous_faults = FAULT_NONE;
    current_fault = FAULT_NONE;
    pulses_remaining = 0;
    led_off();
    beep_off();
}

void status_indicator_set_enabled(bool enabled) {
    indicator_enabled = enabled;
    if (!enabled) {
        led_off();
        beep_off();
    }
}

void status_indicator_set_buzzer_enabled(bool enabled) {
    buzzer_indicator_enabled = enabled;
    if (!enabled) {
        beep_off(); // silence immediately, even mid-beep
    }
}

void status_indicator_tick(void) {
    if (!indicator_enabled) return;

    uint64_t now = time_us_64();
    uint32_t faults = health_get_faults();

    // The all-clear transition interrupts whatever's currently showing
    // immediately, regardless of timing - once the last fault clears,
    // continuing to display a fault pattern would be actively misleading.
    if (previous_faults != FAULT_NONE && faults == FAULT_NONE) {
        state = IND_ALL_CLEAR_FLASH;
        led_set_color(COLOR_GREEN_R, COLOR_GREEN_G, COLOR_GREEN_B);
        beep_on(); // short confirmation chirp
        next_event_us = now + ALL_CLEAR_FLASH_US;
        previous_faults = faults;
        return;
    }
    previous_faults = faults;

    if (now < next_event_us) {
        return; // nothing due yet
    }

    switch (state) {

        case IND_NOMINAL_WAIT:
            if (faults != FAULT_NONE) {
                begin_fault(next_active_fault(faults, FAULT_NONE), now);
            } else {
                led_set_color(COLOR_GREEN_R, COLOR_GREEN_G, COLOR_GREEN_B);
                state = IND_NOMINAL_PULSE;
                next_event_us = now + HEARTBEAT_PULSE_US;
            }
            break;

        case IND_NOMINAL_PULSE:
            led_off();
            state = IND_NOMINAL_WAIT;
            next_event_us = now + (HEARTBEAT_PERIOD_US - HEARTBEAT_PULSE_US);
            break;

        case IND_ALL_CLEAR_FLASH:
            led_off();
            beep_off();
            state = IND_NOMINAL_WAIT;
            next_event_us = now;
            break;

        case IND_FAULT_PULSE_ON:
            led_off();
            beep_off();
            if (pulses_remaining > 0) {
                state = IND_FAULT_PULSE_OFF;
                next_event_us = now + PULSE_GAP_US;
            } else {
                state = IND_FAULT_CODE_GAP;
                next_event_us = now + CODE_GAP_US;
            }
            break;

        case IND_FAULT_PULSE_OFF:
            set_color_for_fault(current_fault);
            beep_on();
            pulses_remaining--;
            state = IND_FAULT_PULSE_ON;
            next_event_us = now + PULSE_ON_US;
            break;

        case IND_FAULT_CODE_GAP:
            if (faults == FAULT_NONE) {
                // Shouldn't normally happen - the all-clear check above
                // already catches this - but fall back safely either way.
                state = IND_NOMINAL_WAIT;
                next_event_us = now;
            } else {
                begin_fault(next_active_fault(faults, current_fault), now);
            }
            break;
    }
}
