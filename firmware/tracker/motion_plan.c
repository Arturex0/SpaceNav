#include "motion_plan.h"

#include <math.h>

static inline float clampf(float x, float lo, float hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

motion_event_t motion_next(float *v_io, float e, float rate, float vmax, float accel, float vmin, float *dt) {
    float vdes = rate + copysignf(sqrtf(2.0f * accel * fabsf(e)), e);
    vdes = clampf(vdes, -vmax, vmax);
    // Move if the target is more than half a step away, or itself moving
    // fast enough to need continuous steps. (Not "if v_des is non-zero": the
    // braking term alone would keep stepping back and forth across a target
    // between two steps. Strictly more than half: a target exactly between
    // two steps would otherwise pull both ways.)
    bool want_move = fabsf(e) > 0.5f || fabsf(rate) >= 0.5f * vmin;

    float v = *v_io;
    float vn = 0.0f;
    if (v != 0.0f) {
        // Over one step at acceleration A, v^2 changes by at most 2A: the
        // reachable speeds for the next step.
        float s = fabsf(v);
        float lo = sqrtf(fmaxf(s * s - 2.0f * accel, 0.0f));
        float hi = fminf(sqrtf(s * s + 2.0f * accel), vmax);
        if (hi < lo) {
            hi = lo;                                   // above a lowered speed limit: shed it at A
        }
        float mag = vdes * v > 0.0f ? clampf(fabsf(vdes), lo, hi) : lo;
        if (mag < vmin) {
            if (want_move && vdes * v > 0.0f) {
                mag = vmin;                            // creep the last bit at the slowest speed
            } else {
                v = 0.0f;                              // stops here; may restart the other way
            }
        }
        vn = copysignf(mag, v);
    }
    if (v == 0.0f) {
        if (!want_move) {
            *v_io = 0.0f;
            if (rate == 0.0f) {
                return MOTION_IDLE;
            }
            // A slowly moving target: look again about when it has moved
            // half a step (within 1-50 ms).
            *dt = clampf(0.5f / fabsf(rate), 0.001f, 0.05f);
            return MOTION_WAIT;
        }
        vn = copysignf(vmin, vdes != 0.0f ? vdes : e);
        *dt = 2.0f / vmin;                             // = sqrt(2/A): one step from rest
    } else {
        *dt = 2.0f / (fabsf(v) + fabsf(vn));           // one step with the speed changing linearly
    }
    *v_io = vn;
    return MOTION_STEP;
}
