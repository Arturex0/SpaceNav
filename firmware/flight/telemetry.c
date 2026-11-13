#include "telemetry.h"
#include "fc_config.h"
#include "radio.h"
#include "radio_frame.h"
#include "rl_msgs.h"
#include "health.h"
#include "gnss.h"
#include "imu.h"
#include "battery.h"
#include "baro.h"
#include "pad_reference.h"
#include "log.h"
#include "flash_driver.h"
#include "event_log.h"
#include "cdc_device.h"
#include "version.h"

#include "pico/time.h"
#include "pico/rand.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#define STANDBY_PERIOD_US          (1000 * 1000ULL)
#define ARMED_PERIOD_US            (500 * 1000ULL)
#define ID_PERIOD_US               (5 * 60 * 1000 * 1000ULL)
#define RECOVERY_FLIGHT_PHASE_US   (60 * 1000 * 1000ULL)   // FLIGHT frames before switching to BEACON
#define RECOVERY_FLIGHT_PERIOD_US  (1000 * 1000ULL)
#define RECOVERY_WINDOW_MS         1000
#define SUMMARY_EVERY_N_BEACONS    6
#define EVENT_COPIES               3
#define EVENT_QUEUE_LEN            8
#define ACK_QUEUE_LEN              2
#define SENSOR_POLL_US             (100 * 1000ULL)
#define SWITCH_ANNOUNCE_FRAMES     3
#define SWITCH_CONFIRM_US          (10 * 1000 * 1000ULL)
// Talk window (1.10): how long after the end of its own frame the ground
// may start a command. The vehicle stays quiet that long, plus the time
// it takes to recognise the command's header, so it never talks over one.
#define TALK_WINDOW_US             (100 * 1000ULL)

// Which accelerometer axis runs along the airframe. Depends on how the
// board is mounted - z assumed until that's fixed.
#define AXIAL_ACCEL(imu) ((imu).accel.z)
#define STANDARD_GRAVITY 9.80665

typedef struct {
    uint8_t  event;
    uint8_t  count;
    uint32_t time_ms;
    int32_t  value;
    uint8_t  copies_left;
} pending_event_t;

typedef struct {
    uint8_t len;
    uint8_t data[RL_ACK_MAX_SIZE];
} pending_ack_t;

typedef enum {
    SRC_ACK,
    SRC_EVENT,
    SRC_STATUS_REQUEST,
    SRC_ID_REQUEST,
    SRC_ID_PERIODIC,
    SRC_SCHEDULED,
} frame_source_t;

static bool     enabled = true;
static uint16_t seq = 0;
static uint8_t  boot = 0;
static uint32_t nonce = 0;
static uint32_t unix_time_at_boot = 0;

static enum FlightMode mode = STANDBY_MODE;

static pending_event_t events[EVENT_QUEUE_LEN];
static uint8_t  event_head = 0, event_len = 0;
static uint8_t  event_count = 0;
static bool     event_since_scheduled = false;
static uint16_t sticky_events = 0;

static pending_ack_t acks[ACK_QUEUE_LEN];
static uint8_t  ack_head = 0, ack_len = 0;

static bool     want_status = false;
static bool     want_id = true;            // ID at boot
static uint64_t next_scheduled_us = 0;
static uint64_t next_id_us = 0;
static uint64_t next_sensor_poll_us = 0;

// Our own transmission in flight, and what to do once it's done.
static bool     tx_pending = false;
static bool     apply_switch_after_tx = false;
static bool     window_after_tx = false;
static uint64_t defer_since_us = 0;
static uint64_t quiet_until_us = 0;

// Announced profile switch (1.9).
static bool     switch_active = false;
static uint8_t  switch_countdown = 0;
static uint8_t  switch_target = 0;
static int8_t   switch_power = 17;
static bool     switch_commanded = false;
static bool     awaiting_confirm = false;
static uint64_t confirm_deadline_us = 0;
static uint8_t  revert_profile = 0;
static int8_t   revert_power = 17;
// Leaving recovery: get back to FLIGHT as soon as the radio is free (it's
// usually asleep or in an RX window at the moment the mode changes).
static bool     restore_flight_profile = false;

