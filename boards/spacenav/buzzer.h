#ifndef BUZZER_H
#define BUZZER_H

#include <stdint.h>

// Confirmed from the CMT-4023S-SMT-TR datasheet's "Resonant Frequency"
// spec - exposed here (not just inside buzzer.c) so any caller wanting
// the loudest possible output (e.g. status_indicator.c, after
// buzzer_chimes.c may have left the tone detuned to some other note) can
// explicitly re-assert it with buzzer_set_frequency(BUZZER_RESONANT_FREQ_HZ)
// before turning the buzzer on, rather than trusting whatever frequency
// happened to be set last.
#define BUZZER_RESONANT_FREQ_HZ 4000

// Drives a CMT-4023S-SMT-TR electromagnetic buzzer through an MMBT3904
// NPN transistor switch: GPIO -> base resistor -> base; the collector
// switches the buzzer's low side; a flyback diode across the coil
// absorbs the turn-off voltage spike from that inductive load. Unlike a
// self-oscillating piezo buzzer, this part has no internal driver - it
// only produces real output when actively driven with a square wave at
// (or very near) its rated resonant frequency, which is exactly what
// this module's PWM output provides.
//
// buzzer_on()/buzzer_off() are plain register writes - non-blocking,
// safe to call from a tick-driven state machine (e.g. status_indicator.c)
// the same way led_set_color()/led_off() already are.
//
// buzzer_init() leaves the tone at BUZZER_RESONANT_FREQ_HZ, which is all
// the status indicator's beep patterns need. buzzer_set_frequency() only
// exists for buzzer_chimes.c's note sequencer, which genuinely needs to
// change pitch per note - most such notes will be well off this
// transducer's resonant peak and sound noticeably quieter than the
// indicator's beeps as a result; that's a property of the hardware, not
// something the driver can compensate for.
void buzzer_init(void);
void buzzer_on(void);
void buzzer_off(void);
void buzzer_set_frequency(uint32_t freq_hz);

#endif
