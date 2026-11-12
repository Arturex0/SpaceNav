#include "tracker.h"
#include "tracker_board.h"
#include "stepper.h"
#include "tmc2209.h"

#include "device_link.h"
#include "cdc_device.h"
#include "crc32.h"

#include "pico/stdlib.h"
#include "pico/flash.h"
#include "hardware/flash.h"

#include <math.h>
#include <string.h>

#define CFG_FLASH_OFFSET   (PICO_FLASH_SIZE_BYTES - FLASH_SECTOR_SIZE)
#define CFG_MAGIC          0x544B4346u    // "TKCF"
#define CFG_VERSION        2              // 2: pin assignments added
#define CFG_WRITE_TIMEOUT_MS 200

#define STATUS_INTERVAL_US (50 * 1000ULL)      // TRACKER_STATUS at 20 Hz
#define DRIVER_POLL_US     (1000 * 1000ULL)
#define NO_UART            255
#define MAX_SPEED_MDEG     720000u             // 720 deg/s
#define TMC_FCLK           12e6f

typedef struct {
    uint32_t magic;
    uint16_t version;
    uint16_t length;
    dl_tracker_config_t cfg;
    uint32_t crc;
} cfg_record_t;

_Static_assert(sizeof(cfg_record_t) <= FLASH_PAGE_SIZE, "tracker config must fit one flash page");

typedef enum { H_IDLE, H_SEEK, H_BACKOFF, H_SLOW } home_state_t;

static dl_tracker_config_t cfg;
static float spd[STEPPER_AXES];               // steps per degree
static bool homed[STEPPER_AXES];
static bool enabled;
static uint8_t fault = DL_TRACKER_FAULT_NONE;
static bool driver_ok[STEPPER_AXES], overtemp[STEPPER_AXES];
static bool uart_echo;
static bool rate_active[STEPPER_AXES];
static uint64_t target_set_us[STEPPER_AXES];
static uint64_t next_status_us, next_poll_us;

static home_state_t hstate = H_IDLE;
static int32_t home_from;
static int switch_count;

// ---------------------------------------------------------------- config

static void set_defaults(dl_tracker_config_t *c) {
    memset(c, 0, sizeof(*c));
    c->az_motor_steps = 200;  c->az_microsteps = 16;  c->az_gear_num = 120;  c->az_gear_den = 19;
    c->az_max_speed = 30000;  c->az_accel = 60000;    c->az_run_ma = 1000;   c->az_hold_ma = 400;
    // Azimuth turns forever (slip ring): no limits. Positive = clockwise from above.
    c->az_min = -3600000;     c->az_max = 3600000;    c->az_limits = 0;      c->az_invert = 1;
    c->el_motor_steps = 200;  c->el_microsteps = 16;  c->el_gear_num = 168;  c->el_gear_den = 19;
    c->el_max_speed = 20000;  c->el_accel = 40000;    c->el_run_ma = 1000;   c->el_hold_ma = 400;
    // Elevation is the mount's tilt: 0 = straight up, -90 / +90 = the two
    // horizons, the home switch at -90.
    c->el_min = -90000;       c->el_max = 90000;      c->el_limits = 1;
    c->home_dir = -1;
    c->home_speed = 8000;
    c->home_slow_speed = 1500;
    c->home_backoff = 3000;
    c->home_travel = 200000;
    c->home_position = -90000;
    c->switch_active_low = 1;
    c->stealth_max_speed = 0;
    c->target_timeout_ms = 1000;
    c->uart_tx_pin = TRK_UART_PIN_A;
    c->uart_rx_pin = TRK_UART_PIN_B;
    c->az_uart_addr = TRK_DEFAULT_AZ_UART_ADDR;
    c->el_uart_addr = TRK_DEFAULT_EL_UART_ADDR;
    c->rsense_mohm = 110;
    c->az_step_pin = TRK_DEFAULT_AZ_STEP_PIN;
    c->az_dir_pin = TRK_DEFAULT_AZ_DIR_PIN;
    c->az_en_pin = TRK_DEFAULT_AZ_EN_PIN;
    c->el_step_pin = TRK_DEFAULT_EL_STEP_PIN;
    c->el_dir_pin = TRK_DEFAULT_EL_DIR_PIN;
    c->el_en_pin = TRK_DEFAULT_EL_EN_PIN;
    c->el_switch_pin = TRK_DEFAULT_EL_SWITCH_PIN;
}

// The pins in use, at boot (pin changes only take effect after a restart).
static uint8_t pin_az_step, pin_az_dir, pin_az_en, pin_el_step, pin_el_dir, pin_el_en, pin_switch;

// All seven motion pins and the UART pins are valid GPIOs, and no pin has
// two jobs (the UART tx and rx may share one wire).
static bool pins_valid(const dl_tracker_config_t *c) {
    const uint8_t p[9] = { c->az_step_pin, c->az_dir_pin, c->az_en_pin, c->el_step_pin, c->el_dir_pin,
                           c->el_en_pin, c->el_switch_pin, c->uart_tx_pin, c->uart_rx_pin };
    for (int i = 0; i < 9; i++) {
        if (p[i] > 28 || (p[i] >= 23 && p[i] <= 25)) {   // 23-25: the Pico's own power/LED pins
            return false;
        }
        for (int j = i + 1; j < 9; j++) {
            if (p[i] == p[j] && !(i == 7 && j == 8)) {
                return false;
            }
        }
    }
    return true;
}