// Flight bookkeeping.
static uint32_t launch_ms = 0, apogee_ms = 0, landing_ms = 0;
static bool     have_launch = false, have_apogee = false, have_landing = false;
static int16_t  max_accel_cg = INT16_MIN;
static int32_t  max_baro_alt_cm = INT32_MIN;   // highest baro altitude since arming
static uint64_t recovery_entered_us = 0;
static bool     recovery_auto_switch_done = false;
static uint32_t beacon_count = 0;
static uint16_t beacon_interval_s = 5;

static uint32_t last_faults = 0;
static int16_t  uplink_rssi = INT16_MIN;
static int8_t   uplink_snr_q4 = 0;
static uint32_t uplink_crc_errors = 0;

static uint32_t frames_sent = 0;

// ---------------------------------------------------------------------------
// Helpers

static uint8_t wire_state(enum FlightMode m) {
    switch (m) {
        case CONFIG_MODE:   return RL_FLIGHT_STATE_CONFIG;
        case STANDBY_MODE:  return RL_FLIGHT_STATE_STANDBY;
        case ARMED_MODE:    return RL_FLIGHT_STATE_ARMED;
        case ASCENT_MODE:   return RL_FLIGHT_STATE_ASCENT;
        case DESCENT_MODE:  return RL_FLIGHT_STATE_DESCENT;
        case RECOVERY_MODE: return RL_FLIGHT_STATE_RECOVERY;
    }
    return RL_FLIGHT_STATE_UNKNOWN;
}

static uint32_t now_ms(void) {
    return (uint32_t)(time_us_64() / 1000);
}

static int16_t clamp_i16(double v) {
    // INT16_MIN is reserved as "unknown".
    if (v > 32767.0) return 32767;
    if (v < -32767.0) return -32767;
    return (int16_t)lround(v);
}

static int32_t clamp_i32(double v) {
    // INT32_MIN is reserved as "unknown".
    if (v > 2147483647.0) return INT32_MAX;
    if (v < -2147483647.0) return -INT32_MAX;
    return (int32_t)lround(v);
}

// Barometric altitude above the pad, cm, or INT32_MIN if unknown.
static int32_t baro_alt_cm(void) {
    baro_data_t b;
    baro_get_data(&b);
    return b.valid ? clamp_i32((double)b.altitude_m * 100.0) : INT32_MIN;
}

static uint16_t clamp_u16(uint32_t v) {
    return v > 0xFFFF ? 0xFFFF : (uint16_t)v;
}

typedef struct {
    int32_t lat, lon, alt_cm;
    uint8_t fix_sats;
    uint8_t age_10ms;
} gps_fields_t;

static gps_fields_t gps_fields(void) {
    gps_data_t g;
    get_gps_data(&g);

    gps_fields_t f = { INT32_MIN, INT32_MIN, INT32_MIN, 0, 255 };
    if (!g.valid) {
        return f;
    }
    f.lat = (int32_t)lround((double)g.lat * 1e7);
    f.lon = (int32_t)lround((double)g.lon * 1e7);
    f.alt_cm = (int32_t)lround((double)g.alt * 100.0);
    // GGA fix quality: 1 GPS, 2 DGPS (it doesn't distinguish 2D from 3D).
    uint8_t fix = g.fix >= 2 ? RL_FIX_TYPE_DGPS : RL_FIX_TYPE_FIX_3D;
    uint8_t sats = g.num_satellites < 0 ? 0 : (g.num_satellites > 31 ? 31 : (uint8_t)g.num_satellites);
    f.fix_sats = (uint8_t)((fix << 5) | sats);
    uint64_t age = (time_us_64() - g.timestamp_us) / 10000;
    f.age_10ms = age > 255 ? 255 : (uint8_t)age;
    return f;
}

static uint8_t log_free_pct(void) {
    if (!log_is_ready()) return 255;
    const log_metadata_t *meta = log_get_metadata();
    if (meta->next_free_page > W25N_PAGE_COUNT) return 0;
    return (uint8_t)(((uint64_t)(W25N_PAGE_COUNT - meta->next_free_page) * 100) / W25N_PAGE_COUNT);
}

