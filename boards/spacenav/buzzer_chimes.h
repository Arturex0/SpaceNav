#ifndef BUZZER_CHIMES_H
#define BUZZER_CHIMES_H

#include <stdint.h>
#include <stdbool.h>

// Short informational sounds (chimes) - not melodies. This buzzer is
// loudest at one fixed resonant frequency (see buzzer.c), so these are
// built from short note sequences clustered near that peak, not musical
// pitches.
typedef struct {
    uint16_t freq_hz;     // 0 = rest (silence) for this note's duration
    uint16_t duration_ms;
} chime_note_t;

// Starts playing `notes` from the beginning, interrupting whatever was
// playing before. Non-blocking - call buzzer_chime_tick() frequently
// (same pattern as status_indicator_tick()) from the main loop to
// actually advance through it; this call itself never sleeps.
//
// Use this directly when the call site already has a loop that's going
// to keep running and ticking things anyway. For a one-shot call site
// that has nothing left to tick afterward (e.g. inside init(), before
// the main loop exists yet), use buzzer_chime_play_blocking() instead.
void buzzer_chime_play(const chime_note_t *notes, uint32_t length);

void buzzer_chime_stop(void);
void buzzer_chime_tick(void);
bool buzzer_chime_is_playing(void);

// Plays `notes` to completion before returning, ticking internally.
// For sequential, self-contained call sites (init(), a halt point right
// before a permanent `while(true)` loop) that shouldn't have to depend
// on code outside themselves to finish what they started.
void buzzer_chime_play_blocking(const chime_note_t *notes, uint32_t length);

// --- Preloaded chimes ---
// All three use frequencies clustered close to the resonant peak (see
// buzzer.c) rather than musical pitches, so they're actually loud rather
// than a thin, faraway buzz. Ascending = powering up; descending =
// winding down - the standard convention, no memorization required.
// All three block until finished (see buzzer_chime_play_blocking()
// above) - they're meant to be called from sequential contexts like
// init() and the shutdown halt point, not while something else needs
// to keep running.
//
//  - play_boot(): a short rising phrase, as soon as the buzzer is ready
//    - signals power, before any POST check has run.
//  - play_boot_ready(): a crisp double-beep, played separately at the
//    end of init() only if POST found zero critical faults.
//  - play_power_down(): a short descending phrase, the reverse of boot().
void buzzer_chime_play_boot(void);
void buzzer_chime_play_boot_ready(void);
void buzzer_chime_play_power_down(void);

// Continuously ramps the tone from start_hz to end_hz over roughly
// duration_ms, then stops - not a chime_note_t sequence (a sweep is a
// continuous ramp, not discrete steps), so it's driven by its own small
// bit of state inside buzzer_chime_tick() rather than the note player.
// Non-blocking like buzzer_chime_play(); is_playing()/stop() cover it too.
//
// Practical use: the empirical way to find this transducer's true
// resonant peak on real hardware - sweep across a range and listen for
// where it's loudest - if the datasheet value in buzzer.c ever needs
// double-checking.
void buzzer_chime_play_boot_sweep(uint32_t start_hz, uint32_t end_hz, uint32_t duration_ms);

#endif
