#include "uplink.h"
#include "telemetry.h"
#include "fc_config.h"
#include "mode_manager.h"
#include "sensor_reset.h"
#include "command_auth.h"
#include "radio_frame.h"
#include "rl_msgs.h"
#include "health.h"
#include "buzzer.h"
#include "camera.h"
#include "device_link.h"
#include "status_indicator.h"
#include "cdc_device.h"

#include "pico/time.h"
#include "pico/rand.h"

#include <string.h>

#define ARM_TOKEN_LIFETIME_US   (10 * 1000 * 1000ULL)
#define AUTH_FAIL_ACK_GAP_US    (1000 * 1000ULL)
#define LOCATE_ON_US            (200 * 1000ULL)
#define LOCATE_PERIOD_US        (1000 * 1000ULL)

// Which flight modes each command is accepted in - the one table that
// decides it (docs/protocols.md 1.11). A command missing here is unknown.
#define M(mode) (1u << (mode))
static const struct {
    uint8_t command;
    uint8_t modes;
} ALLOWED[] = {
    { RL_COMMAND_PING,                M(CONFIG_MODE) | M(STANDBY_MODE) | M(ARMED_MODE) | M(RECOVERY_MODE) },
    { RL_COMMAND_REQUEST_STATUS,      M(CONFIG_MODE) | M(STANDBY_MODE) | M(ARMED_MODE) },
    { RL_COMMAND_REQUEST_ID,          M(CONFIG_MODE) | M(STANDBY_MODE) | M(ARMED_MODE) | M(RECOVERY_MODE) },
    { RL_COMMAND_ARM_REQUEST,         M(STANDBY_MODE) },
    { RL_COMMAND_ARM_CONFIRM,         M(STANDBY_MODE) },
    { RL_COMMAND_DISARM,              M(ARMED_MODE) },
    { RL_COMMAND_SET_RADIO,           M(STANDBY_MODE) | M(RECOVERY_MODE) },
    { RL_COMMAND_SET_BEACON_INTERVAL, M(RECOVERY_MODE) },
    { RL_COMMAND_LOCATE_BUZZER,       M(STANDBY_MODE) | M(RECOVERY_MODE) },
    { RL_COMMAND_CAMERA,              M(STANDBY_MODE) | M(ARMED_MODE) | M(RECOVERY_MODE) },
    { RL_COMMAND_RESET_SENSOR,        M(STANDBY_MODE) },
    { RL_COMMAND_GET_CONFIG,          M(STANDBY_MODE) },
    { RL_COMMAND_SET_CONFIG,          M(STANDBY_MODE) },
    { RL_COMMAND_SAVE_CONFIG,         M(STANDBY_MODE) },
    { RL_COMMAND_REBOOT,              M(STANDBY_MODE) },
};
#undef M

static cmd_auth_t auth;
static uint32_t arm_token = 0;
static uint64_t arm_token_at_us = 0;
static uint64_t last_auth_fail_ack_us = 0;
static bool     have_auth_fail_ack = false;

// REBOOT: restart this long after accepting it, so the ACK gets out first.
#define REBOOT_DELAY_US (2500 * 1000ULL)
static uint64_t reboot_at_us = 0;

static bool     locate_on = false;
static uint64_t locate_period_start_us = 0;
static bool     locate_beeping = false;

typedef struct {
    uint8_t result;
    uint8_t data_len;
    uint8_t data[8];
} exec_result_t;

// ---------------------------------------------------------------------------

static int allowed_modes(uint8_t command) {
    for (size_t i = 0; i < sizeof(ALLOWED) / sizeof(ALLOWED[0]); i++) {
        if (ALLOWED[i].command == command) return ALLOWED[i].modes;
    }
    return -1;
}

static int encode_ack(uint16_t ack_seq, uint8_t command, const exec_result_t *r, uint8_t *out, size_t cap) {
    rl_ack_t a;
    memset(&a, 0, sizeof(a));
    a.ack_seq = ack_seq;
    a.command = command;
    a.result = r->result;
    a.data_len = r->data_len;
    memcpy(a.data, r->data, r->data_len);
    return rl_ack_encode(&a, out, cap);
}

static void set_locate(bool on) {
    if (on == locate_on) return;
    locate_on = on;
    locate_beeping = false;
    buzzer_off();
    // The fault indicator also drives the buzzer - keep it out of the way
    // while locating, and give it back afterwards.
    status_indicator_set_buzzer_enabled(!on);
    locate_period_start_us = time_us_64();
}

