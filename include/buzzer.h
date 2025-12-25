#ifndef BUZZER_H
#define BUZZER_H

#include <stdint.h>
#include <stdbool.h>

void buzzer_init(void);
void buzzer_on(void);
void buzzer_off(void);

// Optional: change tone / volume
void buzzer_set_frequency(uint32_t freq_hz);
void buzzer_set_volume(uint8_t volume_percent); // 0–100%

#endif
