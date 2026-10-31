#include "radio_test.h"
#include "radio.h"
#include "cdc_device.h"

#include "pico/time.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BEACON_TAG              "SNTEST,"
#define BEACON_TAG_LEN          (sizeof(BEACON_TAG) - 1)
#define BEACON_MIN_INTERVAL_MS  50
#define BEACON_MAX_INTERVAL_MS  600000
#define WINDOW_MAX_MS           60000
#define RX_PRINT_MAX            64   // printable preview length for non-test packets
#define TOKEN_MAX               16

static uint32_t beacon_interval_ms = 0; // 0 = off
static uint64_t next_beacon_us = 0;
static uint32_t beacon_seq = 0;

// Completion report for a transmission this module started.
static bool     tx_pending = false;
static bool     tx_pending_is_beacon = false;
static uint32_t tx_pending_seq = 0;
static uint32_t tx_done_baseline = 0;

// Receive-side loss tracking for test beacons.
static bool     rx_have_seq = false;
static uint32_t rx_next_seq = 0;
static uint32_t rx_received = 0;
static uint32_t rx_lost = 0;

static bool (*gate)(void) = NULL;

void radio_test_set_gate(bool (*allowed)(void)) {
    gate = allowed;
}

static bool test_allowed(void) {
    return gate == NULL || gate();
}

// Copies the next space-separated word into `out` and returns the
// position just after it.
static const char *next_token(const char *p, char *out, size_t out_len) {
    while (*p == ' ') p++;

    size_t n = 0;
    while (*p != '\0' && *p != ' ') {
        if (n + 1 < out_len) {
            out[n++] = *p;
        }
        p++;
    }
    out[n] = '\0';
    return p;
}

static bool parse_long(const char *s, long min, long max, long *out) {
    if (*s == '\0') return false;

    char *end;
    long v = strtol(s, &end, 10);
    if (*end != '\0' || v < min || v > max) return false;

    *out = v;
    return true;
}

static void reset_rx_tracking(void) {
    rx_have_seq = false;
    rx_next_seq = 0;
    rx_received = 0;
    rx_lost = 0;
}

static void mark_tx_pending(bool is_beacon, uint32_t seq) {
    tx_pending = true;
    tx_pending_is_beacon = is_beacon;
    tx_pending_seq = seq;
    tx_done_baseline = radio_get_stats()->tx_done;
}

static void print_usage(void) {
    cdc_printf("RADIO STATUS | TX <text> | BEACON <ms>|OFF | MODE STANDBY|LISTEN|SLEEP\n");
    cdc_printf("RADIO WINDOW <ms> | PROFILE FLIGHT|BEACON | POWER <2-20>\n");
}