// ---------------------------------------------------------------------------
// Payload builders - each encodes into `out` and returns the length.

static int build_status(uint8_t *out, size_t cap) {
    gps_fields_t g = gps_fields();
    imu_data_t imu;
    get_imu_data(&imu);
    const radio_stats_t *rs = radio_get_stats();

    rl_status_t m;
    memset(&m, 0, sizeof(m));
    m.battery_mv = battery_get_mv();        // 0 = no battery connected
    m.faults = health_get_faults();
    m.lat = g.lat;
    m.lon = g.lon;
    m.gps_alt = g.alt_cm;
    m.gps_fix_sats = g.fix_sats;
    m.baro_alt = baro_alt_cm();
    // Board temperature: the barometer's die sensor (0.01 degC resolution,
    // calibrated) when it's working, else the IMU's.
    baro_data_t baro;
    baro_get_data(&baro);
    if (baro.valid || imu.valid) {
        double t = baro.valid ? (double)baro.temperature_c : imu.temperature;
        m.temperature = (int8_t)(t > 127 ? 127 : (t < -127 ? -127 : lround(t)));
    } else {
        m.temperature = INT8_MIN;
    }
    m.log_free_pct = log_free_pct();
    m.sys_flags = (uint8_t)((log_is_active() ? RL_SYS_FLAGS_LOGGING : 0) |
                            (!health_has_critical_fault() ? RL_SYS_FLAGS_ARM_READY : 0) |
                            (unix_time_at_boot != 0 ? RL_SYS_FLAGS_GPS_TIME_VALID : 0));
    m.session_nonce = nonce;
    m.unix_time_at_boot = unix_time_at_boot;
    m.uplink_rssi = uplink_rssi;
    m.uplink_snr_q4 = uplink_snr_q4;
    m.radio_tx_failures = clamp_u16(rs->tx_timeouts);
    m.radio_rx_crc_errors = clamp_u16(rs->rx_crc_errors + uplink_crc_errors);
    m.pad_pressure = pad_reference_pressure_pa();
    m.pad_gps_alt = pad_reference_gps_alt_cm();
    return rl_status_encode(&m, out, cap);
}

static int build_flight(uint8_t *out, size_t cap) {
    gps_fields_t g = gps_fields();
    imu_data_t imu;
    get_imu_data(&imu);

    rl_flight_t m;
    memset(&m, 0, sizeof(m));
    m.baro_alt = baro_alt_cm();
    m.vel_z = INT16_MIN;                    // waits for the navigation filter
    m.accel_axial = imu.valid ? clamp_i16(AXIAL_ACCEL(imu) / STANDARD_GRAVITY * 100.0) : INT16_MIN;
    m.lat = g.lat;
    m.lon = g.lon;
    m.gps_alt = g.alt_cm;
    m.gps_fix_sats = g.fix_sats;
    m.gps_age = g.age_10ms;
    // The BNO055 deliberately runs raw (AMG) - its fusion isn't built for
    // rocket flight - so attitude waits for our own filter: all zero = unknown.
    m.quat_w = m.quat_x = m.quat_y = m.quat_z = 0;
    m.events = sticky_events;
    m.faults = (uint16_t)health_get_faults();
    m.battery_mv = battery_get_mv();
    return rl_flight_encode(&m, out, cap);
}

static int build_beacon(uint8_t *out, size_t cap) {
    gps_fields_t g = gps_fields();
    rl_beacon_t m;
    memset(&m, 0, sizeof(m));
    m.lat = g.lat;
    m.lon = g.lon;
    m.gps_alt = g.alt_cm;
    m.gps_fix_sats = g.fix_sats;
    m.battery_mv = battery_get_mv();
    m.time_since_landing = recovery_entered_us
        ? clamp_u16((uint32_t)((time_us_64() - recovery_entered_us) / 1000000ULL)) : 0;
    m.faults = (uint16_t)health_get_faults();
    return rl_beacon_encode(&m, out, cap);
}

