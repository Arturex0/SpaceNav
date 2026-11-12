#ifndef MOTION_PLAN_H
#define MOTION_PLAN_H

#include <stdbool.h>

// The step-by-step motion planner (stepper.c runs it in its interrupt).
// Pure arithmetic, no hardware: tests/host/test_motion.c simulates it.
//
// Called after every step. `e` is target - position (steps), `rate` the
// target's own speed (steps/s), `*v` the speed of the step just made
// (signed steps/s, 0 = at rest). Picks the speed for the next step:
//
//   v_des = rate + sign(e) * sqrt(2 * A * |e|)        clamped to +-vmax
//
// sqrt(2*A*|e|) is the fastest speed from which the axis can still stop
// within |e| steps, so following v_des brakes in time; the target's rate is
// added so a moving target is followed at its speed rather than chased.
// The speed moves toward v_des as fast as the acceleration limit allows:
// over one step v^2 changes by at most 2A, and the step is timed so the
// speed changes linearly across it. From rest the first step takes
// sqrt(2/A) and reaches v_min = sqrt(2*A); stopping and reversing happen at
// a step boundary from no more than sqrt(2) * v_min, then restart from rest.
//
// MOTION_STEP: *v is the next step's speed (its sign is the direction) and
// *dt the time until that step, in seconds.
// MOTION_WAIT: no step yet, but the target is moving: plan again after *dt.
// MOTION_IDLE: at the target, which is standing still (*v = 0).
typedef enum { MOTION_IDLE, MOTION_STEP, MOTION_WAIT } motion_event_t;

motion_event_t motion_next(float *v, float e, float rate, float vmax, float accel, float vmin, float *dt);

#endif