void radio_test_command(const char *args) {
    char sub[TOKEN_MAX];
    char arg[TOKEN_MAX];
    const char *rest = next_token(args, sub, sizeof(sub));

    if (strcmp(sub, "STATUS") == 0) {
        radio_print_status();
        if (beacon_interval_ms > 0) {
            cdc_printf("  test beacon: every %lu ms, next seq %lu\n",
                (unsigned long)beacon_interval_ms, (unsigned long)beacon_seq);
        }
        return;
    }

    if (sub[0] == '\0') {
        print_usage();
        return;
    }

    if (!test_allowed()) {
        cdc_printf("Radio command refused - not permitted right now\n");
        return;
    }

    if (strcmp(sub, "TX") == 0) {
        while (*rest == ' ') rest++;
        size_t len = strlen(rest);
        if (len == 0) {
            cdc_printf("Usage: RADIO TX <text>\n");
            return;
        }
        if (len > SX127X_MAX_PAYLOAD) len = SX127X_MAX_PAYLOAD;

        if (radio_send((const uint8_t *)rest, (uint8_t)len)) {
            mark_tx_pending(false, 0);
            cdc_printf("TX %u bytes, calculated airtime %lu us\n",
                (unsigned)len, (unsigned long)radio_time_on_air_us((uint8_t)len));
        } else {
            cdc_printf("TX refused - radio %s\n", radio_state_name(radio_get_state()));
        }
        return;
    }

    if (strcmp(sub, "BEACON") == 0) {
        next_token(rest, arg, sizeof(arg));
        long ms;

        if (strcmp(arg, "OFF") == 0) {
            beacon_interval_ms = 0;
            cdc_printf("Test beacon off (%lu sent)\n", (unsigned long)beacon_seq);
        } else if (parse_long(arg, BEACON_MIN_INTERVAL_MS, BEACON_MAX_INTERVAL_MS, &ms)) {
            beacon_interval_ms = (uint32_t)ms;
            next_beacon_us = time_us_64();
            // Typical beacon is ~20 bytes - only a warning: sending
            // back-to-back is a legitimate continuous-TX test.
            uint32_t toa_ms = radio_time_on_air_us(20) / 1000;
            cdc_printf("Test beacon every %ld ms (airtime ~%lu ms per packet)%s\n", ms,
                (unsigned long)toa_ms, (uint32_t)ms <= toa_ms ? " - back-to-back" : "");
        } else {
            cdc_printf("Usage: RADIO BEACON <%d-%d ms>|OFF\n", BEACON_MIN_INTERVAL_MS, BEACON_MAX_INTERVAL_MS);
        }
        return;
    }

    if (strcmp(sub, "MODE") == 0) {
        next_token(rest, arg, sizeof(arg));

        if (strcmp(arg, "STANDBY") == 0) {
            radio_set_rest_mode(RADIO_REST_STANDBY);
        } else if (strcmp(arg, "LISTEN") == 0) {
            reset_rx_tracking();
            radio_set_rest_mode(RADIO_REST_LISTEN);
        } else if (strcmp(arg, "SLEEP") == 0) {
            radio_set_rest_mode(RADIO_REST_SLEEP);
        } else {
            cdc_printf("Usage: RADIO MODE STANDBY|LISTEN|SLEEP\n");
            return;
        }
        cdc_printf("Radio rest mode %s (radio %s)\n", arg, radio_state_name(radio_get_state()));
        return;
    }

    if (strcmp(sub, "WINDOW") == 0) {
        next_token(rest, arg, sizeof(arg));
        long ms;

        if (!parse_long(arg, 1, WINDOW_MAX_MS, &ms)) {
            cdc_printf("Usage: RADIO WINDOW <1-%d ms>\n", WINDOW_MAX_MS);
            return;
        }

        uint32_t effective = radio_open_rx_window((uint32_t)ms);
        if (effective > 0) {
            cdc_printf("RX window open for %lu ms\n", (unsigned long)effective);
        } else {
            cdc_printf("RX window refused - radio %s\n", radio_state_name(radio_get_state()));
        }
        return;
    }

    if (strcmp(sub, "PROFILE") == 0) {
        next_token(rest, arg, sizeof(arg));
        radio_profile_t p;

        if (!radio_profile_from_name(arg, &p)) {
            cdc_printf("Usage: RADIO PROFILE FLIGHT|BEACON\n");
            return;
        }

        if (radio_set_profile(p)) {
            cdc_printf("Radio profile %s\n", radio_profile_name(p));
        } else {
            cdc_printf("Profile change refused - radio %s\n", radio_state_name(radio_get_state()));
        }
        return;
    }

    if (strcmp(sub, "POWER") == 0) {
        next_token(rest, arg, sizeof(arg));
        long dbm;

        if (!parse_long(arg, 2, 20, &dbm)) {
            cdc_printf("Usage: RADIO POWER <2-20 dBm>\n");
            return;
        }

        if (radio_set_tx_power((int8_t)dbm)) {
            cdc_printf("Radio TX power %ld dBm%s\n", dbm,
                dbm > 17 ? " - PA rated for 1% duty cycle above 17 dBm" : "");
        } else {
            cdc_printf("Power change refused - radio %s\n", radio_state_name(radio_get_state()));
        }
        return;
    }

    print_usage();
}

// Parses the sequence number out of an "SNTEST,<seq>,..." payload. The
// payload isn't NUL-terminated, so this never reads past `len`.
static bool parse_beacon_seq(const uint8_t *data, uint8_t len, uint32_t *seq) {
    if (len <= BEACON_TAG_LEN || memcmp(data, BEACON_TAG, BEACON_TAG_LEN) != 0) {
        return false;
    }

    uint64_t value = 0;
    int digits = 0;
    for (uint8_t i = BEACON_TAG_LEN; i < len && data[i] != ','; i++) {
        if (data[i] < '0' || data[i] > '9' || digits >= 10) {
            return false;
        }
        value = value * 10 + (uint64_t)(data[i] - '0');
        digits++;
    }

    if (digits == 0 || value > UINT32_MAX) {
        return false;
    }

    *seq = (uint32_t)value;
    return true;
}