static int build_summary(uint8_t *out, size_t cap) {
    rl_summary_t m;
    memset(&m, 0, sizeof(m));
    m.apogee = max_baro_alt_cm;             // highest baro altitude since arming
    m.max_vel_z = INT16_MIN;
    m.max_accel = max_accel_cg;
    m.t_apogee = (have_launch && have_apogee) ? clamp_u16((apogee_ms - launch_ms) / 100) : 0xFFFF;
    m.t_landing = (have_launch && have_landing) ? clamp_u16((landing_ms - launch_ms) / 100) : 0xFFFF;
    m.events = sticky_events;
    return rl_summary_encode(&m, out, cap);
}

static int build_event(uint8_t *out, size_t cap, const pending_event_t *e) {
    rl_event_t m = { .event = e->event, .event_count = e->count, .event_time_ms = e->time_ms, .value = e->value };
    return rl_event_encode(&m, out, cap);
}

static int build_id(uint8_t *out, size_t cap) {
    const fc_config_t *c = fc_config_active();
    rl_id_t m;
    memset(&m, 0, sizeof(m));
    memcpy(m.callsign, c->callsign, sizeof(m.callsign));
    m.fw_version = SPACENAV_FW_VERSION;
    m.board = RL_BOARD_FLIGHT;
    m.protocol_minor = RL_PROTO_MINOR;
    m.unix_time_at_boot = unix_time_at_boot;
    return rl_id_encode(&m, out, cap);
}

// ---------------------------------------------------------------------------
// Scheduling

static void set_rest_for_mode(enum FlightMode m) {
    switch (m) {
        case CONFIG_MODE:
        case STANDBY_MODE:
        case ARMED_MODE:
            radio_set_rest_mode(RADIO_REST_LISTEN);   // commands can arrive any time
            break;
        case ASCENT_MODE:
        case DESCENT_MODE:
            radio_set_rest_mode(RADIO_REST_STANDBY);  // receiver off, ready to transmit
            break;
        case RECOVERY_MODE:
            radio_set_rest_mode(RADIO_REST_SLEEP);    // RX windows after each beacon instead
            break;
    }
}

static bool start_switch(uint8_t profile, int8_t power, bool commanded) {
    if (switch_active || apply_switch_after_tx) return false;
    if (commanded) restore_flight_profile = false;   // the ground's choice wins
    switch_active = true;
    switch_countdown = SWITCH_ANNOUNCE_FRAMES;
    switch_target = profile;
    switch_power = power;
    switch_commanded = commanded;
    return true;
}

// Interval and payload of the scheduled frame for the current mode. 0
// interval = nothing scheduled.
static uint64_t scheduled_frame(uint8_t *type, bool *window_after) {
    *window_after = false;
    switch (mode) {
        case CONFIG_MODE: {
            uint16_t s = fc_config_active()->config_status_interval_s;
            *type = RL_MSG_STATUS;
            return s ? (uint64_t)s * 1000000ULL : 0;
        }
        case STANDBY_MODE:
            *type = RL_MSG_STATUS;
            return STANDBY_PERIOD_US;
        case ARMED_MODE:
            *type = RL_MSG_STATUS;
            return ARMED_PERIOD_US;
        case ASCENT_MODE:
        case DESCENT_MODE:
            *type = RL_MSG_FLIGHT;
            return 1000000ULL / fc_config_active()->flight_rate_hz;
        case RECOVERY_MODE: {
            uint64_t since = time_us_64() - recovery_entered_us;
            if (!recovery_auto_switch_done) {
                // First minute after landing: keep the fast profile, receiver off.
                if (since >= RECOVERY_FLIGHT_PHASE_US && !switch_active && !apply_switch_after_tx) {
                    recovery_auto_switch_done = true;
                    if (radio_get_profile() != RADIO_PROFILE_BEACON) {
                        start_switch(RADIO_PROFILE_BEACON, fc_config_active()->tx_power_dbm, false);
                    }
                }
                *type = RL_MSG_FLIGHT;
                return RECOVERY_FLIGHT_PERIOD_US;
            }
            *window_after = true;
            if (radio_get_profile() == RADIO_PROFILE_BEACON && !switch_active) {
                *type = (beacon_count % SUMMARY_EVERY_N_BEACONS == SUMMARY_EVERY_N_BEACONS - 1)
                    ? RL_MSG_SUMMARY : RL_MSG_BEACON;
                return (uint64_t)beacon_interval_s * 1000000ULL;
            }
            // Still announcing the switch, or the ground asked for the
            // fast profile in recovery: FLIGHT frames, windows after each.
            *type = RL_MSG_FLIGHT;
            return RECOVERY_FLIGHT_PERIOD_US;
        }
    }
    return 0;
}