static float steps_per_degree(uint16_t motor_steps, uint16_t microsteps, uint16_t num, uint16_t den) {
    return (float)motor_steps * microsteps * num / ((float)den * 360.0f);
}

static bool axis_valid(uint16_t ms, uint16_t us, uint16_t num, uint16_t den, uint32_t vmax, uint32_t acc,
                       uint16_t run, uint16_t hold, int32_t lo, int32_t hi) {
    if (ms < 1 || ms > 1000 || tmc_mres(us) < 0 || num == 0 || den == 0) return false;
    if (vmax == 0 || vmax > MAX_SPEED_MDEG || acc == 0 || acc > 100u * MAX_SPEED_MDEG) return false;
    if (run > 2000 || hold > run || lo >= hi) return false;
    return vmax / 1000.0f * steps_per_degree(ms, us, num, den) <= STEPPER_MAX_RATE;
}

static bool config_valid(const dl_tracker_config_t *c) {
    return axis_valid(c->az_motor_steps, c->az_microsteps, c->az_gear_num, c->az_gear_den, c->az_max_speed,
                      c->az_accel, c->az_run_ma, c->az_hold_ma, c->az_min, c->az_max) &&
           axis_valid(c->el_motor_steps, c->el_microsteps, c->el_gear_num, c->el_gear_den, c->el_max_speed,
                      c->el_accel, c->el_run_ma, c->el_hold_ma, c->el_min, c->el_max) &&
           (c->home_dir == 1 || c->home_dir == -1) &&
           c->home_speed > 0 && c->home_speed <= c->el_max_speed &&
           c->home_slow_speed > 0 && c->home_slow_speed <= c->home_speed &&
           c->home_backoff > 0 && c->home_travel > c->home_backoff &&
           pins_valid(c) &&
           (c->az_uart_addr <= 3 || c->az_uart_addr == NO_UART) &&
           (c->el_uart_addr <= 3 || c->el_uart_addr == NO_UART) &&
           c->rsense_mohm >= 50 && c->rsense_mohm <= 1000;
}

static bool load(dl_tracker_config_t *out) {
    cfg_record_t r;
    memcpy(&r, (const void *)(XIP_BASE + CFG_FLASH_OFFSET), sizeof(r));
    if (r.magic != CFG_MAGIC || r.version != CFG_VERSION || r.length != sizeof(dl_tracker_config_t)) {
        return false;
    }
    if (crc32_ieee((const uint8_t *)&r, offsetof(cfg_record_t, crc)) != r.crc || !config_valid(&r.cfg)) {
        return false;
    }
    *out = r.cfg;
    return true;
}

static void write_page(void *param) {
    flash_range_erase(CFG_FLASH_OFFSET, FLASH_SECTOR_SIZE);
    flash_range_program(CFG_FLASH_OFFSET, (const uint8_t *)param, FLASH_PAGE_SIZE);
}

static bool store(const dl_tracker_config_t *c) {
    static uint8_t page[FLASH_PAGE_SIZE];
    memset(page, 0xFF, sizeof(page));
    cfg_record_t r;
    memset(&r, 0, sizeof(r));
    r.magic = CFG_MAGIC;
    r.version = CFG_VERSION;
    r.length = sizeof(dl_tracker_config_t);
    r.cfg = *c;
    r.crc = crc32_ieee((const uint8_t *)&r, offsetof(cfg_record_t, crc));
    memcpy(page, &r, sizeof(r));
    if (flash_safe_execute(write_page, page, CFG_WRITE_TIMEOUT_MS) != PICO_OK) {
        return false;
    }
    return memcmp((const void *)(XIP_BASE + CFG_FLASH_OFFSET), page, sizeof(r)) == 0;
}

// ---------------------------------------------------------------- axes

static uint32_t axis_max_speed(int a) { return a == STEPPER_AZ ? cfg.az_max_speed : cfg.el_max_speed; }
static uint32_t axis_accel(int a)     { return a == STEPPER_AZ ? cfg.az_accel : cfg.el_accel; }
static bool axis_limits(int a)        { return a == STEPPER_AZ ? cfg.az_limits : cfg.el_limits; }
static int32_t axis_min(int a)        { return a == STEPPER_AZ ? cfg.az_min : cfg.el_min; }
static int32_t axis_max(int a)        { return a == STEPPER_AZ ? cfg.az_max : cfg.el_max; }
static uint8_t axis_addr(int a)       { return a == STEPPER_AZ ? cfg.az_uart_addr : cfg.el_uart_addr; }
static uint16_t axis_microsteps(int a) { return a == STEPPER_AZ ? cfg.az_microsteps : cfg.el_microsteps; }

static void set_speed(int a, uint32_t mdeg_s) {
    stepper_set_limits(a, mdeg_s / 1000.0f * spd[a], axis_accel(a) / 1000.0f * spd[a]);
}

