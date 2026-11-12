#include "stepper.h"
#include "motion_plan.h"

#include <math.h>

#include "hardware/gpio.h"
#include "hardware/irq.h"
#include "hardware/sync.h"
#include "hardware/timer.h"
#include "pico/time.h"

// How it works, per axis:
//
// The alarm interrupt fires at the moment a step is due. It pulses STEP,
// counts the step, then plans the next one. Planning looks at where the
// target is (extrapolated to this instant if it's moving) and picks the
// speed the axis should have:
//
//   v_des = target_rate + sign(e) * sqrt(2 * A * |e|)      e = target - position
//
// clamped to the speed limit. sqrt(2*A*|e|) is the fastest speed from which
// the axis can still stop in |e| steps, so following v_des brakes exactly
// in time; the target's own rate is added so a moving target is followed
// at its speed instead of being chased in bursts. The actual speed moves
// toward v_des by at most A * dt per step (dt = time to the next step),
// which bounds the acceleration. The step after that is scheduled at
// dt = 2 / (|v| + |v_next|), the time to cover one step while the speed
// changes linearly from v to v_next.
//
// From standstill the first step comes after sqrt(2/A) - the time to move
// one step from rest at acceleration A - and the axis is then at
// v_min = sqrt(2*A). Reversing goes through standstill the same way.
// Step times are kept with sub-microsecond fractions so the rate doesn't
// drift; the timer itself has 1 us resolution.

#define PULSE_CYCLES 150      // STEP high time, ~1.2 us at 125 MHz (TMC2209 needs > 0.1 us)

typedef struct {
    unsigned step_pin, dir_pin, alarm;
    bool attached;
    bool invert;

    // Owned by the interrupt (main context touches them with IRQs off).
    volatile int32_t pos;
    float v;                  // steps/s, signed
    int8_t dir;               // direction of the scheduled step
    bool step_due;
    volatile bool active;     // an alarm is armed
    uint64_t next_us;         // when the next interrupt is due...
    float next_frac;          // ...plus this fraction of a microsecond

    // Parameters.
    float vmax, accel, vmin;
    float tgt_pos, tgt_rate;
    uint64_t tgt_time_us;
    bool bounded;
    float lo, hi;
} axis_t;

static axis_t axes[STEPPER_AXES];