static int build_payload(uint8_t type, uint8_t *out, size_t cap) {
    switch (type) {
        case RL_MSG_STATUS:  return build_status(out, cap);
        case RL_MSG_FLIGHT:  return build_flight(out, cap);
        case RL_MSG_BEACON:  return build_beacon(out, cap);
        case RL_MSG_SUMMARY: return build_summary(out, cap);
        case RL_MSG_ID:      return build_id(out, cap);
    }
    return -1;
}

// Builds and starts one frame. True if it went on air.
static bool send(uint8_t type, const uint8_t *payload_src, int payload_len_src) {
    static uint8_t frame[RADIO_FRAME_MAX_SIZE];

    int plen;
    if (payload_src) {
        if (payload_len_src < 0 || payload_len_src > RADIO_FRAME_MAX_PAYLOAD) return false;
        memcpy(frame + RADIO_FRAME_HEADER_SIZE, payload_src, (size_t)payload_len_src);
        plen = payload_len_src;
    } else {
        plen = build_payload(type, frame + RADIO_FRAME_HEADER_SIZE, RADIO_FRAME_MAX_PAYLOAD);
        if (plen < 0) return false;
    }

    rl_frame_header_t h = {
        .version    = RL_PROTO_MAJOR,
        .type       = type,
        .vehicle_id = fc_config_active()->vehicle_id,
        .flags      = radio_frame_flags(RADIO_FRAME_DIR_DOWN, (uint8_t)radio_get_profile(),
                                        switch_active ? switch_countdown : 0,
                                        switch_active ? switch_target : 0),
        .seq        = seq,
        .boot       = boot,
        .time_ms    = now_ms(),
        .state      = wire_state(mode),
    };
    int len = radio_frame_seal(frame, sizeof(frame), &h, (size_t)plen);
    if (len < 0 || !radio_send(frame, (uint8_t)len)) {
        return false;
    }

    seq++;
    frames_sent++;
    tx_pending = true;
    if (switch_active) {
        if (switch_countdown == 1) {
            switch_active = false;
            apply_switch_after_tx = true;
        } else {
            switch_countdown--;
        }
    }
    return true;
}

static void after_tx(uint64_t now) {
    if (apply_switch_after_tx) {
        apply_switch_after_tx = false;
        uint8_t prev_profile = (uint8_t)radio_get_profile();
        int8_t prev_power = radio_get_tx_power();

        radio_set_profile((radio_profile_t)switch_target);
        if (switch_power != radio_get_tx_power()) {
            radio_set_tx_power(switch_power);
        }
        telemetry_report_event(RL_EVENT_PROFILE_SWITCH, switch_target);

        if (switch_commanded) {
            awaiting_confirm = true;
            confirm_deadline_us = now + SWITCH_CONFIRM_US;
            revert_profile = prev_profile;
            revert_power = prev_power;
        }
    }

    if (window_after_tx) {
        window_after_tx = false;
        radio_open_rx_window(RECOVERY_WINDOW_MS);
    }

    if (radio_get_rest_mode() == RADIO_REST_LISTEN) {
        // A 0-byte packet's airtime = preamble + header: the longest a
        // command can be on air before radio_rx_in_progress() sees it.
        quiet_until_us = now + TALK_WINDOW_US + radio_time_on_air_us(0);
    }
}

