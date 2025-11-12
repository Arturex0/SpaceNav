#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "led.h"

// === RGB LED Pins (common-anode) ===
#define LED_R_PIN 2
#define LED_G_PIN 0
#define LED_B_PIN 1

// PWM slice tracking
static uint slice_r, slice_g, slice_b;

// Track current color (0–255)
static uint8_t curr_r = 0, curr_g = 0, curr_b = 0;

// Convert 0–255 brightness to 16-bit PWM (inverted for common-anode)
static inline void set_pwm_level(uint pin, uint slice, uint8_t brightness) {
    uint16_t level = 65535 - ((uint16_t)((brightness / 255.0f) * 65535.0f));
    pwm_set_gpio_level(pin, level);
}

void led_init() {
    // Setup PWM on all RGB pins
    gpio_set_function(LED_R_PIN, GPIO_FUNC_PWM);
    gpio_set_function(LED_G_PIN, GPIO_FUNC_PWM);
    gpio_set_function(LED_B_PIN, GPIO_FUNC_PWM);

    slice_r = pwm_gpio_to_slice_num(LED_R_PIN);
    slice_g = pwm_gpio_to_slice_num(LED_G_PIN);
    slice_b = pwm_gpio_to_slice_num(LED_B_PIN);

    pwm_config config = pwm_get_default_config();
    pwm_config_set_clkdiv(&config, 4.0f);
    pwm_config_set_wrap(&config, 65535);
    pwm_init(slice_r, &config, true);
    pwm_init(slice_g, &config, true);
    pwm_init(slice_b, &config, true);

    led_off();
}

void led_set_color(uint8_t r, uint8_t g, uint8_t b) {
    set_pwm_level(LED_R_PIN, slice_r, r);
    set_pwm_level(LED_G_PIN, slice_g, g);
    set_pwm_level(LED_B_PIN, slice_b, b);
    curr_r = r;
    curr_g = g;
    curr_b = b;
}

void led_off() {
    curr_r = curr_g = curr_b = 0;
    pwm_set_gpio_level(LED_R_PIN, 65535);
    pwm_set_gpio_level(LED_G_PIN, 65535);
    pwm_set_gpio_level(LED_B_PIN, 65535);
}

void led_flash_color(uint8_t r, uint8_t g, uint8_t b, uint32_t duration_ms) {
    uint8_t prev_r = curr_r, prev_g = curr_g, prev_b = curr_b;
    led_set_color(r, g, b);
    sleep_ms(duration_ms);
    led_set_color(prev_r, prev_g, prev_b);  // restore
}

// Fade smoothly from current color to new color
void led_fade_to(uint8_t target_r, uint8_t target_g, uint8_t target_b, uint32_t duration_ms, uint8_t steps) {
    uint32_t step_delay = duration_ms / steps;

    int16_t start_r = curr_r;
    int16_t start_g = curr_g;
    int16_t start_b = curr_b;

    int16_t delta_r = target_r - start_r;
    int16_t delta_g = target_g - start_g;
    int16_t delta_b = target_b - start_b;

    for (int i = 0; i <= steps; i++) {
        uint8_t r = start_r + (delta_r * i) / steps;
        uint8_t g = start_g + (delta_g * i) / steps;
        uint8_t b = start_b + (delta_b * i) / steps;
        led_set_color(r, g, b);
        sleep_ms(step_delay);
    }
}
