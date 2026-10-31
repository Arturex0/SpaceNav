#ifndef STATUS_INDICATOR_H
#define STATUS_INDICATOR_H

#include <stdbool.h>

// Non-blocking fault indicator, driven entirely through led_set_color()/
// led_off() - never the blocking led_flash_color()/led_fade_to() helpers,
// since this needs to be polled frequently from the main loop without
// ever stalling it.
//
// Call status_indicator_init() once at boot, after led_init() and
// health_init(). Call status_indicator_tick() as often as convenient from
// the main loop - it's cheap to call very frequently (every pass through
// an unthrottled loop is fine): it just compares time_us_64() against an
// internally tracked "next change due" timestamp and returns immediately
// on most calls.
//
// Behavior:
//  - Nominal (no faults set): a gentle green heartbeat pulse every ~2s,
//    so the device visibly looks alive even when there's nothing to warn
//    about - not just solid-on-and-easy-to-mistake-for-off.
//  - One or more faults active: cycles through each active fault in turn,
//    rendering it as a fixed number of pulses (identifies *which*
//    subsystem) in red for critical or orange for advisory (identifies
//    *how bad*), separated by a longer pause before moving to the next
//    fault in the cycle.
//  - Transitioning from any fault back to none: one brief green flash,
//    so "all clear" is a distinct, positive event rather than the
//    pattern just trailing off into silence.
//
// The buzzer (when enabled) is fully synchronized with the LED - on for
// exactly the same pulses, off for exactly the same gaps - except during
// the nominal heartbeat, which stays visual-only on purpose: beeping
// every ~2s forever during normal operation would just be alarm fatigue
// for no reason. Every beep always plays at BUZZER_RESONANT_FREQ_HZ
// (the loudest setting this transducer has), regardless of whatever
// buzzer_chimes.c may have last left the tone detuned to.
void status_indicator_init(void);
void status_indicator_tick(void);

// Master on/off - when disabled, the LED and buzzer are both held off
// and tick() does nothing until re-enabled. Does not affect health.c's
// fault state at all, only whether it's currently being displayed.
void status_indicator_set_enabled(bool enabled);

// Buzzer-only mute - the LED keeps working exactly as before. Takes
// effect immediately: muting mid-beep silences it right away rather
// than waiting for the current pulse to finish.
void status_indicator_set_buzzer_enabled(bool enabled);

#endif
