#ifndef STEPPER_H
#define STEPPER_H

#include <stdbool.h>
#include <stdint.h>

// Two-axis step generator. Each axis has its own hardware timer alarm whose
// interrupt emits a step and schedules the next one, so both axes move at
// the same time, independently, with ~1 us timing - nothing here blocks.
//
// Motion is planned online, one step at a time, toward a target that may
// itself be moving (position + rate). Every step re-plans from the current
// position and speed: speed rises and falls at no more than the
// acceleration limit, never exceeds the speed limit, and the axis brakes
// so as to arrive (at the target's own speed, for a moving target) rather
// than overshoot. A new target therefore takes effect on the next step,
// smoothly - no stop, no detour via the old target.
//
// Units: steps, steps/s, steps/s^2. The tracker layer converts from degrees.
// Call everything from core0's thread context, never from an interrupt.

#define STEPPER_AZ 0
#define STEPPER_EL 1
#define STEPPER_AXES 2

// Hard ceiling on the step rate, whatever the configuration asks for.
#define STEPPER_MAX_RATE 40000.0f

void stepper_init(void);

// Pins of an axis. Step/dir outputs start low.
void stepper_attach(int axis, unsigned step_pin, unsigned dir_pin);

// Speed and acceleration limits; may change while moving (speed beyond a
// lowered limit is shed at the acceleration limit).
void stepper_set_limits(int axis, float max_speed, float accel);
void stepper_set_invert(int axis, bool invert);

// Position limits applied to the target (and so to the motion). lo > hi
// turns them off.
void stepper_set_bounds(int axis, float lo, float hi);

// The target: `pos` now, moving at `rate` from now on (0 = stationary).
void stepper_set_target(int axis, float pos, float rate);

// Decelerate to a stop at the acceleration limit.
void stepper_soft_stop(int axis);
// Stop at once (losing no position - steps already made are counted).
void stepper_hard_stop(int axis);

// Redefines the current position (the axis must be stopped; a moving axis
// is hard-stopped first). The target becomes the new position.
void stepper_set_position(int axis, int32_t steps);

int32_t stepper_position(int axis);
float   stepper_speed(int axis);          // signed, steps/s
float   stepper_target(int axis);         // where it's heading right now
float   stepper_target_rate(int axis);
bool    stepper_moving(int axis);

#endif