static exec_result_t execute(uint8_t command, const uint8_t *args, uint8_t args_len) {
    exec_result_t r = { .result = RL_ACK_RESULT_OK, .data_len = 0 };
    uint64_t now = time_us_64();

    switch (command) {
        case RL_COMMAND_PING:
            break;

        case RL_COMMAND_REQUEST_STATUS:
            telemetry_request(RL_MSG_STATUS);
            break;

        case RL_COMMAND_REQUEST_ID:
            telemetry_request(RL_MSG_ID);
            break;

        case RL_COMMAND_ARM_REQUEST: {
            if (health_has_critical_fault()) {
                r.result = RL_ACK_RESULT_FAILED;
                break;
            }
            do { arm_token = get_rand_32(); } while (arm_token == 0);
            arm_token_at_us = now;
            rl_ack_arm_token_t t = { .token = arm_token };
            r.result = RL_ACK_RESULT_PENDING_CONFIRM;
            r.data_len = (uint8_t)rl_ack_arm_token_encode(&t, r.data, sizeof(r.data));
            break;
        }

        case RL_COMMAND_ARM_CONFIRM: {
            rl_args_arm_confirm_t a;
            bool fresh = arm_token != 0 && (now - arm_token_at_us) < ARM_TOKEN_LIFETIME_US;
            bool match = rl_args_arm_confirm_decode(&a, args, args_len) && fresh && a.token == arm_token;
            arm_token = 0; // single use, matched or not
            if (!match) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            } else if (health_has_critical_fault()) {
                r.result = RL_ACK_RESULT_FAILED;
            } else {
                set_flight_mode(ARMED_MODE);
            }
            break;
        }

        case RL_COMMAND_DISARM:
            set_flight_mode(STANDBY_MODE);
            break;

        case RL_COMMAND_SET_RADIO: {
            rl_args_set_radio_t a;
            if (!rl_args_set_radio_decode(&a, args, args_len) ||
                a.profile >= RADIO_PROFILE_COUNT || a.tx_power_dbm < 2 || a.tx_power_dbm > 20) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            } else if (!telemetry_commanded_radio(a.profile, a.tx_power_dbm)) {
                r.result = RL_ACK_RESULT_BUSY;
            }
            break;
        }

        case RL_COMMAND_SET_BEACON_INTERVAL: {
            rl_args_set_beacon_interval_t a;
            if (!rl_args_set_beacon_interval_decode(&a, args, args_len) || a.seconds < 1 || a.seconds > 3600) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            } else {
                telemetry_set_beacon_interval(a.seconds);
            }
            break;
        }

        case RL_COMMAND_LOCATE_BUZZER: {
            rl_args_on_off_t a;
            if (!rl_args_on_off_decode(&a, args, args_len)) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            } else {
                set_locate(a.on != 0);
            }
            break;
        }

        case RL_COMMAND_CAMERA: {
            rl_args_on_off_t a;
            if (!rl_args_on_off_decode(&a, args, args_len)) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            } else {
                camera_set(a.on != 0);
                cdc_printf("Camera %s (radio command)\n", a.on ? "ON" : "OFF");
            }
            break;
        }

        case RL_COMMAND_RESET_SENSOR: {
            rl_args_reset_sensor_t a;
            reset_sensor_t target;
            if (!rl_args_reset_sensor_decode(&a, args, args_len)) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
                break;
            }
            switch (a.sensor) {
                case RL_SENSOR_GNSS:  target = RESET_SENSOR_GNSS;  break;
                case RL_SENSOR_IMU:   target = RESET_SENSOR_IMU;   break;
                case RL_SENSOR_RADIO: target = RESET_SENSOR_RADIO; break;
                case RL_SENSOR_BARO:  target = RESET_SENSOR_BARO;  break;
                default:
                    r.result = RL_ACK_RESULT_BAD_ARGS;
                    return r;
            }
            if (!sensor_reset_trigger(target)) {
                r.result = RL_ACK_RESULT_FAILED;
            }
            break;
        }

        case RL_COMMAND_GET_CONFIG: {
            rl_args_get_config_t a;
            int n;
            if (!rl_args_get_config_decode(&a, args, args_len) || (n = fc_config_get_key(a.key, r.data)) < 0) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            } else {
                r.data_len = (uint8_t)n;
            }
            break;
        }

        case RL_COMMAND_SET_CONFIG: {
            rl_args_set_config_t a;
            if (!rl_args_set_config_decode(&a, args, args_len) || !fc_config_set_key(a.key, a.value, a.value_len)) {
                r.result = RL_ACK_RESULT_BAD_ARGS;
            }
            break;
        }

        case RL_COMMAND_SAVE_CONFIG:
            if (!fc_config_save()) {
                r.result = RL_ACK_RESULT_FAILED;
            }
            break;

        case RL_COMMAND_REBOOT:
            reboot_at_us = time_us_64() + REBOOT_DELAY_US;
            cdc_printf("Restart requested by radio - restarting in 2.5 s\n");
            break;

        default:
            r.result = RL_ACK_RESULT_UNKNOWN_COMMAND;
            break;
    }
    return r;
}

// ---------------------------------------------------------------------------

void uplink_init(void) {
    const fc_config_t *c = fc_config_active();
    cmd_auth_init(&auth, c->key_set ? c->auth_key : NULL, telemetry_session_nonce());
    if (!c->key_set) {
        cdc_printf("Uplink: no authentication key set - every radio command will be refused (CONFIG KEY)\n");
    }
}

