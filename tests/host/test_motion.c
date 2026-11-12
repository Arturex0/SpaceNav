// The tracker's step planner (firmware/tracker/motion_plan.c), simulated
// step by step exactly as stepper.c's interrupt runs it: speed and
// acceleration limits hold, moves settle without hunting or overshoot,
// a new target mid-move is followed smoothly, moving targets are tracked.

#include "motion_plan.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

typedef double (*target_fn)(double t, double *rate);

typedef struct {
    float vmax, accel, vmin;
    double t;
    int pos;
    float v;
    // results
    int steps, idle_at_end;
    float max_speed, max_accel, max_jump;
    double settle_t;
    int overshoot;
    double max_err_after;     // |target - pos| after `track_from`
} sim_t;

static void sim_init(sim_t *s, float vmax, float accel) {
    *s = (sim_t){ .vmax = vmax, .accel = accel, .vmin = fminf(sqrtf(2.0f * accel), vmax) };
}

// Runs until `t_end`. `target` may change over time (a step change = a new
// TRACKER_TARGET; the firmware re-plans on the next step, or wakes an idle
// axis at once - modelled by polling an idle axis every millisecond).
static void sim_run(sim_t *s, target_fn target, double t_end, double track_from) {
    float prev_v = 0.0f;
    double final_target = 0;
    while (s->t < t_end) {
        double rate;
        double tgt = target(s->t, &rate);
        final_target = tgt;
        float e = (float)(tgt - s->pos);
        if (s->t >= track_from && fabs(tgt - s->pos) > s->max_err_after) s->max_err_after = fabs(tgt - s->pos);
        float dt;
        float v_before = s->v;
        motion_event_t ev = motion_next(&s->v, e, (float)rate, s->vmax, s->accel, s->vmin, &dt);
        if (ev == MOTION_IDLE) {
            s->idle_at_end = 1;
            if (s->settle_t == 0) s->settle_t = s->t;
            prev_v = 0.0f;
            s->t += 0.001;
            continue;
        }
        s->settle_t = 0;
        s->idle_at_end = 0;
        s->t += dt;
        if (ev == MOTION_WAIT) {
            continue;
        }
        CHECK(dt > 0 && dt < 10, "bad dt %g", dt);
        s->pos += s->v > 0 ? 1 : -1;
        s->steps++;
        float speed = fabsf(s->v);
        if (speed > s->max_speed) s->max_speed = speed;
        // Acceleration over this step: speed change / time, ignoring a
        // change through standstill (bounded separately as a "jump").
        if (v_before != 0.0f && s->v * v_before > 0) {
            float acc = fabsf(s->v - v_before) / dt;
            if (acc > s->max_accel) s->max_accel = acc;
        } else if (v_before != 0.0f) {
            float jump = fabsf(v_before);
            if (jump > s->max_jump) s->max_jump = jump;
        }
        (void)prev_v;
        // Overshoot: past a stationary final target.
        if (rate == 0) {
            int past = (int)lround(fabs(s->pos - tgt));
            if ((s->pos - tgt) * (s->v) > 0 && past > s->overshoot) s->overshoot = past;
        }
    }
    (void)final_target;
}

static double T_A;     // parameters for the target functions
static double T_B, T_SWITCH, T_RATE;

static double fixed(double t, double *rate) { (void)t; *rate = 0; return T_A; }
static double switch_target(double t, double *rate) { *rate = 0; return t < T_SWITCH ? T_A : T_B; }
static double moving(double t, double *rate) { *rate = T_RATE; return T_A + T_RATE * t; }

// The az axis's real numbers: 56.14 steps/deg, 30 deg/s, 60 deg/s^2.
#define SPD   56.14f
#define VMAX  (30.0f * SPD)
#define ACC   (60.0f * SPD)

static void check_limits(const sim_t *s, const char *what) {
    CHECK(s->max_speed <= s->vmax * 1.001f, "%s: speed %g > vmax %g", what, s->max_speed, s->vmax);
    CHECK(s->max_accel <= s->accel * 1.06f, "%s: accel %g > %g", what, s->max_accel, s->accel);
    // Stopping happens at a step boundary, from below sqrt(2) * v_min.
    CHECK(s->max_jump <= s->vmin * 1.4143f * 1.001f, "%s: stopped from %g, more than sqrt(2) * v_min %g", what,
          s->max_jump, s->vmin);
}

