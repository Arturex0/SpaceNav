#include "camera.h"
#include "usb_command.h"
#include "sensor_reset.h"
#include "radio_test.h"
#include "cdc_device.h"
#include "fc_config.h"
#include "telemetry.h"
#include "mode_manager.h"
#include "battery.h"
#include "baro.h"
#include "pad_reference.h"
#include "log.h"
#include "crash_report.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CMD_TOKEN_MAX 16

static const char *next_word(const char *p, char *out, size_t cap) {
    while (*p == ' ') p++;
    size_t n = 0;
    while (*p && *p != ' ') {
        if (n + 1 < cap) out[n++] = *p;
        p++;
    }
    out[n] = '\0';
    while (*p == ' ') p++;
    return p;
}

static bool parse_long(const char *s, long lo, long hi, long *out) {
    if (*s == '\0') return false;
    char *end;
    long v = strtol(s, &end, 10);
    if (*end != '\0' || v < lo || v > hi) return false;
    *out = v;
    return true;
}

static int hex_nibble(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void config_show(void) {
    const fc_config_t *a = fc_config_active();
    const fc_config_t *s = fc_config_staged();
    cdc_printf("Config (active / staged):\n");
    cdc_printf("  vehicle   %u / %u\n", (unsigned)a->vehicle_id, (unsigned)s->vehicle_id);
    cdc_printf("  callsign  %.10s / %.10s\n", a->callsign, s->callsign);
    cdc_printf("  key       %s / %s\n", a->key_set ? "set" : "NOT SET", s->key_set ? "set" : "NOT SET");
    cdc_printf("  beacon    %u s / %u s, power %d / %d dBm, rate %u / %u Hz, statusint %u / %u s\n",
        (unsigned)a->beacon_interval_s, (unsigned)s->beacon_interval_s,
        (int)a->tx_power_dbm, (int)s->tx_power_dbm,
        (unsigned)a->flight_rate_hz, (unsigned)s->flight_rate_hz,
        (unsigned)a->config_status_interval_s, (unsigned)s->config_status_interval_s);
    cdc_printf("  boot      %u\n", (unsigned)a->boot_count);
    if (memcmp(a, s, sizeof(*a)) != 0) {
        cdc_printf("  staged changes take effect after CONFIG SAVE and a reboot\n");
    }
}

// CONFIG SHOW | VEHICLE n | CALLSIGN x | KEY <64 hex>|CLEAR | BEACON s |
// POWER dbm | RATE hz | STATUSINT s | SAVE
static void config_command(const char *rest) {
    char sub[CMD_TOKEN_MAX];
    char arg[72];
    rest = next_word(rest, sub, sizeof(sub));
    next_word(rest, arg, sizeof(arg));

    if (get_flight_mode() != CONFIG_MODE && get_flight_mode() != STANDBY_MODE && strcmp(sub, "SHOW") != 0) {
        cdc_printf("Config changes refused - only in CONFIG or STANDBY\n");
        return;
    }

    fc_config_t *s = fc_config_staged();
    fc_config_t c = *s;
    long v;

    if (strcmp(sub, "SHOW") == 0 || sub[0] == '\0') {
        config_show();
        return;
    } else if (strcmp(sub, "VEHICLE") == 0 && parse_long(arg, 1, 254, &v)) {
        c.vehicle_id = (uint8_t)v;
    } else if (strcmp(sub, "CALLSIGN") == 0 && arg[0] && strlen(arg) <= FC_CALLSIGN_LEN) {
        memset(c.callsign, 0, sizeof(c.callsign));
        for (size_t i = 0; arg[i]; i++) c.callsign[i] = (char)toupper((unsigned char)arg[i]);
    } else if (strcmp(sub, "KEY") == 0 && strcmp(arg, "CLEAR") == 0) {
        memset(c.auth_key, 0, sizeof(c.auth_key));
        c.key_set = false;
    } else if (strcmp(sub, "KEY") == 0 && strlen(arg) == 2 * CMD_AUTH_KEY_LEN) {
        for (int i = 0; i < CMD_AUTH_KEY_LEN; i++) {
            int hi = hex_nibble(arg[2 * i]), lo = hex_nibble(arg[2 * i + 1]);
            if (hi < 0 || lo < 0) {
                cdc_printf("Key must be exactly 64 hex digits\n");
                return;
            }
            c.auth_key[i] = (uint8_t)((hi << 4) | lo);
        }
        c.key_set = true;
    } else if (strcmp(sub, "BEACON") == 0 && parse_long(arg, 1, 3600, &v)) {
        c.beacon_interval_s = (uint16_t)v;
    } else if (strcmp(sub, "POWER") == 0 && parse_long(arg, 2, 20, &v)) {
        c.tx_power_dbm = (int8_t)v;
    } else if (strcmp(sub, "RATE") == 0 && parse_long(arg, 1, 6, &v)) {
        c.flight_rate_hz = (uint8_t)v;
    } else if (strcmp(sub, "STATUSINT") == 0 && parse_long(arg, 0, 3600, &v)) {
        c.config_status_interval_s = (uint16_t)v;
    } else if (strcmp(sub, "SAVE") == 0) {
        cdc_printf(fc_config_save() ? "Config saved - reboot to apply\n" : "Config save FAILED\n");
        return;
    } else {
        cdc_printf("CONFIG SHOW | VEHICLE <1-254> | CALLSIGN <max 10> | KEY <64 hex>|CLEAR\n");
        cdc_printf("CONFIG BEACON <1-3600 s> | POWER <2-20> | RATE <1-6 Hz> | STATUSINT <0-3600 s> | SAVE\n");
        return;
    }

    *s = c;
    cdc_printf("Staged - CONFIG SAVE then reboot to apply\n");
}

static bool mode_from_name(const char *name, enum FlightMode *out) {
    static const struct { const char *name; enum FlightMode mode; } MODES[] = {
        { "CONFIG", CONFIG_MODE }, { "STANDBY", STANDBY_MODE }, { "ARMED", ARMED_MODE },
        { "ASCENT", ASCENT_MODE }, { "DESCENT", DESCENT_MODE }, { "RECOVERY", RECOVERY_MODE },
    };
    for (size_t i = 0; i < sizeof(MODES) / sizeof(MODES[0]); i++) {
        if (strcmp(MODES[i].name, name) == 0) {
            *out = MODES[i].mode;
            return true;
        }
    }
    return false;
}

// Flight computer command set. More commands add another branch here,
// not a new parser.
void usb_command_handle_line(const char *line) {
    const char *rest;

    if ((rest = usb_command_match(line, "RADIO")) != NULL) {
        radio_test_command(rest);
        return;
    }

    if ((rest = usb_command_match(line, "CONFIG")) != NULL) {
        config_command(rest);
        return;
    }

    if (usb_command_match(line, "BATT") != NULL) {
        battery_print_status();
        return;
    }

    // BARO: status. BARO ZERO: snap the pad reference to the current
    // pressure (ground only - in flight the reference is frozen).
    if ((rest = usb_command_match(line, "BARO")) != NULL) {
        char arg[CMD_TOKEN_MAX];
        next_word(rest, arg, sizeof(arg));
        if (strcmp(arg, "ZERO") == 0) {
            if (get_flight_mode() != CONFIG_MODE && get_flight_mode() != STANDBY_MODE) {
                cdc_printf("BARO ZERO refused - only in CONFIG or STANDBY\n");
                return;
            }
            baro_zero_ground_reference();
            cdc_printf("Barometer reference set to the current pressure\n");
        } else if (arg[0] != '\0') {
            cdc_printf("BARO | BARO ZERO\n");
            return;
        }
        baro_print_status();
        pad_reference_print();
        return;
    }

    // LOG: the flight log (docs/console.md#log-the-flight-log). Anything
    // that changes it is ground-only (CONFIG or STANDBY).
    if ((rest = usb_command_match(line, "LOG")) != NULL) {
        char sub[CMD_TOKEN_MAX], arg[CMD_TOKEN_MAX];
        rest = next_word(rest, sub, sizeof(sub));
        next_word(rest, arg, sizeof(arg));
        bool ground = get_flight_mode() == CONFIG_MODE || get_flight_mode() == STANDBY_MODE;
        char *end = NULL;
        unsigned long id = strtoul(arg, &end, 10);
        bool have_id = arg[0] && end && *end == '\0' && id > 0;

        if (sub[0] == '\0' || strcmp(sub, "STATUS") == 0) { log_print_status(); return; }
        if (strcmp(sub, "LIST") == 0) { log_print_list(); return; }
        if (!ground) { cdc_printf("LOG %s refused - only in CONFIG or STANDBY\n", sub); return; }
        if (strcmp(sub, "DELETE") == 0 && strcmp(arg, "BENCH") == 0) { log_cmd_delete_unkept(); return; }
        if (strcmp(sub, "DELETE") == 0 && have_id) { log_cmd_delete((uint32_t)id); return; }
        if (strcmp(sub, "KEEP") == 0 && have_id) { log_cmd_keep((uint32_t)id, true); return; }
        if (strcmp(sub, "UNKEEP") == 0 && have_id) { log_cmd_keep((uint32_t)id, false); return; }
        if (strcmp(sub, "FORMAT") == 0) { log_cmd_format(strcmp(arg, "CONFIRM") == 0); return; }
        if (strcmp(sub, "BUSTEST") == 0) { log_cmd_bustest(); return; }
        cdc_printf("LOG [STATUS] | LIST | DELETE <id> | DELETE BENCH | KEEP <id> | UNKEEP <id> | FORMAT | BUSTEST\n");
        return;
    }

    if ((rest = usb_command_match(line, "CAMERA")) != NULL) {
        char arg[CMD_TOKEN_MAX];
        next_word(rest, arg, sizeof(arg));
        if (strcmp(arg, "ON") == 0) camera_set(true);
        else if (strcmp(arg, "OFF") == 0) camera_set(false);
        else if (arg[0] != '\0' && strcmp(arg, "STATUS") != 0) {
            cdc_printf("CAMERA ON | OFF | STATUS\n");
            return;
        }
        cdc_printf("Camera: %s (GPIO%d %s)\n", camera_is_on() ? "ON" : "OFF", CAMERA_PIN, camera_is_on() ? "high" : "low");
        return;
    }

    if (usb_command_match(line, "CRASH") != NULL) {
        crash_report_show();
        return;
    }

    if ((rest = usb_command_match(line, "TELEM")) != NULL) {
        char arg[CMD_TOKEN_MAX];
        next_word(rest, arg, sizeof(arg));
        if (strcmp(arg, "ON") == 0) telemetry_set_enabled(true);
        else if (strcmp(arg, "OFF") == 0) telemetry_set_enabled(false);
        else if (strcmp(arg, "STATUS") != 0 && arg[0] != '\0') {
            cdc_printf("TELEM ON | OFF | STATUS\n");
            return;
        }
        telemetry_print_status();
        return;
    }

    // Bench testing only: forces a flight state so the downlink schedule,
    // profile switching and recovery beacon can be exercised on the ground.
    // Bypasses every flight-logic check, including the arm gate.
    if ((rest = usb_command_match(line, "MODE")) != NULL) {
        char arg[CMD_TOKEN_MAX];
        next_word(rest, arg, sizeof(arg));
        enum FlightMode m;
        if (!mode_from_name(arg, &m)) {
            cdc_printf("MODE CONFIG|STANDBY|ARMED|ASCENT|DESCENT|RECOVERY (bench testing only)\n");
            return;
        }
        set_flight_mode(m);
        cdc_printf("Flight mode forced to %s - bench testing only\n", arg);
        return;
    }

    char cmd[CMD_TOKEN_MAX] = {0};
    char arg[CMD_TOKEN_MAX] = {0};
    int matched = sscanf(line, "%15s %15s", cmd, arg);

    if (matched == 2 && strcmp(cmd, "RESET") == 0) {
        reset_sensor_t sensor;
        if (sensor_reset_from_name(arg, &sensor)) {
            sensor_reset_trigger(sensor);
        } else {
            cdc_printf("Unknown sensor: %s\n", arg);
        }
        return;
    }

    cdc_printf("Unknown command: %s\n", line);
}
