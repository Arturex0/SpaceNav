#include "buzzer_music.h"
#include "buzzer.h"        // from previous answer
#include "pico/stdlib.h"

static const note_t* current_song = NULL;
static uint32_t song_length = 0;

static uint32_t note_index = 0;
static absolute_time_t note_end_time;
static bool playing = false;

void buzzer_song_start(const note_t* song, uint32_t length)
{
    current_song = song;
    song_length = length;
    note_index = 0;
    playing = true;

    // Play first note immediately
    if (song[0].freq == 0) {
        buzzer_off();
    } else {
        buzzer_set_frequency(song[0].freq);
        buzzer_on();
    }

    note_end_time = make_timeout_time_ms(song[0].duration);
}

void buzzer_song_stop(void)
{
    buzzer_off();
    playing = false;
}

bool buzzer_song_is_playing(void)
{
    return playing;
}

void buzzer_song_update(void)
{
    if (!playing) return;

    // Note finished?
    if (!time_reached(note_end_time))
        return;

    note_index++;

    if (note_index >= song_length) {
        buzzer_song_stop();
        return;
    }

    uint16_t freq = current_song[note_index].freq;
    uint16_t dur  = current_song[note_index].duration;

    if (freq == 0) {
        buzzer_off();
    } else {
        buzzer_set_frequency(freq);
        buzzer_on();
    }

    note_end_time = make_timeout_time_ms(dur);
}
