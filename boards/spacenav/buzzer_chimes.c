#include "buzzer_chimes.h"
#include "buzzer.h"
#include "pico/stdlib.h"
#include "pico/time.h"

static const chime_note_t *current_notes = NULL;
static uint32_t notes_length = 0;
static uint32_t current_index = 0;
static uint64_t next_note_at_us = 0;
static bool playing = false;

// --- Frequency sweep state ---
// A continuous ramp doesn't fit the discrete chime_note_t model, so it's
// its own small piece of state, checked first in buzzer_chime_tick().
static bool sweeping = false;
static uint32_t sweep_freq = 0;
static uint32_t sweep_end = 0;
static int32_t sweep_step_hz = 0;
static uint64_t sweep_step_interval_us = 0;
static uint64_t sweep_next_step_us = 0;
#define SWEEP_STEPS 100 // resolution of the ramp - duration_ms/SWEEP_STEPS per step

static void start_note(const chime_note_t *note, uint64_t now) {
    if (note->freq_hz > 0) {
        buzzer_set_frequency(note->freq_hz);
        buzzer_on();
    } else {
        buzzer_off();
    }
    next_note_at_us = now + (uint64_t)note->duration_ms * 1000ULL;
}

void buzzer_chime_play(const chime_note_t *notes, uint32_t length) {
    sweeping = false; // a chime and a sweep can't both own the buzzer

    current_notes = notes;
    notes_length = length;
    current_index = 0;
    playing = (notes != NULL && length > 0);

    if (playing) {
        start_note(&current_notes[0], time_us_64());
    } else {
        buzzer_off();
    }
}

void buzzer_chime_stop(void) {
    playing = false;
    sweeping = false;
    buzzer_off();
}

void buzzer_chime_play_blocking(const chime_note_t *notes, uint32_t length) {
    buzzer_chime_play(notes, length);
    while (buzzer_chime_is_playing()) {
        buzzer_chime_tick();
        sleep_ms(10);
    }
}

bool buzzer_chime_is_playing(void) {
    return playing || sweeping;
}

static void sweep_tick(uint64_t now) {
    if (now < sweep_next_step_us) return;

    sweep_freq += sweep_step_hz;

    bool finished = (sweep_step_hz > 0) ? (sweep_freq >= sweep_end) : (sweep_freq <= sweep_end);
    if (finished) {
        sweeping = false;
        buzzer_off();
        return;
    }

    buzzer_set_frequency(sweep_freq);
    sweep_next_step_us = now + sweep_step_interval_us;
}

void buzzer_chime_tick(void) {
    if (sweeping) {
        sweep_tick(time_us_64());
        return;
    }

    if (!playing) return;

    uint64_t now = time_us_64();
    if (now < next_note_at_us) return;

    current_index++;
    if (current_index >= notes_length) {
        playing = false;
        buzzer_off();
        return;
    }

    start_note(&current_notes[current_index], now);
}

void buzzer_chime_play_boot_sweep(uint32_t start_hz, uint32_t end_hz, uint32_t duration_ms) {
    playing = false; // a sweep and a chime can't both own the buzzer

    sweeping = true;
    sweep_freq = start_hz;
    sweep_end = end_hz;
    sweep_step_hz = ((int32_t)end_hz - (int32_t)start_hz) / SWEEP_STEPS;
    if (sweep_step_hz == 0) {
        sweep_step_hz = (end_hz >= start_hz) ? 1 : -1;
    }
    sweep_step_interval_us = ((uint64_t)duration_ms * 1000ULL) / SWEEP_STEPS;

    buzzer_set_frequency(sweep_freq);
    buzzer_on();
    sweep_next_step_us = time_us_64() + sweep_step_interval_us;
}

// --- Preloaded chimes ---
// Frequencies clustered close to the 4000Hz resonant peak (see buzzer.c)
// rather than musical pitches, so these are actually loud instead of a
// thin, faraway buzz.
#define CHIME_NOTE_GAP_MS 50
#define N(freq, dur) {freq, (dur) - CHIME_NOTE_GAP_MS}, {0, CHIME_NOTE_GAP_MS}

#define BOOT_RISE \
    N(3200, 150), \
    N(3600, 150), \
    N(4000, 250)

static const chime_note_t CHIME_BOOT[] = {
    BOOT_RISE,
};
#define CHIME_BOOT_LENGTH ((uint32_t)(sizeof(CHIME_BOOT) / sizeof(CHIME_BOOT[0])))

// A crisp double-beep, played on its own at the end of init() - separate
// from CHIME_BOOT (which already played earlier, right after
// buzzer_init()), with the whole POST sequence's real elapsed time
// between them, so there's no risk of one interrupting the other.
static const chime_note_t CHIME_BOOT_READY[] = {
    N(4000, 100),
    N(4000, 100),
};
#define CHIME_BOOT_READY_LENGTH ((uint32_t)(sizeof(CHIME_BOOT_READY) / sizeof(CHIME_BOOT_READY[0])))

static const chime_note_t CHIME_POWER_DOWN[] = {
    N(4000, 200),
    N(3600, 150),
    N(3200, 200),
};
#define CHIME_POWER_DOWN_LENGTH ((uint32_t)(sizeof(CHIME_POWER_DOWN) / sizeof(CHIME_POWER_DOWN[0])))

void buzzer_chime_play_boot(void) {
    buzzer_chime_play_blocking(CHIME_BOOT, CHIME_BOOT_LENGTH);
}

void buzzer_chime_play_boot_ready(void) {
    buzzer_chime_play_blocking(CHIME_BOOT_READY, CHIME_BOOT_READY_LENGTH);
}

void buzzer_chime_play_power_down(void) {
    buzzer_chime_play_blocking(CHIME_POWER_DOWN, CHIME_POWER_DOWN_LENGTH);
}