static void apply_bounds(int a) {
    if (axis_limits(a) && homed[a] && hstate == H_IDLE) {
        stepper_set_bounds(a, axis_min(a) / 1000.0f * spd[a], axis_max(a) / 1000.0f * spd[a]);
    } else {
        stepper_set_bounds(a, 1.0f, -1.0f);
    }
}

static float position_deg(int a) { return stepper_position(a) / spd[a]; }

static void apply_motion_config(void) {
    float old[STEPPER_AXES] = { spd[0], spd[1] };
    spd[STEPPER_AZ] = steps_per_degree(cfg.az_motor_steps, cfg.az_microsteps, cfg.az_gear_num, cfg.az_gear_den);
    spd[STEPPER_EL] = steps_per_degree(cfg.el_motor_steps, cfg.el_microsteps, cfg.el_gear_num, cfg.el_gear_den);
    for (int a = 0; a < STEPPER_AXES; a++) {
        if (old[a] > 0.0f && old[a] != spd[a]) {
            // Keep the angle when the steps-per-degree changes (only done while stopped).
            stepper_set_position(a, (int32_t)lroundf(stepper_position(a) / old[a] * spd[a]));
        }
        set_speed(a, axis_max_speed(a));
        apply_bounds(a);
    }
    stepper_set_invert(STEPPER_AZ, cfg.az_invert);
    stepper_set_invert(STEPPER_EL, cfg.el_invert);
}

// ---------------------------------------------------------------- drivers

static void set_enabled(bool on) {
    enabled = on;
    gpio_put(pin_az_en, !on);
    gpio_put(pin_el_en, !on);
    if (!on) {
        stepper_hard_stop(STEPPER_AZ);
        stepper_hard_stop(STEPPER_EL);
        hstate = H_IDLE;
        // Unpowered, an axis can be turned by hand (or sag): its angle is no longer known.
        homed[STEPPER_AZ] = homed[STEPPER_EL] = false;
        apply_bounds(STEPPER_AZ);
        apply_bounds(STEPPER_EL);
        rate_active[0] = rate_active[1] = false;
    }
}

static uint32_t tpwmthrs_for(int a) {
    if (cfg.stealth_max_speed == 0) {
        return 0;
    }
    float f_step = cfg.stealth_max_speed / 1000.0f * spd[a];
    float tstep = TMC_FCLK / (f_step * (256.0f / axis_microsteps(a)));
    return tstep > 0xFFFFF ? 0xFFFFF : (uint32_t)tstep;
}

static void configure_drivers(void) {
    for (int a = 0; a < STEPPER_AXES; a++) {
        uint8_t addr = axis_addr(a);
        if (addr == NO_UART) {
            driver_ok[a] = false;
            continue;
        }
        if (a == STEPPER_EL && addr == axis_addr(STEPPER_AZ)) {
            driver_ok[a] = driver_ok[STEPPER_AZ];     // one address for both: already done
            continue;
        }
        tmc_settings_t s = {
            .run_ma = a == STEPPER_AZ ? cfg.az_run_ma : cfg.el_run_ma,
            .hold_ma = a == STEPPER_AZ ? cfg.az_hold_ma : cfg.el_hold_ma,
            .microsteps = axis_microsteps(a),
            .rsense_mohm = cfg.rsense_mohm,
            .tpwmthrs = tpwmthrs_for(a),
        };
        driver_ok[a] = tmc_configure(addr, &s);
    }
}

static void poll_drivers(void) {
    for (int a = 0; a < STEPPER_AXES; a++) {
        uint8_t addr = axis_addr(a);
        if (addr == NO_UART || (a == STEPPER_EL && addr == axis_addr(STEPPER_AZ))) {
            if (a == STEPPER_EL && addr != NO_UART) {
                driver_ok[a] = driver_ok[STEPPER_AZ];
                overtemp[a] = overtemp[STEPPER_AZ];
            }
            continue;
        }
        uint32_t drv, gstat;
        if (!tmc_read(addr, TMC_REG_DRV_STATUS, &drv) || !tmc_read(addr, TMC_REG_GSTAT, &gstat)) {
            driver_ok[a] = false;
            continue;
        }
        overtemp[a] = drv & TMC_DRV_OTPW;
        if (drv & (TMC_DRV_OT | TMC_DRV_SHORT)) {
            cdc_printf("Tracker: %s driver fault, DRV_STATUS 0x%08lx - drivers off\n",
                       a == STEPPER_AZ ? "azimuth" : "elevation", (unsigned long)drv);
            fault = DL_TRACKER_FAULT_DRIVER_ERROR;
            set_enabled(false);
        }
        if (gstat & TMC_GSTAT_RESET || !driver_ok[a]) {
            // The driver lost its settings (motor power was off) or wasn't configured yet.
            configure_drivers();
            return;
        }
    }
}

