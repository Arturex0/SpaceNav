#include "armed_alert.h"
#include "mode_manager.h"
#include "buzzer.h"
#include "buzzer_chimes.h"

#include "pico/time.h"

#define PERIOD_US (2000 * 1000ULL)
#define BEEP_US   (120 * 1000ULL)
#define GAP_US    (100 * 1000ULL)

// The pattern within each period: on, off, on, then silence.
static const uint64_t EDGES[] = { 0, BEEP_US, BEEP_US + GAP_US, 2 * BEEP_US + GAP_US };

static bool active = false;
static bool sounding = false;
static uint64_t period_start;

static void set_sound(bool on) {
    if (on == sounding) {
        return;
    }
    sounding = on;
    if (on) {
        buzzer_set_frequency(BUZZER_RESONANT_FREQ_HZ);
        buzzer_on();
    } else {
        buzzer_off();
    }
}

void armed_alert_tick(void) {
    bool armed = get_flight_mode() == ARMED_MODE;
    uint64_t now = time_us_64();
    if (!armed) {
        if (active) {
            set_sound(false);
            active = false;
        }
        return;
    }
    if (!active) {
        active = true;
        period_start = now;
    }
    if (buzzer_chime_is_playing()) {
        sounding = false;                // the chime owns the buzzer right now
        return;
    }
    uint64_t t = (now - period_start) % PERIOD_US;
    bool on = (t >= EDGES[0] && t < EDGES[1]) || (t >= EDGES[2] && t < EDGES[3]);
    set_sound(on);
}