static void poll_sensors(uint64_t now) {
    // Faults -> EVENT frames, one per changed bit.
    uint32_t faults = health_get_faults();
    uint32_t changed = faults ^ last_faults;
    for (uint32_t bit = 1; changed != 0 && bit != 0; bit <<= 1) {
        if (changed & bit) {
            telemetry_report_event((faults & bit) ? RL_EVENT_FAULT_SET : RL_EVENT_FAULT_CLEARED, (int32_t)bit);
            changed &= ~bit;
        }
    }
    last_faults = faults;

    // UTC of our boot, from the first GPS fix with a date.
    if (unix_time_at_boot == 0) {
        gps_data_t g;
        get_gps_data(&g);
        if (g.unix_time != 0 && g.timestamp_us <= now) {
            unix_time_at_boot = g.unix_time - (uint32_t)(g.timestamp_us / 1000000ULL);
        }
    }

    // Peak acceleration in flight, at the poll rate (a placeholder until
    // flight logic tracks it at the IMU rate).
    if (mode == ASCENT_MODE || mode == DESCENT_MODE) {
        imu_data_t imu;
        get_imu_data(&imu);
        if (imu.valid) {
            double a = sqrt(imu.accel.x * imu.accel.x + imu.accel.y * imu.accel.y + imu.accel.z * imu.accel.z);
            int16_t cg = clamp_i16(a / STANDARD_GRAVITY * 100.0);
            if (max_accel_cg == INT16_MIN || cg > max_accel_cg) max_accel_cg = cg;
        }
    }

    // Highest barometric altitude, from arming on (also at the poll rate -
    // the vehicle is close to still at apogee, so 10 Hz loses next to
    // nothing).
    if (mode == ARMED_MODE || mode == ASCENT_MODE || mode == DESCENT_MODE || mode == RECOVERY_MODE) {
        int32_t alt = baro_alt_cm();
        if (alt != INT32_MIN && (max_baro_alt_cm == INT32_MIN || alt > max_baro_alt_cm)) {
            max_baro_alt_cm = alt;
        }
    }
}

// ---------------------------------------------------------------------------
// Public API

void telemetry_init(void) {
    const fc_config_t *c = fc_config_active();
    boot = c->boot_count;
    nonce = get_rand_32();
    beacon_interval_s = c->beacon_interval_s;
    mode = get_flight_mode();
    last_faults = health_get_faults();

    uint64_t now = time_us_64();
    next_scheduled_us = now;
    next_id_us = now + ID_PERIOD_US;
    next_sensor_poll_us = now;

    if (radio_get_tx_power() != c->tx_power_dbm) {
        radio_set_tx_power(c->tx_power_dbm);
    }
    set_rest_for_mode(mode);
    telemetry_report_event(RL_EVENT_BOOT, boot);
}

void telemetry_on_mode_change(enum FlightMode from, enum FlightMode to) {
    mode = to;
    uint32_t t = now_ms();

    if (to == ARMED_MODE) {
        // A new flight starts here.
        sticky_events = 0;
        have_launch = have_apogee = have_landing = false;
        max_accel_cg = INT16_MIN;
        max_baro_alt_cm = INT32_MIN;
        recovery_auto_switch_done = false;
        beacon_count = 0;
        telemetry_report_event(RL_EVENT_ARMED, 0);
    } else if (from == ARMED_MODE && to == STANDBY_MODE) {
        telemetry_report_event(RL_EVENT_DISARMED, 0);
    }

    if (to == ASCENT_MODE) {
        sticky_events |= RL_EVENT_BITS_LAUNCH;
        launch_ms = t; have_launch = true;
        telemetry_report_event(RL_EVENT_LAUNCH, 0);
    } else if (to == DESCENT_MODE) {
        sticky_events |= RL_EVENT_BITS_APOGEE;
        apogee_ms = t; have_apogee = true;
        telemetry_report_event(RL_EVENT_APOGEE, baro_alt_cm());   // cm above pad, INT32_MIN if unknown
    } else if (to == RECOVERY_MODE) {
        sticky_events |= RL_EVENT_BITS_LANDED;
        landing_ms = t; have_landing = true;
        recovery_entered_us = time_us_64();
        recovery_auto_switch_done = false;
        beacon_count = 0;
        telemetry_report_event(RL_EVENT_LANDED, 0);
    }

    telemetry_report_event(RL_EVENT_STATE_CHANGE, wire_state(to));

    // Outside recovery the vehicle always talks on FLIGHT, at its
    // configured power - no announcement needed, the ground's scan finds it.
    if (to != RECOVERY_MODE && !switch_active && !apply_switch_after_tx) {
        awaiting_confirm = false;
        restore_flight_profile = radio_get_profile() != RADIO_PROFILE_FLIGHT;
    }

    set_rest_for_mode(to);
    next_scheduled_us = time_us_64();
}

