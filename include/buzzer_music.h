#ifndef BUZZER_MUSIC_H
#define BUZZER_MUSIC_H

#include <stdint.h>
#include <stdbool.h>

typedef struct {
    uint16_t freq;     // 0 for REST
    uint16_t duration; // ms
} note_t;

void buzzer_song_start(const note_t* song, uint32_t length);
void buzzer_song_stop(void);
void buzzer_song_update(void);

bool buzzer_song_is_playing(void);

#endif