static void test_point_to_point(void) {
    const float targets[] = { 561.4f, -561.4f, 0.4f, 0.6f, 1.0f, 3.0f, 10000.3f, -7.5f };
    for (unsigned i = 0; i < sizeof(targets) / sizeof(targets[0]); i++) {
        sim_t s;
        sim_init(&s, VMAX, ACC);
        T_A = targets[i];
        sim_run(&s, fixed, 30.0, 1e9);
        char what[64];
        snprintf(what, sizeof(what), "move to %.1f", targets[i]);
        check_limits(&s, what);
        CHECK(s.idle_at_end, "%s: still moving (hunting?) at the end", what);
        CHECK(fabs(s.pos - targets[i]) <= 0.5 + 1e-6, "%s: ended at %d", what, s.pos);
        CHECK(s.overshoot <= 1, "%s: overshot by %d steps", what, s.overshoot);
        // Within 10% (+ a few ms) of the ideal trapezoid/triangle time.
        double d = fabs(targets[i]);
        double t_acc = VMAX / ACC, d_acc = 0.5 * ACC * t_acc * t_acc;
        double ideal = d >= 2 * d_acc ? 2 * t_acc + (d - 2 * d_acc) / VMAX : 2 * sqrt(d / ACC);
        CHECK(s.settle_t <= ideal * 1.1 + 0.03, "%s: took %.3f s, ideal %.3f s", what, s.settle_t, ideal);
    }
}

static void test_retarget(void) {
    // Heading for +2000 at full speed; at 0.4 s the target becomes -500:
    // it must slow down at the limit, reverse and get there - no stop
    // first, no visit to +2000.
    sim_t s;
    sim_init(&s, VMAX, ACC);
    T_A = 2000; T_B = -500; T_SWITCH = 0.4;
    sim_run(&s, switch_target, 20.0, 1e9);
    check_limits(&s, "retarget backwards");
    CHECK(s.idle_at_end && s.pos == -500, "retarget: ended at %d", s.pos);
    // Retarget further along the same way: no slowdown in between.
    sim_init(&s, VMAX, ACC);
    T_A = 300; T_B = 3000; T_SWITCH = 0.25;
    sim_run(&s, switch_target, 20.0, 1e9);
    check_limits(&s, "retarget forwards");
    CHECK(s.idle_at_end && s.pos == 3000, "retarget forward: ended at %d", s.pos);
}

static void test_moving_target(void) {
    // A rocket crossing the sky at 5 deg/s, the axis starting 10 deg behind.
    sim_t s;
    sim_init(&s, VMAX, ACC);
    T_A = 10 * SPD; T_RATE = 5 * SPD;
    sim_run(&s, moving, 6.0, 2.0);
    check_limits(&s, "track 5 deg/s");
    CHECK(s.max_err_after <= 1.5, "tracking 5 deg/s: error up to %.2f steps after it caught up", s.max_err_after);
    // Very slow (0.1 deg/s, below v_min/2): steps one at a time, keeps up.
    sim_init(&s, VMAX, ACC);
    T_A = 0; T_RATE = 0.1 * SPD;
    sim_run(&s, moving, 20.0, 1.0);
    CHECK(s.max_err_after <= 1.5, "tracking 0.1 deg/s: error up to %.2f steps", s.max_err_after);
    CHECK(s.steps >= (int)(0.1 * SPD * 19), "tracking 0.1 deg/s: only %d steps", s.steps);
    // Faster than the axis can go: runs at vmax, never above.
    sim_init(&s, VMAX, ACC);
    T_A = 0; T_RATE = 2 * VMAX;
    sim_run(&s, moving, 3.0, 1e9);
    check_limits(&s, "target faster than vmax");
    CHECK(s.max_speed >= VMAX * 0.99f, "target faster than vmax: only reached %g", s.max_speed);
}

static void test_other_settings(void) {
    // Elevation numbers, a slow-accel axis and a fast one.
    const float spd[] = { 78.6f, 78.6f, 56.14f };
    const float vm[] = { 20, 2, 60 }, ac[] = { 40, 5, 400 };
    for (int i = 0; i < 3; i++) {
        sim_t s;
        sim_init(&s, vm[i] * spd[i], ac[i] * spd[i]);
        T_A = 45 * spd[i] + 0.37;
        sim_run(&s, fixed, 60.0, 1e9);
        check_limits(&s, "other settings");
        CHECK(s.idle_at_end && fabs(s.pos - T_A) <= 0.5, "other settings %d: ended at %d (target %.2f)", i, s.pos, T_A);
    }
}

int main(void) {
    test_point_to_point();
    test_retarget();
    test_moving_target();
    test_other_settings();
    if (failures) {
        printf("test_motion: %d FAILED\n", failures);
        return 1;
    }
    printf("test_motion: all passed\n");
    return 0;
}