// Tries both pin orders and all four addresses. Applies what it finds.
static uint8_t probe(uint8_t *tx, uint8_t *rx, bool *echo) {
    const uint8_t orders[3][2] = { { TRK_UART_PIN_A, TRK_UART_PIN_B }, { TRK_UART_PIN_B, TRK_UART_PIN_A },
                                   { cfg.uart_tx_pin, cfg.uart_rx_pin } };
    for (int o = 0; o < 3; o++) {
        tmc_uart_init(orders[o][0], orders[o][1]);
        uint8_t mask = 0;
        bool heard = false;
        for (uint8_t addr = 0; addr < 4; addr++) {
            uint32_t ioin;
            if (tmc_read(addr, TMC_REG_IOIN, &ioin) && (ioin >> 24) == TMC_VERSION) {
                mask |= 1u << addr;
            }
            heard |= tmc_heard_echo();
        }
        if (mask) {
            *tx = orders[o][0];
            *rx = orders[o][1];
            *echo = heard;
            return mask;
        }
    }
    tmc_uart_init(cfg.uart_tx_pin, cfg.uart_rx_pin);
    *tx = cfg.uart_tx_pin;
    *rx = cfg.uart_rx_pin;
    *echo = false;
    return 0;
}

static uint8_t probe_and_apply(uint8_t *tx, uint8_t *rx, bool *echo) {
    uint8_t mask = probe(tx, rx, echo);
    if (mask) {
        cfg.uart_tx_pin = *tx;
        cfg.uart_rx_pin = *rx;
        uart_echo = *echo;
        int first = -1, second = -1;
        for (int i = 0; i < 4; i++) {
            if (mask & (1u << i)) {
                if (first < 0) first = i; else if (second < 0) second = i;
            }
        }
        bool configured_found = cfg.az_uart_addr <= 3 && cfg.el_uart_addr <= 3 &&
                                (mask & (1u << cfg.az_uart_addr)) && (mask & (1u << cfg.el_uart_addr));
        if (!configured_found) {
            // Which driver is which can't be told from the UART: assume the
            // lower address is azimuth (set az_uart_addr/el_uart_addr if not).
            cfg.az_uart_addr = (uint8_t)first;
            cfg.el_uart_addr = (uint8_t)(second >= 0 ? second : first);
        }
        configure_drivers();
    }
    return mask;
}

// ---------------------------------------------------------------- homing

static bool switch_active(void) {
    return gpio_get(pin_switch) == (cfg.switch_active_low ? 0 : 1);
}

static void homing_fail(const char *why) {
    cdc_printf("Tracker: homing failed - %s\n", why);
    stepper_hard_stop(STEPPER_EL);
    hstate = H_IDLE;
    fault = DL_TRACKER_FAULT_HOMING_FAILED;
    set_speed(STEPPER_EL, cfg.el_max_speed);
    apply_bounds(STEPPER_EL);
}

static float deg_steps(uint32_t mdeg) { return mdeg / 1000.0f * spd[STEPPER_EL]; }

static void homing_start(void) {
    homed[STEPPER_EL] = false;
    hstate = H_SEEK;
    apply_bounds(STEPPER_EL);                 // off while homing
    switch_count = 0;
    if (switch_active()) {
        // Already on the switch: back off first.
        hstate = H_BACKOFF;
        set_speed(STEPPER_EL, cfg.home_speed);
        stepper_set_target(STEPPER_EL, stepper_position(STEPPER_EL) - cfg.home_dir * deg_steps(cfg.home_backoff), 0);
        return;
    }
    home_from = stepper_position(STEPPER_EL);
    set_speed(STEPPER_EL, cfg.home_speed);
    stepper_set_target(STEPPER_EL, home_from + cfg.home_dir * deg_steps(cfg.home_travel), 0);
}

static void homing_task(void) {
    bool sw = switch_active();
    switch_count = sw ? switch_count + 1 : 0;
    bool hit = switch_count >= 2;             // two reads in a row: not a glitch
    switch (hstate) {
    case H_SEEK:
        if (hit) {
            stepper_hard_stop(STEPPER_EL);
            hstate = H_BACKOFF;
            stepper_set_target(STEPPER_EL, stepper_position(STEPPER_EL) - cfg.home_dir * deg_steps(cfg.home_backoff), 0);
        } else if (!stepper_moving(STEPPER_EL)) {
            homing_fail("no switch within home_travel");
        }
        break;
    case H_BACKOFF:
        if (!stepper_moving(STEPPER_EL)) {
            if (sw) {
                homing_fail("the switch is still pressed after backing off");
                break;
            }
            hstate = H_SLOW;
            set_speed(STEPPER_EL, cfg.home_slow_speed);
            stepper_set_target(STEPPER_EL, stepper_position(STEPPER_EL) + cfg.home_dir * deg_steps(2 * cfg.home_backoff), 0);
        }
        break;
    case H_SLOW:
        if (hit) {
            stepper_hard_stop(STEPPER_EL);
            stepper_set_position(STEPPER_EL, (int32_t)lroundf(cfg.home_position / 1000.0f * spd[STEPPER_EL]));
            homed[STEPPER_EL] = true;
            hstate = H_IDLE;
            set_speed(STEPPER_EL, cfg.el_max_speed);
            apply_bounds(STEPPER_EL);         // the target clamps into range: it moves off the switch by itself
            cdc_printf("Tracker: elevation homed\n");
        } else if (!stepper_moving(STEPPER_EL)) {
            homing_fail("lost the switch on the slow approach");
        }
        break;
    case H_IDLE:
        break;
    }
}

// ---------------------------------------------------------------- status