static void print_packet(const radio_packet_t *pkt) {
    double snr = (double)pkt->snr_q4 / 4.0;
    uint32_t seq;

    if (parse_beacon_seq(pkt->data, pkt->len, &seq)) {
        if (!rx_have_seq || seq < rx_next_seq) {
            // First beacon heard, or the sender restarted its sequence.
            if (rx_have_seq) {
                cdc_printf("Beacon sequence restarted\n");
            }
            rx_have_seq = true;
            rx_received = 0;
            rx_lost = 0;
        } else {
            rx_lost += seq - rx_next_seq;
        }
        rx_received++;
        rx_next_seq = seq + 1;

        uint32_t total = rx_received + rx_lost;
        uint32_t loss_permille = (uint32_t)(((uint64_t)rx_lost * 1000) / total);

        cdc_printf("RX seq=%lu rssi=%d snr=%.2f ferr=%ld lost=%lu/%lu (%lu.%lu%%)\n",
            (unsigned long)seq, (int)pkt->rssi_dbm, snr, (long)pkt->freq_error_hz,
            (unsigned long)rx_lost, (unsigned long)total,
            (unsigned long)(loss_permille / 10), (unsigned long)(loss_permille % 10));
        return;
    }

    char preview[RX_PRINT_MAX + 1];
    uint8_t n = pkt->len < RX_PRINT_MAX ? pkt->len : RX_PRINT_MAX;
    for (uint8_t i = 0; i < n; i++) {
        uint8_t c = pkt->data[i];
        preview[i] = (c >= 0x20 && c <= 0x7E) ? (char)c : '.';
    }
    preview[n] = '\0';

    cdc_printf("RX %u B rssi=%d snr=%.2f ferr=%ld \"%s\"%s\n",
        (unsigned)pkt->len, (int)pkt->rssi_dbm, snr, (long)pkt->freq_error_hz,
        preview, pkt->len > RX_PRINT_MAX ? "..." : "");
}

void radio_test_task(void) {
    uint64_t now = time_us_64();

    // Report completion of a transmission started here. If the radio left
    // TX any other way (timeout, recovery), radio.c has already said so.
    if (tx_pending) {
        const radio_stats_t *s = radio_get_stats();
        if (s->tx_done != tx_done_baseline) {
            tx_pending = false;
            if (tx_pending_is_beacon) {
                cdc_printf("TX seq=%lu %lu us (calculated %lu us)\n", (unsigned long)tx_pending_seq,
                    (unsigned long)s->last_tx_measured_us, (unsigned long)s->last_tx_airtime_us);
            } else {
                cdc_printf("TX done %lu us (calculated %lu us)\n",
                    (unsigned long)s->last_tx_measured_us, (unsigned long)s->last_tx_airtime_us);
            }
        } else if (radio_get_state() != RADIO_STATE_TX) {
            tx_pending = false;
        }
    }

    if (beacon_interval_ms > 0) {
        if (!test_allowed()) {
            beacon_interval_ms = 0;
            cdc_printf("Test beacon stopped - no longer permitted\n");
        } else if (now >= next_beacon_us && !tx_pending && radio_is_ready()) {
            char buf[40];
            int len = snprintf(buf, sizeof(buf), BEACON_TAG "%lu,%lu",
                (unsigned long)beacon_seq, (unsigned long)(now / 1000));

            if (len > 0 && (size_t)len < sizeof(buf) && radio_send((const uint8_t *)buf, (uint8_t)len)) {
                mark_tx_pending(true, beacon_seq);
                beacon_seq++;
                next_beacon_us = now + (uint64_t)beacon_interval_ms * 1000;
            }
        }
    }

    // Static, not on the stack - it's ~270 bytes and core0 only has the
    // SDK's default 2KB stack.
    static radio_packet_t pkt;
    while (radio_receive(&pkt)) {
        print_packet(&pkt);
    }
}
