#ifndef LED_H
#define LED_H

#include "pico/stdlib.h"

// Initialize PWM-driven RGB LED (common-anode)
void led_init();

// Set LED color (0–255 brightness per channel)
void led_set_color(uint8_t r, uint8_t g, uint8_t b);

// Turn off LED
void led_off();

// Flash color for duration (blocking)
void led_flash_color(uint8_t r, uint8_t g, uint8_t b, uint32_t duration_ms);

// Smooth fade to target color
void led_fade_to(uint8_t r, uint8_t g, uint8_t b, uint32_t duration_ms, uint8_t steps);

#endif
