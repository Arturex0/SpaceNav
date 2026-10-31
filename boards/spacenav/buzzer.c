#include "buzzer.h"
#include "pico/stdlib.h"
#include "hardware/pwm.h"
#include "hardware/clocks.h"

#define BUZZER_GPIO 29

// BUZZER_RESONANT_FREQ_HZ is declared in buzzer.h, not here - it's the
// frequency buzzer_init() leaves the tone at, and status_indicator.c
// also needs to reference it directly to guarantee its beeps are always
// at the loudest setting regardless of whatever buzzer_chimes.c may have
// last detuned the tone to.

// PWM counter top - large enough to give fine duty-cycle resolution at
// audio frequencies without needing an unreasonably fast PWM clock. Kept
// fixed across all frequencies (only the clock divider changes) so the
// 50% duty level is always just BUZZER_PWM_WRAP / 2, regardless of pitch.
#define BUZZER_PWM_WRAP 2500

static uint pwm_slice;
static uint pwm_channel;

void buzzer_set_frequency(uint32_t freq_hz) {
    if (freq_hz == 0) return; // callers wanting silence should use buzzer_off(), not a 0Hz tone

    uint32_t clock_hz = clock_get_hz(clk_sys);
    float divider = (float)clock_hz / (BUZZER_PWM_WRAP * freq_hz);
    pwm_set_clkdiv(pwm_slice, divider);
}

void buzzer_init(void) {
    gpio_set_function(BUZZER_GPIO, GPIO_FUNC_PWM);

    pwm_slice   = pwm_gpio_to_slice_num(BUZZER_GPIO);
    pwm_channel = pwm_gpio_to_channel(BUZZER_GPIO);

    pwm_set_enabled(pwm_slice, false);

    pwm_set_wrap(pwm_slice, BUZZER_PWM_WRAP);
    buzzer_set_frequency(BUZZER_RESONANT_FREQ_HZ);

    // Leave the slice running continuously from here on - buzzer_on()/
    // buzzer_off() only ever change the channel level (0 vs ~50%), never
    // re-enable/disable the slice itself, which avoids any chance of a
    // glitch from repeatedly starting and stopping the PWM counter.
    pwm_set_chan_level(pwm_slice, pwm_channel, 0);
    pwm_set_enabled(pwm_slice, true);
}

void buzzer_on(void) {
    // 50% duty cycle - the standard drive condition for this class of
    // electromagnetic buzzer; a symmetric square wave maximizes energy
    // transfer into the resonant diaphragm per cycle.
    pwm_set_chan_level(pwm_slice, pwm_channel, BUZZER_PWM_WRAP / 2);
}

void buzzer_off(void) {
    pwm_set_chan_level(pwm_slice, pwm_channel, 0);
}