void uplink_on_packet(const radio_packet_t *pkt) {
    if (!pkt->crc_ok) return;

    radio_frame_view_t v;
    radio_frame_status_t st = radio_frame_parse(pkt->data, pkt->len, &v);
    if (st == RADIO_FRAME_BAD_CRC) {
        telemetry_note_uplink_crc_error();
        return;
    }
    if (st != RADIO_FRAME_OK) return;

    // Steps 5-6: only uplink frames addressed to this vehicle.
    if (radio_frame_flags_dir(v.hdr.flags) != RADIO_FRAME_DIR_UP) return;
    if (v.hdr.vehicle_id != fc_config_active()->vehicle_id) return;

    if (v.hdr.type != RL_MSG_COMMAND) {
        telemetry_uplink_seen(pkt->rssi_dbm, pkt->snr_q4, false); // e.g. GROUND_ID
        return;
    }

    rl_command_t cmd;
    if (!rl_command_decode(&cmd, v.payload, v.payload_len)) return;
    // The MAC must be the very last thing in the frame: trailing bytes
    // after it wouldn't be authenticated, so COMMAND allows none.
    size_t exact = 1 + 1 + (size_t)cmd.args_len + CMD_AUTH_MAC_LEN;
    if (v.payload_len != exact) return;

    size_t covered_len = RADIO_FRAME_HEADER_SIZE + v.payload_len - CMD_AUTH_MAC_LEN;
    const uint8_t *cached = NULL;
    uint8_t cached_len = 0;
    cmd_auth_verdict_t verdict = cmd_auth_check(&auth, v.hdr.seq, pkt->data, covered_len, cmd.mac, &cached, &cached_len);

    uint8_t ack[RL_ACK_MAX_SIZE];
    uint64_t now = time_us_64();

    switch (verdict) {
        case CMD_AUTH_NO_KEY:
        case CMD_AUTH_BAD_MAC: {
            telemetry_uplink_seen(pkt->rssi_dbm, pkt->snr_q4, false);
            if (have_auth_fail_ack && now - last_auth_fail_ack_us < AUTH_FAIL_ACK_GAP_US) return;
            have_auth_fail_ack = true;
            last_auth_fail_ack_us = now;
            exec_result_t r = { .result = RL_ACK_RESULT_AUTH_FAILED, .data_len = 0 };
            int n = encode_ack(v.hdr.seq, cmd.command, &r, ack, sizeof(ack));
            if (n > 0) telemetry_queue_ack(ack, (uint8_t)n);
            return;
        }

        case CMD_AUTH_REPLAY:
            return;

        case CMD_AUTH_RETRY:
            telemetry_uplink_seen(pkt->rssi_dbm, pkt->snr_q4, true);
            telemetry_queue_ack(cached, cached_len);
            return;

        case CMD_AUTH_EXECUTE:
            break;
    }

    telemetry_uplink_seen(pkt->rssi_dbm, pkt->snr_q4, true);

    exec_result_t r;
    int modes = allowed_modes(cmd.command);
    if (modes < 0) {
        r = (exec_result_t){ .result = RL_ACK_RESULT_UNKNOWN_COMMAND, .data_len = 0 };
    } else if (!(modes & (1 << get_flight_mode()))) {
        r = (exec_result_t){ .result = RL_ACK_RESULT_REFUSED_STATE, .data_len = 0 };
    } else {
        r = execute(cmd.command, cmd.args, cmd.args_len);
    }

    int n = encode_ack(v.hdr.seq, cmd.command, &r, ack, sizeof(ack));
    if (n < 0) return;
    cmd_auth_record(&auth, v.hdr.seq, ack, (uint8_t)n);
    telemetry_queue_ack(ack, (uint8_t)n);

    cdc_printf("Uplink command 0x%02X seq %u -> result %u\n",
        (unsigned)cmd.command, (unsigned)v.hdr.seq, (unsigned)r.result);
}

void uplink_task(void) {
    uint64_t now = time_us_64();
    if (reboot_at_us != 0 && now >= reboot_at_us) {
        reboot_at_us = 0;
        if (get_flight_mode() == STANDBY_MODE) {      // not if it was armed meanwhile
            device_link_reboot_now();                // flushes the log first; never returns
        }
        cdc_printf("Restart cancelled - no longer in STANDBY\n");
    }
    if (!locate_on) return;

    uint64_t phase = (now - locate_period_start_us) % LOCATE_PERIOD_US;
    bool should_beep = phase < LOCATE_ON_US;
    if (should_beep != locate_beeping) {
        locate_beeping = should_beep;
        if (should_beep) {
            buzzer_set_frequency(BUZZER_RESONANT_FREQ_HZ);
            buzzer_on();
        } else {
            buzzer_off();
        }
    }
}