static void build_status(dl_tracker_status_t *s) {
    memset(s, 0, sizeof(*s));
    s->device_time_us = time_us_64();
    bool moving = stepper_moving(STEPPER_AZ) || stepper_moving(STEPPER_EL);
    s->state = fault != DL_TRACKER_FAULT_NONE ? DL_TRACKER_STATE_FAULT :
               !enabled ? DL_TRACKER_STATE_DISABLED :
               hstate != H_IDLE ? DL_TRACKER_STATE_HOMING :
               moving ? DL_TRACKER_STATE_MOVING : DL_TRACKER_STATE_IDLE;
    s->fault = fault;
    uint16_t f = 0;
    if (homed[STEPPER_AZ]) f |= DL_TRACKER_FLAGS_AZ_HOMED;
    if (homed[STEPPER_EL]) f |= DL_TRACKER_FLAGS_EL_HOMED;
    if (switch_active()) f |= DL_TRACKER_FLAGS_EL_SWITCH;
    if (stepper_moving(STEPPER_AZ)) f |= DL_TRACKER_FLAGS_AZ_MOVING;
    if (stepper_moving(STEPPER_EL)) f |= DL_TRACKER_FLAGS_EL_MOVING;
    if (enabled) f |= DL_TRACKER_FLAGS_ENABLED;
    if (driver_ok[STEPPER_AZ]) f |= DL_TRACKER_FLAGS_AZ_DRIVER_OK;
    if (driver_ok[STEPPER_EL]) f |= DL_TRACKER_FLAGS_EL_DRIVER_OK;
    if (overtemp[STEPPER_AZ]) f |= DL_TRACKER_FLAGS_AZ_OVERTEMP;
    if (overtemp[STEPPER_EL]) f |= DL_TRACKER_FLAGS_EL_OVERTEMP;
    if (rate_active[0] || rate_active[1]) f |= DL_TRACKER_FLAGS_TRACKING;
    for (int a = 0; a < STEPPER_AXES; a++) {
        float tgt = stepper_target(a);
        if (axis_limits(a) && homed[a]) {
            float lo = axis_min(a) / 1000.0f * spd[a], hi = axis_max(a) / 1000.0f * spd[a];
            if (tgt <= lo || tgt >= hi) f |= a == STEPPER_AZ ? DL_TRACKER_FLAGS_AZ_AT_LIMIT : DL_TRACKER_FLAGS_EL_AT_LIMIT;
        }
    }
    s->flags = f;
    s->az = (int32_t)lroundf(position_deg(STEPPER_AZ) * 1000.0f);
    s->el = (int32_t)lroundf(position_deg(STEPPER_EL) * 1000.0f);
    s->az_target = (int32_t)lroundf(stepper_target(STEPPER_AZ) / spd[STEPPER_AZ] * 1000.0f);
    s->el_target = (int32_t)lroundf(stepper_target(STEPPER_EL) / spd[STEPPER_EL] * 1000.0f);
    s->az_speed = (int32_t)lroundf(stepper_speed(STEPPER_AZ) / spd[STEPPER_AZ] * 1000.0f);
    s->el_speed = (int32_t)lroundf(stepper_speed(STEPPER_EL) / spd[STEPPER_EL] * 1000.0f);
    s->az_steps = stepper_position(STEPPER_AZ);
    s->el_steps = stepper_position(STEPPER_EL);
}

// ---------------------------------------------------------------- link handlers

static bool busy_moving(void) {
    return stepper_moving(STEPPER_AZ) || stepper_moving(STEPPER_EL) || hstate != H_IDLE;
}

static void on_get_config(const dl_message_t *req) {
    uint8_t buf[DL_TRACKER_CONFIG_MAX_SIZE];
    int n = dl_tracker_config_encode(&cfg, buf, sizeof(buf));
    if (n < 0) { device_link_respond_error(req, DL_ERROR_INTERNAL); return; }
    device_link_respond(req, buf, (size_t)n);
}