void telemetry_report_event(uint8_t event, int32_t value) {
    event_count++;

    char line[64];
    int n = snprintf(line, sizeof(line), "EVENT,%llu,%u,%ld\n",
        (unsigned long long)time_us_64(), (unsigned)event, (long)value);
    if (n > 0 && (size_t)n < sizeof(line)) {
        event_log_write(line, (size_t)n);
    }

    if (event_len == EVENT_QUEUE_LEN) {
        // Full: the oldest gives way - its sticky bit (if any) survives anyway.
        event_head = (uint8_t)((event_head + 1) % EVENT_QUEUE_LEN);
        event_len--;
    }
    pending_event_t *e = &events[(event_head + event_len) % EVENT_QUEUE_LEN];
    e->event = event;
    e->count = event_count;
    e->time_ms = now_ms();
    e->value = value;
    e->copies_left = EVENT_COPIES;
    event_len++;
}

bool telemetry_queue_ack(const uint8_t *ack, uint8_t len) {
    if (ack_len == ACK_QUEUE_LEN || len > RL_ACK_MAX_SIZE) return false;
    pending_ack_t *a = &acks[(ack_head + ack_len) % ACK_QUEUE_LEN];
    a->len = len;
    memcpy(a->data, ack, len);
    ack_len++;
    return true;
}

void telemetry_request(uint8_t msg_type) {
    if (msg_type == RL_MSG_STATUS) want_status = true;
    if (msg_type == RL_MSG_ID) want_id = true;
}

bool telemetry_commanded_radio(uint8_t profile, int8_t tx_power_dbm) {
    awaiting_confirm = false;
    return start_switch(profile, tx_power_dbm, true);
}

void telemetry_uplink_seen(int16_t rssi_dbm, int8_t snr_q4, bool authenticated) {
    uplink_rssi = rssi_dbm;
    uplink_snr_q4 = snr_q4;
    if (authenticated) {
        awaiting_confirm = false;   // the ground reached us on the new settings
    }
}

void telemetry_note_uplink_crc_error(void) {
    uplink_crc_errors++;
}

void telemetry_set_beacon_interval(uint16_t seconds) {
    beacon_interval_s = seconds;
}

void telemetry_set_enabled(bool on) {
    enabled = on;
    if (on) next_scheduled_us = time_us_64();
}

bool telemetry_is_enabled(void) {
    return enabled;
}

uint32_t telemetry_session_nonce(void) {
    return nonce;
}