static inline float clampf(float x, float lo, float hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

// The target at time t, and its rate (0 where a bound has stopped it).
static float target_at(const axis_t *a, uint64_t t, float *rate) {
    float r = a->tgt_rate;
    float p = a->tgt_pos;
    if (r != 0.0f) {
        p += r * (float)(int64_t)(t - a->tgt_time_us) * 1e-6f;
    }
    if (a->bounded) {
        if (p <= a->lo) { p = a->lo; r = 0.0f; }
        else if (p >= a->hi) { p = a->hi; r = 0.0f; }
    }
    *rate = r;
    return p;
}

// Plans the next step at time t (normally the time of the step just made).
// Returns false if the axis is done (standing at its target).
static bool plan(axis_t *a, uint64_t t) {
    float rate;
    float e = target_at(a, t, &rate) - (float)a->pos;
    float dt;
    motion_event_t ev = motion_next(&a->v, e, rate, a->vmax, a->accel, a->vmin, &dt);
    if (ev == MOTION_IDLE) {
        return false;
    }
    if (ev == MOTION_STEP) {
        int8_t d = a->v > 0.0f ? 1 : -1;
        if (d != a->dir) {
            a->dir = d;
            gpio_put(a->dir_pin, (d > 0) != a->invert);   // a whole step interval before the pulse
        }
        a->step_due = true;
    }
    float total = a->next_frac + dt * 1e6f;
    uint32_t whole = (uint32_t)total;
    a->next_frac = total - (float)whole;
    a->next_us += whole;
    return true;
}

static void axis_irq(axis_t *a) {
    for (;;) {
        if (a->step_due) {
            gpio_put(a->step_pin, 1);
            busy_wait_at_least_cycles(PULSE_CYCLES);
            gpio_put(a->step_pin, 0);
            a->pos += a->dir;
            a->step_due = false;
        }
        if (!plan(a, a->next_us)) {
            a->active = false;
            return;
        }
        // true = that time has already passed (we're late): do it now.
        if (!hardware_alarm_set_target(a->alarm, from_us_since_boot(a->next_us))) {
            return;
        }
    }
}

static void alarm_cb(uint alarm_num) {
    for (int i = 0; i < STEPPER_AXES; i++) {
        if (axes[i].attached && axes[i].alarm == alarm_num) {
            axis_irq(&axes[i]);
        }
    }
}

void stepper_init(void) {
    for (int i = 0; i < STEPPER_AXES; i++) {
        axis_t *a = &axes[i];
        a->alarm = (unsigned)i;              // alarms 0 and 1; pico_time uses alarm 3
        a->vmax = 1000.0f;
        a->accel = 1000.0f;
        a->vmin = sqrtf(2.0f * a->accel);
        a->dir = 1;
        a->lo = 1.0f;
        a->hi = -1.0f;
    }
}

void stepper_attach(int axis, unsigned step_pin, unsigned dir_pin) {
    axis_t *a = &axes[axis];
    a->step_pin = step_pin;
    a->dir_pin = dir_pin;
    gpio_init(step_pin);
    gpio_set_dir(step_pin, GPIO_OUT);
    gpio_put(step_pin, 0);
    gpio_init(dir_pin);
    gpio_set_dir(dir_pin, GPIO_OUT);
    gpio_put(dir_pin, !a->invert);
    a->dir = 1;
    hardware_alarm_claim(a->alarm);
    hardware_alarm_set_callback(a->alarm, alarm_cb);     // on this core (core0)
    irq_set_priority(TIMER_IRQ_0 + a->alarm, PICO_HIGHEST_IRQ_PRIORITY);
    a->attached = true;
}

// Arms an idle axis so its interrupt re-plans right away. IRQs must be off.
static void kick(axis_t *a) {
    if (a->active || !a->attached) {
        return;
    }
    a->active = true;
    a->step_due = false;
    a->next_us = time_us_64();
    a->next_frac = 0.0f;
    hardware_alarm_force_irq(a->alarm);
}

void stepper_set_limits(int axis, float max_speed, float accel) {
    axis_t *a = &axes[axis];
    max_speed = clampf(max_speed, 1.0f, STEPPER_MAX_RATE);
    accel = clampf(accel, 1.0f, 1e7f);
    uint32_t s = save_and_disable_interrupts();
    a->vmax = max_speed;
    a->accel = accel;
    a->vmin = fminf(sqrtf(2.0f * accel), max_speed);
    kick(a);
    restore_interrupts(s);
}

void stepper_set_invert(int axis, bool invert) {
    axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    a->invert = invert;
    gpio_put(a->dir_pin, (a->dir > 0) != invert);
    restore_interrupts(s);
}

void stepper_set_bounds(int axis, float lo, float hi) {
    axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    a->bounded = lo <= hi;
    a->lo = lo;
    a->hi = hi;
    kick(a);
    restore_interrupts(s);
}

void stepper_set_target(int axis, float pos, float rate) {
    axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    a->tgt_pos = pos;
    a->tgt_rate = clampf(rate, -STEPPER_MAX_RATE, STEPPER_MAX_RATE);
    a->tgt_time_us = time_us_64();
    kick(a);
    restore_interrupts(s);
}

void stepper_soft_stop(int axis) {
    axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    // Where it would come to rest decelerating at the limit from now.
    float v = a->v;
    float stop_dist = v * v / (2.0f * a->accel);
    a->tgt_pos = (float)a->pos + copysignf(stop_dist, v);
    a->tgt_rate = 0.0f;
    a->tgt_time_us = time_us_64();
    kick(a);
    restore_interrupts(s);
}

void stepper_hard_stop(int axis) {
    axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    hardware_alarm_cancel(a->alarm);
    a->active = false;
    a->step_due = false;
    a->v = 0.0f;
    a->tgt_pos = (float)a->pos;
    a->tgt_rate = 0.0f;
    a->tgt_time_us = time_us_64();
    restore_interrupts(s);
}

void stepper_set_position(int axis, int32_t steps) {
    stepper_hard_stop(axis);
    axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    a->pos = steps;
    a->tgt_pos = (float)steps;
    restore_interrupts(s);
}

int32_t stepper_position(int axis) {
    return axes[axis].pos;
}

float stepper_speed(int axis) {
    const axis_t *a = &axes[axis];
    return a->active ? a->v : 0.0f;
}

float stepper_target(int axis) {
    const axis_t *a = &axes[axis];
    uint32_t s = save_and_disable_interrupts();
    float r;
    float p = target_at(a, time_us_64(), &r);
    restore_interrupts(s);
    return p;
}

float stepper_target_rate(int axis) {
    return axes[axis].tgt_rate;
}

bool stepper_moving(int axis) {
    return axes[axis].active;
}