static void on_set_config(const dl_message_t *req) {
    dl_tracker_config_t c;
    if (!dl_tracker_config_decode(&c, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (!config_valid(&c)) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }
    bool mechanics = c.az_motor_steps != cfg.az_motor_steps || c.az_microsteps != cfg.az_microsteps ||
                     c.az_gear_num != cfg.az_gear_num || c.az_gear_den != cfg.az_gear_den ||
                     c.el_motor_steps != cfg.el_motor_steps || c.el_microsteps != cfg.el_microsteps ||
                     c.el_gear_num != cfg.el_gear_num || c.el_gear_den != cfg.el_gear_den;
    if (mechanics && busy_moving()) {
        device_link_respond_error(req, DL_ERROR_BUSY);
        return;
    }
    bool uart = c.uart_tx_pin != cfg.uart_tx_pin || c.uart_rx_pin != cfg.uart_rx_pin;
    cfg = c;
    if (uart) {
        tmc_uart_init(cfg.uart_tx_pin, cfg.uart_rx_pin);
    }
    apply_motion_config();
    configure_drivers();
    device_link_respond(req, NULL, 0);
}

static void on_save_config(const dl_message_t *req) {
    if (busy_moving()) {
        device_link_respond_error(req, DL_ERROR_BUSY);   // flash writes pause the step interrupts
        return;
    }
    if (!store(&cfg)) {
        device_link_respond_error(req, DL_ERROR_INTERNAL);
        return;
    }
    device_link_respond(req, NULL, 0);
}

static void on_target(const dl_message_t *req) {
    dl_tracker_target_req_t t;
    if (!dl_tracker_target_req_decode(&t, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    bool rel = t.axes & DL_TRACKER_AXES_RELATIVE;
    if (fault != DL_TRACKER_FAULT_NONE || ((t.axes & DL_TRACKER_AXES_EL) && !rel && !homed[STEPPER_EL])) {
        device_link_respond_error(req, DL_ERROR_NOT_PERMITTED);
        return;
    }
    if (hstate != H_IDLE) {
        device_link_respond_error(req, DL_ERROR_BUSY);
        return;
    }
    if (!enabled) {
        set_enabled(true);
    }
    uint64_t now = time_us_64();
    for (int a = 0; a < STEPPER_AXES; a++) {
        if (!(t.axes & (a == STEPPER_AZ ? DL_TRACKER_AXES_AZ : DL_TRACKER_AXES_EL))) {
            continue;
        }
        float deg = (a == STEPPER_AZ ? t.az : t.el) / 1000.0f;
        float rate = (a == STEPPER_AZ ? t.az_rate : t.el_rate) / 1000.0f;
        float base = rel ? stepper_target(a) : 0.0f;      // jogs add up
        stepper_set_target(a, base + deg * spd[a], rate * spd[a]);
        rate_active[a] = rate != 0.0f;
        target_set_us[a] = now;
    }
    device_link_respond(req, NULL, 0);
}

static void on_stop(const dl_message_t *req) {
    dl_tracker_stop_req_t s;
    if (!dl_tracker_stop_req_decode(&s, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    hstate = H_IDLE;
    rate_active[0] = rate_active[1] = false;
    if (s.emergency) {
        set_enabled(false);
        fault = DL_TRACKER_FAULT_ESTOP;
    } else {
        stepper_soft_stop(STEPPER_AZ);
        stepper_soft_stop(STEPPER_EL);
        set_speed(STEPPER_EL, cfg.el_max_speed);
        apply_bounds(STEPPER_EL);
    }
    device_link_respond(req, NULL, 0);
}

static void on_home(const dl_message_t *req) {
    if (fault != DL_TRACKER_FAULT_NONE) {
        device_link_respond_error(req, DL_ERROR_NOT_PERMITTED);
        return;
    }
    if (!enabled) {
        set_enabled(true);
    }
    rate_active[STEPPER_EL] = false;
    homing_start();
    device_link_respond(req, NULL, 0);
}

static void on_set_position(const dl_message_t *req) {
    dl_tracker_set_position_req_t p;
    if (!dl_tracker_set_position_req_decode(&p, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (hstate != H_IDLE) {
        device_link_respond_error(req, DL_ERROR_BUSY);
        return;
    }
    for (int a = 0; a < STEPPER_AXES; a++) {
        if (p.axes & (a == STEPPER_AZ ? DL_TRACKER_AXES_AZ : DL_TRACKER_AXES_EL)) {
            float deg = (a == STEPPER_AZ ? p.az : p.el) / 1000.0f;
            stepper_set_position(a, (int32_t)lroundf(deg * spd[a]));
            rate_active[a] = false;
            homed[a] = true;
            apply_bounds(a);
        }
    }
    device_link_respond(req, NULL, 0);
}

static void on_enable(const dl_message_t *req) {
    dl_tracker_enable_req_t e;
    if (!dl_tracker_enable_req_decode(&e, req->payload, req->payload_len)) {
        device_link_respond_error(req, DL_ERROR_BAD_LENGTH);
        return;
    }
    if (e.enabled) {
        fault = DL_TRACKER_FAULT_NONE;      // enabling acknowledges a fault
        configure_drivers();
    }
    set_enabled(e.enabled);
    device_link_respond(req, NULL, 0);
}

static void on_driver_status(const dl_message_t *req) {
    dl_tracker_driver_status_req_t r;
    if (!dl_tracker_driver_status_req_decode(&r, req->payload, req->payload_len) || r.axis > 1) {
        device_link_respond_error(req, DL_ERROR_BAD_PARAM);
        return;
    }
    dl_tracker_driver_status_resp_t d;
    memset(&d, 0, sizeof(d));
    d.address = axis_addr(r.axis);
    if (d.address != NO_UART) {
        d.found = tmc_read(d.address, TMC_REG_IOIN, &d.ioin) ? 1 : 0;
        if (d.found) {
            tmc_read(d.address, TMC_REG_GCONF, &d.gconf);
            tmc_read(d.address, TMC_REG_CHOPCONF, &d.chopconf);
            tmc_read(d.address, TMC_REG_DRV_STATUS, &d.drv_status);
            tmc_read(d.address, TMC_REG_GSTAT, &d.gstat);
            tmc_read(d.address, TMC_REG_IFCNT, &d.ifcnt);
            tmc_read(d.address, TMC_REG_SG_RESULT, &d.sg_result);
            tmc_read(d.address, TMC_REG_TSTEP, &d.tstep);
        }
    }
    uint8_t buf[DL_TRACKER_DRIVER_STATUS_RESP_MAX_SIZE];
    int n = dl_tracker_driver_status_resp_encode(&d, buf, sizeof(buf));
    device_link_respond(req, buf, n > 0 ? (size_t)n : 0);
}

static void on_probe(const dl_message_t *req) {
    if (busy_moving()) {
        device_link_respond_error(req, DL_ERROR_BUSY);
        return;
    }
    uint8_t tx, rx;
    bool echo;
    uint8_t mask = probe_and_apply(&tx, &rx, &echo);
    dl_tracker_probe_uart_resp_t r = { .tx_pin = tx, .rx_pin = rx, .addr_mask = mask, .echo = echo };
    uint8_t buf[DL_TRACKER_PROBE_UART_RESP_MAX_SIZE];
    int n = dl_tracker_probe_uart_resp_encode(&r, buf, sizeof(buf));
    device_link_respond(req, buf, n > 0 ? (size_t)n : 0);
}

static void on_get_status(const dl_message_t *req) {
    dl_tracker_status_t s;
    build_status(&s);
    uint8_t buf[DL_TRACKER_STATUS_MAX_SIZE];
    int n = dl_tracker_status_encode(&s, buf, sizeof(buf));
    device_link_respond(req, buf, n > 0 ? (size_t)n : 0);
}

// ---------------------------------------------------------------- public

void tracker_early_init(void) {
    // The EN pins come from the saved settings (reading flash needs nothing
    // set up), so a re-wired tracker is safe from the first microseconds too.
    if (!load(&cfg)) {
        set_defaults(&cfg);
    }
    pin_az_step = cfg.az_step_pin; pin_az_dir = cfg.az_dir_pin; pin_az_en = cfg.az_en_pin;
    pin_el_step = cfg.el_step_pin; pin_el_dir = cfg.el_dir_pin; pin_el_en = cfg.el_en_pin;
    pin_switch = cfg.el_switch_pin;
    const uint8_t en[2] = { pin_az_en, pin_el_en };
    for (int i = 0; i < 2; i++) {
        gpio_init(en[i]);
        gpio_put(en[i], 1);
        gpio_set_dir(en[i], GPIO_OUT);
    }
}

void tracker_init(void) {
    gpio_init(pin_switch);
    gpio_set_dir(pin_switch, GPIO_IN);
    gpio_pull_up(pin_switch);

    stepper_init();
    stepper_attach(STEPPER_AZ, pin_az_step, pin_az_dir);
    stepper_attach(STEPPER_EL, pin_el_step, pin_el_dir);
    apply_motion_config();

    tmc_uart_init(cfg.uart_tx_pin, cfg.uart_rx_pin);
    configure_drivers();
    if (!driver_ok[STEPPER_AZ] || !driver_ok[STEPPER_EL]) {
        uint8_t tx, rx;
        bool echo;
        probe_and_apply(&tx, &rx, &echo);      // unsaved: TRACKER_SAVE_CONFIG keeps it
    }
    set_enabled(false);

    device_link_register(DL_MSG_TRACKER_GET_CONFIG, on_get_config);
    device_link_register(DL_MSG_TRACKER_SET_CONFIG, on_set_config);
    device_link_register(DL_MSG_TRACKER_SAVE_CONFIG, on_save_config);
    device_link_register(DL_MSG_TRACKER_TARGET, on_target);
    device_link_register(DL_MSG_TRACKER_STOP, on_stop);
    device_link_register(DL_MSG_TRACKER_HOME, on_home);
    device_link_register(DL_MSG_TRACKER_SET_POSITION, on_set_position);
    device_link_register(DL_MSG_TRACKER_ENABLE, on_enable);
    device_link_register(DL_MSG_TRACKER_DRIVER_STATUS, on_driver_status);
    device_link_register(DL_MSG_TRACKER_PROBE_UART, on_probe);
    device_link_register(DL_MSG_TRACKER_GET_STATUS, on_get_status);
    next_poll_us = time_us_64() + DRIVER_POLL_US;
}

void tracker_task(void) {
    uint64_t now = time_us_64();
    static uint64_t next_probe_us;

    if (hstate != H_IDLE) {
        homing_task();
    }

    // A moving target nobody updates any more: stop extrapolating it.
    for (int a = 0; a < STEPPER_AXES; a++) {
        if (rate_active[a] && cfg.target_timeout_ms &&
            now - target_set_us[a] > (uint64_t)cfg.target_timeout_ms * 1000) {
            stepper_set_target(a, stepper_target(a), 0.0f);
            rate_active[a] = false;
        }
    }

    if (now >= next_poll_us && hstate == H_IDLE) {
        next_poll_us = now + DRIVER_POLL_US;
        poll_drivers();
        // Neither driver answering (e.g. motor power came on after boot, or
        // the wrong addresses): look for them again every few seconds.
        if (!driver_ok[STEPPER_AZ] && !driver_ok[STEPPER_EL] && now >= next_probe_us && !busy_moving()) {
            next_probe_us = now + 5 * DRIVER_POLL_US;
            uint8_t tx, rx;
            bool echo;
            probe_and_apply(&tx, &rx, &echo);
        }
    }

    if (now >= next_status_us) {
        next_status_us = now + STATUS_INTERVAL_US;
        if (device_link_host_connected()) {
            dl_tracker_status_t s;
            build_status(&s);
            uint8_t buf[DL_TRACKER_STATUS_MAX_SIZE];
            int n = dl_tracker_status_encode(&s, buf, sizeof(buf));
            if (n > 0) {
                device_link_send_event(DL_MSG_TRACKER_STATUS, buf, (size_t)n);
            }
        }
    }
}

void tracker_print_status(void) {
    dl_tracker_status_t s;
    build_status(&s);
    static const char *states[] = { "DISABLED", "IDLE", "MOVING", "HOMING", "FAULT" };
    cdc_printf("Tracker %s, fault %u, flags 0x%04x\n", s.state < 5 ? states[s.state] : "?", s.fault, s.flags);
    cdc_printf("  az %.3f deg (target %.3f, %.3f deg/s), el %.3f deg (target %.3f, %.3f deg/s)\n",
               s.az / 1000.0, s.az_target / 1000.0, s.az_speed / 1000.0,
               s.el / 1000.0, s.el_target / 1000.0, s.el_speed / 1000.0);
    cdc_printf("  drivers: az %s (addr %u), el %s (addr %u), UART tx GP%u rx GP%u%s\n",
               driver_ok[0] ? "ok" : "NOT ANSWERING", cfg.az_uart_addr,
               driver_ok[1] ? "ok" : "NOT ANSWERING", cfg.el_uart_addr,
               cfg.uart_tx_pin, cfg.uart_rx_pin, uart_echo ? " (one wire)" : "");
    cdc_printf("  elevation switch %s\n", switch_active() ? "PRESSED" : "released");
}

void tracker_probe_and_print(void) {
    uint8_t tx, rx;
    bool echo;
    uint8_t mask = probe_and_apply(&tx, &rx, &echo);
    cdc_printf("Probe: %s; tx GP%u rx GP%u, addresses 0x%x%s\n", mask ? "drivers found" : "NO DRIVER ANSWERED",
               tx, rx, mask, echo ? ", one wire (rx hears tx)" : "");
}

// PINTEST: which control pin reaches which driver input. For each pin it
// sends 32 pulses and holds it high, then reads both drivers' microstep
// counters and input pins (IOIN). Stops the axes first; the motors may
// twitch by a few microsteps. For checking wiring only.
void tracker_pin_test(void) {
    const uint8_t pins[] = { pin_az_step, pin_az_dir, pin_az_en, pin_el_step, pin_el_dir, pin_el_en };
    static const char *names[] = { "az STEP", "az DIR", "az EN", "el STEP", "el DIR", "el EN" };
    uint8_t addrs[2] = { cfg.az_uart_addr, cfg.el_uart_addr };
    stepper_hard_stop(STEPPER_AZ);
    stepper_hard_stop(STEPPER_EL);
    hstate = H_IDLE;
    bool was = enabled;
    gpio_put(pin_az_en, 0);                  // drivers on so they count steps
    gpio_put(pin_el_en, 0);
    gpio_put(pin_az_dir, 0);
    gpio_put(pin_el_dir, 0);
    sleep_ms(20);
    for (unsigned i = 0; i < sizeof(pins); i++) {
        uint32_t ms0[2] = { 0, 0 }, ms1[2] = { 0, 0 }, io_lo[2] = { 0, 0 }, io_hi[2] = { 0, 0 };
        bool en_pin = pins[i] == pin_az_en || pins[i] == pin_el_en;
        for (int d = 0; d < 2; d++) {
            tmc_read(addrs[d], TMC_REG_MSCNT, &ms0[d]);
            tmc_read(addrs[d], TMC_REG_IOIN, &io_lo[d]);
        }
        if (!en_pin) {
            for (int k = 0; k < 32; k++) {
                gpio_put(pins[i], 1); busy_wait_us(20);
                gpio_put(pins[i], 0); busy_wait_us(200);
            }
        }
        gpio_put(pins[i], 1);
        sleep_ms(2);
        for (int d = 0; d < 2; d++) {
            tmc_read(addrs[d], TMC_REG_MSCNT, &ms1[d]);
            tmc_read(addrs[d], TMC_REG_IOIN, &io_hi[d]);
        }
        gpio_put(pins[i], en_pin ? 0 : 0);
        sleep_ms(2);
        cdc_printf("GP%-2u %-8s:", pins[i], names[i]);
        for (int d = 0; d < 2; d++) {
            uint32_t changed = io_lo[d] ^ io_hi[d];
            cdc_printf("  drv@%u steps %+4ld%s%s%s", addrs[d], (long)(int16_t)((ms1[d] - ms0[d]) & 0x3FF) / 16,
                       changed & (1u << 9) ? " DIR" : "", changed & (1u << 0) ? " ENN" : "",
                       changed & (1u << 7) ? " STEP" : "");
        }
        cdc_printf("\n");
    }
    gpio_put(pin_az_en, !was);
    gpio_put(pin_el_en, !was);
    // Put DIR back where the step engine thinks it is.
    stepper_set_invert(STEPPER_AZ, cfg.az_invert);
    stepper_set_invert(STEPPER_EL, cfg.el_invert);
}

