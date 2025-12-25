#include "buzzer.h"
#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "hardware/clocks.h"

#define BUZZER_GPIO 29
#define DEFAULT_FREQ 4000   // 4 kHz

static uint pwm_slice;
static uint pwm_channel;
static uint32_t wrap_value = 0;

// ----------------------------------------------------

static void pwm_set_frequency(uint32_t freq_hz)
{
    uint32_t clock_hz = clock_get_hz(clk_sys);  // <-- now works

    // Choose a wrap (resolution)
    wrap_value = 2500;  // good resolution for audio

    float divider = (float)clock_hz / (wrap_value * freq_hz);

    pwm_set_clkdiv(pwm_slice, divider);
    pwm_set_wrap(pwm_slice, wrap_value);
}

// ----------------------------------------------------

void buzzer_init(void)
{
    gpio_set_function(BUZZER_GPIO, GPIO_FUNC_PWM);

    pwm_slice = pwm_gpio_to_slice_num(BUZZER_GPIO);
    pwm_channel = pwm_gpio_to_channel(BUZZER_GPIO);

    // Disable PWM properly
    pwm_set_enabled(pwm_slice, false);

    pwm_set_frequency(DEFAULT_FREQ);

    // start with buzzer off
    pwm_set_chan_level(pwm_slice, pwm_channel, 0);

    // enable PWM
    pwm_set_enabled(pwm_slice, true);
}

// ----------------------------------------------------

void buzzer_on(void)
{
    pwm_set_chan_level(pwm_slice, pwm_channel, wrap_value / 2);
}

// ----------------------------------------------------

void buzzer_off(void)
{
    pwm_set_chan_level(pwm_slice, pwm_channel, 0);
}

// ----------------------------------------------------

void buzzer_set_frequency(uint32_t freq_hz)
{
    pwm_set_frequency(freq_hz);

    // maintain duty if buzzer is currently on
    // (if level > 0, assume ON)
    // just set 50% duty again
    pwm_set_chan_level(pwm_slice, pwm_channel, wrap_value / 2);
}

// ----------------------------------------------------

void buzzer_set_volume(uint8_t percent)
{
    if (percent > 100) percent = 100;

    uint32_t level = (wrap_value * percent) / 100;
    pwm_set_chan_level(pwm_slice, pwm_channel, level);
}