void telemetry_task(void) {
    uint64_t now = time_us_64();

    if (now >= next_sensor_poll_us) {
        next_sensor_poll_us = now + SENSOR_POLL_US;
        poll_sensors(now);
    }

    if (tx_pending && radio_get_state() != RADIO_STATE_TX) {
        tx_pending = false;
        after_tx(now);
    }

    if (restore_flight_profile && !tx_pending && radio_is_ready()) {
        if (radio_get_profile() == RADIO_PROFILE_FLIGHT || radio_set_profile(RADIO_PROFILE_FLIGHT)) {
            restore_flight_profile = false;
            telemetry_report_event(RL_EVENT_PROFILE_SWITCH, RADIO_PROFILE_FLIGHT);
        }
    }

    if (awaiting_confirm && now >= confirm_deadline_us) {
        awaiting_confirm = false;
        cdc_printf("No uplink on the new radio settings - reverting\n");
        start_switch(revert_profile, revert_power, false);
    }

    // Never talk on the old profile while a switch back is still pending.
    if (!enabled || tx_pending || !radio_is_ready() || now < quiet_until_us || restore_flight_profile) return;

    // Don't cut off an uplink frame that's arriving right now - but never
    // hold off longer than one maximum-length frame.
    if (radio_rx_in_progress()) {
        if (defer_since_us == 0) defer_since_us = now;
        if (now - defer_since_us < radio_time_on_air_us(RADIO_FRAME_MAX_SIZE)) return;
    }
    defer_since_us = 0;

    uint8_t sched_type = 0;
    bool sched_window = false;
    uint64_t sched_interval = scheduled_frame(&sched_type, &sched_window);

    // Highest priority first. Nothing is consumed unless it actually went on air.
    frame_source_t src;
    if (ack_len > 0) {
        src = SRC_ACK;
    } else if (event_len > 0 && !event_since_scheduled) {
        src = SRC_EVENT;
    } else if (want_status) {
        src = SRC_STATUS_REQUEST;
    } else if (want_id) {
        src = SRC_ID_REQUEST;
    } else if (now >= next_id_us) {
        src = SRC_ID_PERIODIC;
    } else if (sched_interval != 0 && now >= next_scheduled_us) {
        src = SRC_SCHEDULED;
    } else if (event_len > 0 && sched_interval == 0) {
        src = SRC_EVENT; // nothing scheduled in this mode - events go whenever
    } else {
        return;
    }

    bool ok = false;
    switch (src) {
        case SRC_ACK: {
            pending_ack_t *a = &acks[ack_head];
            ok = send(RL_MSG_ACK, a->data, a->len);
            if (ok) { ack_head = (uint8_t)((ack_head + 1) % ACK_QUEUE_LEN); ack_len--; }
            break;
        }
        case SRC_EVENT: {
            pending_event_t *e = &events[event_head];
            uint8_t payload[RL_EVENT_MAX_SIZE];
            int n = build_event(payload, sizeof(payload), e);
            ok = send(RL_MSG_EVENT, payload, n);
            if (ok) {
                event_since_scheduled = true;
                if (--e->copies_left == 0) {
                    event_head = (uint8_t)((event_head + 1) % EVENT_QUEUE_LEN);
                    event_len--;
                }
            }
            break;
        }
        case SRC_STATUS_REQUEST:
            ok = send(RL_MSG_STATUS, NULL, 0);
            if (ok) want_status = false;
            break;
        case SRC_ID_REQUEST:
        case SRC_ID_PERIODIC:
            ok = send(RL_MSG_ID, NULL, 0);
            if (ok) { want_id = false; next_id_us = now + ID_PERIOD_US; }
            break;
        case SRC_SCHEDULED:
            ok = send(sched_type, NULL, 0);
            if (ok) {
                event_since_scheduled = false;
                // Fixed rate from the schedule, without bursting to catch up.
                next_scheduled_us += sched_interval;
                if (next_scheduled_us <= now) next_scheduled_us = now + sched_interval;
                if (sched_type == RL_MSG_BEACON || sched_type == RL_MSG_SUMMARY) beacon_count++;
                window_after_tx = sched_window;
            }
            break;
    }
    (void)ok;
}

void telemetry_print_status(void) {
    const fc_config_t *c = fc_config_active();
    cdc_printf("Telemetry: %s, vehicle %u, boot %u, seq %u, %lu frames sent, nonce 0x%08lX\n",
        enabled ? "on" : "OFF", (unsigned)c->vehicle_id, (unsigned)boot, (unsigned)seq,
        (unsigned long)frames_sent, (unsigned long)nonce);
    cdc_printf("  events queued %u, acks queued %u, sticky 0x%04X, switch %s%s, utc@boot %lu\n",
        (unsigned)event_len, (unsigned)ack_len, (unsigned)sticky_events,
        switch_active ? "announcing" : (apply_switch_after_tx ? "pending" : "none"),
        awaiting_confirm ? " (awaiting uplink confirm)" : "", (unsigned long)unix_time_at_boot);
}
