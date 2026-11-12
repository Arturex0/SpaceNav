#include "radio.h"
#include "health.h"
#include "event_log.h"
#include "cdc_device.h"

#include "pico/stdlib.h"
#include "pico/time.h"

#include <stdio.h>
#include <string.h>

// Fallback IRQ poll rate while waiting on the modem. DIO0/DIO1 short-cut
// it when wired, so this only bounds the worst-case latency.
#define RADIO_POLL_INTERVAL_US          1000

// Register watchdog period while resting - catches a chip that was
// silently reset back to FSK defaults by a brown-out or ESD hit.
#define RADIO_VERIFY_INTERVAL_US        (5 * 1000 * 1000ULL)

// Delay between background recovery attempts once a recovery has failed.
#define RADIO_RECOVERY_RETRY_US         (2 * 1000 * 1000ULL)

// TX deadline = time on air * 1.25 + this. Startup (PLL lock, PA ramp) is
// well under a millisecond, so anything past this is a genuinely stuck chip.
#define RADIO_TX_TIMEOUT_MARGIN_US      20000

// RX window safety deadline on top of the window itself plus a maximum
// length packet - the modem should always raise RxDone or RxTimeout first.
#define RADIO_RX_WINDOW_MARGIN_US       20000

// TX timeouts in a row (with the config still reading back fine) before a
// hardware reset is forced anyway. A config mismatch forces it at once.
#define RADIO_MAX_CONSECUTIVE_TX_FAILURES 3

#define RADIO_RX_QUEUE_LEN              4

// +17dBm is the highest PA_BOOST setting the SX127x is rated to run
// continuously; +18..20 is 1% duty cycle only.
#define RADIO_DEFAULT_TX_POWER_DBM      17
#define RADIO_SELFTEST_TX_POWER_DBM     2

#define RADIO_SYMB_TIMEOUT_MIN          4
#define RADIO_SYMB_TIMEOUT_MAX          1023

// Both profiles share frequency and sync word, so a ground station only
// has to track SF/BW when the flight computer switches between them.
// tx_power_dbm here is only the boot default - radio_set_tx_power()
// overrides it for every profile.
static const sx127x_config_t PROFILES[RADIO_PROFILE_COUNT] = {
    [RADIO_PROFILE_FLIGHT] = {
        .frequency_hz      = 434000000,
        .spreading_factor  = 9,
        .bandwidth         = SX127X_BW_250_KHZ,
        .coding_rate_denom = 5,
        .preamble_len      = 8,
        .sync_word         = 0x12,
        .tx_power_dbm      = RADIO_DEFAULT_TX_POWER_DBM,
        .crc_on            = true,
    },
    [RADIO_PROFILE_BEACON] = {
        .frequency_hz      = 434000000,
        .spreading_factor  = 11,
        .bandwidth         = SX127X_BW_125_KHZ,
        .coding_rate_denom = 5,
        .preamble_len      = 8,
        .sync_word         = 0x12,
        .tx_power_dbm      = RADIO_DEFAULT_TX_POWER_DBM,
        .crc_on            = true,
    },
};

static const char *const PROFILE_NAMES[RADIO_PROFILE_COUNT] = {
    [RADIO_PROFILE_FLIGHT] = "FLIGHT",
    [RADIO_PROFILE_BEACON] = "BEACON",
};

typedef enum {
    RECOVERY_RESET_ASSERTED,
    RECOVERY_RESET_SETTLING,
} recovery_phase_t;

static sx127x_t dev;
static bool hw_initialized = false;

static radio_state_t   state        = RADIO_STATE_FAULT;
static radio_rest_t    rest_mode    = RADIO_REST_STANDBY;
static radio_profile_t profile      = RADIO_PROFILE_FLIGHT;
static int8_t          tx_power_dbm = RADIO_DEFAULT_TX_POWER_DBM;
static radio_stats_t   stats;

static uint64_t last_poll_us     = 0;
static uint64_t next_verify_us   = 0;
static uint64_t next_recovery_us = 0;
static uint64_t deadline_us      = 0;   // TX deadline, RX window deadline, or recovery phase deadline
static uint64_t tx_start_us      = 0;

static recovery_phase_t recovery_phase = RECOVERY_RESET_ASSERTED;
static uint8_t consecutive_tx_failures = 0;

// True while inside a streak of failures that has already been reported -
// keeps a missing/dead radio from printing and logging every retry.
static bool failure_reported = false;

static radio_packet_t rx_queue[RADIO_RX_QUEUE_LEN];
static uint8_t rx_head  = 0;
static uint8_t rx_count = 0;

static bool forward_bad = false;

static void begin_recovery(uint64_t now, const char *reason);

// ---------------------------------------------------------------------------
// Helpers

static const char *status_name(sx127x_status_t st) {
    switch (st) {
        case SX127X_OK:                return "OK";
        case SX127X_ERR_BAD_PARAM:     return "BAD_PARAM";
        case SX127X_ERR_NOT_FOUND:     return "NOT_FOUND";
        case SX127X_ERR_MODE:          return "MODE";
        case SX127X_ERR_VERIFY:        return "VERIFY";
        case SX127X_ERR_NOT_CONFIGURED: return "NOT_CONFIGURED";
    }
    return "UNKNOWN";
}

// Same tagged-line convention as FAULT/RESET: timestamp first. Whether it
// persists is up to the board's event log (see event_log.h).
static void log_radio_event(const char *event, const char *detail) {
    char line[64];
    int len = snprintf(line, sizeof(line), "RADIO,%llu,%s,%s\n",
        (unsigned long long)time_us_64(), event, detail);
    if (len > 0 && (size_t)len < sizeof(line)) {
        event_log_write(line, (size_t)len);
    }
}

static void build_config(sx127x_config_t *cfg) {
    *cfg = PROFILES[profile];
    cfg->tx_power_dbm = tx_power_dbm;
}

static bool is_ready_state(radio_state_t s) {
    return s == RADIO_STATE_IDLE || s == RADIO_STATE_SLEEP || s == RADIO_STATE_LISTEN;
}

static radio_state_t state_for_rest(radio_rest_t rest) {
    switch (rest) {
        case RADIO_REST_LISTEN: return RADIO_STATE_LISTEN;
        case RADIO_REST_SLEEP:  return RADIO_STATE_SLEEP;
        case RADIO_REST_STANDBY:
        default:                return RADIO_STATE_IDLE;
    }
}

static sx127x_mode_t expected_chip_mode(radio_state_t s) {
    switch (s) {
        case RADIO_STATE_LISTEN: return SX127X_MODE_RX_CONT;
        case RADIO_STATE_SLEEP:  return SX127X_MODE_SLEEP;
        default:                 return SX127X_MODE_STANDBY;
    }
}

// Rate-limits SPI polling: a DIO line going high polls immediately,
// otherwise at most once per RADIO_POLL_INTERVAL_US.
static bool poll_due(uint64_t now) {
    if (sx127x_dio_pending(&dev) || now - last_poll_us >= RADIO_POLL_INTERVAL_US) {
        last_poll_us = now;
        return true;
    }
    return false;
}

// Puts the chip into whatever the rest mode says and marks the radio ready.
static void enter_rest(uint64_t now) {
    switch (rest_mode) {
        case RADIO_REST_LISTEN:
            if (sx127x_receive_continuous(&dev) != SX127X_OK) {
                begin_recovery(now, "LISTEN_START");
                return;
            }
            break;
        case RADIO_REST_SLEEP:
            sx127x_set_mode(&dev, SX127X_MODE_SLEEP);
            break;
        case RADIO_REST_STANDBY:
        default:
            sx127x_set_mode(&dev, SX127X_MODE_STANDBY);
            break;
    }

    state = state_for_rest(rest_mode);
    last_poll_us = now;
}

// ---------------------------------------------------------------------------
// Fault handling / recovery

static void enter_fault(uint64_t now) {
    health_report_fault(FAULT_RADIO_0);
    state = RADIO_STATE_FAULT;
    next_recovery_us = now + RADIO_RECOVERY_RETRY_US;
}

// Starts a non-blocking hardware reset + reconfigure. Returns at once;
// recovery_step() finishes it over the following radio_task() calls.
static void begin_recovery(uint64_t now, const char *reason) {
    stats.recoveries_started++;

    if (!failure_reported) {
        cdc_printf("Radio recovery started (%s)\n", reason);
        log_radio_event("RECOVERY_START", reason);
    }

    sx127x_reset_assert(&dev);
    recovery_phase = RECOVERY_RESET_ASSERTED;
    deadline_us = now + SX127X_RESET_PULSE_US;
    state = RADIO_STATE_RECOVERING;
}

static void recovery_step(uint64_t now) {
    if (now < deadline_us) return;

    if (recovery_phase == RECOVERY_RESET_ASSERTED) {
        sx127x_reset_release(&dev);
        recovery_phase = RECOVERY_RESET_SETTLING;
        deadline_us = now + SX127X_RESET_SETTLE_US;
        return;
    }

    uint8_t version = 0;
    sx127x_status_t st = sx127x_probe(&dev, &version);
    if (st == SX127X_OK) {
        sx127x_config_t cfg;
        build_config(&cfg);
        st = sx127x_configure(&dev, &cfg);
    }

    if (st == SX127X_OK) {
        stats.recoveries_ok++;
        consecutive_tx_failures = 0;
        failure_reported = false;
        cdc_printf("Radio recovered\n");
        log_radio_event("RECOVERY_OK", PROFILE_NAMES[profile]);
        health_clear_fault(FAULT_RADIO_0);
        next_verify_us = now + RADIO_VERIFY_INTERVAL_US;
        enter_rest(now);
        return;
    }

    stats.recovery_failures++;
    if (!failure_reported) {
        cdc_printf("Radio recovery failed: %s (version reg 0x%02X) - retrying every %lus\n",
            status_name(st), (unsigned)version, (unsigned long)(RADIO_RECOVERY_RETRY_US / 1000000ULL));
        log_radio_event("RECOVERY_FAIL", status_name(st));
        failure_reported = true;
    }
    enter_fault(now);
}

// Full blocking bring-up shared by radio_init() and radio_reinit().
// Leaves the chip configured in standby (state IDLE) on success, or the
// radio in FAULT with a retry scheduled on failure.
static bool bring_up_blocking(void) {
    sx127x_reset(&dev);

    uint8_t version = 0;
    sx127x_status_t st = sx127x_probe(&dev, &version);
    if (st == SX127X_OK) {
        sx127x_config_t cfg;
        build_config(&cfg);
        st = sx127x_configure(&dev, &cfg);
    }

    uint64_t now = time_us_64();
    consecutive_tx_failures = 0;

    if (st != SX127X_OK) {
        cdc_printf("Radio bring-up failed: %s (version reg 0x%02X)\n", status_name(st), (unsigned)version);
        log_radio_event("INIT_FAIL", status_name(st));
        failure_reported = true;
        enter_fault(now);
        return false;
    }

    failure_reported = false;
    next_verify_us = now + RADIO_VERIFY_INTERVAL_US;
    state = RADIO_STATE_IDLE;
    return true;
}

// Short transmission at minimum power - proves the PA, the FIFO path and
// the TxDone IRQ actually work, which register readback alone can't.
// Blocking, POST only. Leaves the chip in standby at the real TX power.
static bool self_test(void) {
    static const uint8_t payload[] = "SPACENAV RADIO POST";
    const uint8_t len = (uint8_t)(sizeof(payload) - 1); // no terminator on air

    if (sx127x_set_tx_power(&dev, RADIO_SELFTEST_TX_POWER_DBM) != SX127X_OK) {
        return false;
    }

    uint32_t toa = sx127x_time_on_air_us(&dev.config, len);
    bool done = false;
    uint64_t start = time_us_64();

    if (sx127x_transmit_start(&dev, payload, len) == SX127X_OK) {
        uint64_t deadline = start + toa + toa / 4 + RADIO_TX_TIMEOUT_MARGIN_US;
        while (time_us_64() < deadline) {
            if (sx127x_get_irq_flags(&dev) & SX127X_IRQ_TX_DONE) {
                done = true;
                break;
            }
            sleep_us(200);
        }
    }

    uint64_t measured = time_us_64() - start;

    // Back to a known state whether or not it finished.
    sx127x_set_mode(&dev, SX127X_MODE_STANDBY);
    sx127x_clear_irq_flags(&dev, SX127X_IRQ_ALL);
    bool restored = sx127x_set_tx_power(&dev, tx_power_dbm) == SX127X_OK;

    if (done) {
        cdc_printf("Radio self-test TX: %lu us (calculated %lu us)\n",
            (unsigned long)measured, (unsigned long)toa);
    } else {
        cdc_printf("Radio self-test TX: no TxDone within %lu us\n", (unsigned long)measured);
    }

    return done && restored;
}

// ---------------------------------------------------------------------------
// Event servicing

static void handle_rx_done(uint8_t flags, uint64_t now) {
    sx127x_clear_irq_flags(&dev, flags);

    bool crc_error = (flags & SX127X_IRQ_CRC_ERROR) != 0;
    if (crc_error) {
        stats.rx_crc_errors++;
        if (!forward_bad) return;
    }

    if (rx_count >= RADIO_RX_QUEUE_LEN) {
        stats.rx_dropped++;
        return;
    }

    radio_packet_t *slot = &rx_queue[(rx_head + rx_count) % RADIO_RX_QUEUE_LEN];
    sx127x_rx_info_t info;
    uint8_t n = sx127x_read_packet(&dev, slot->data, (uint8_t)sizeof(slot->data), &info);

    // A header that claims "no CRC" means the modem never checked the
    // payload at all - possibly a corrupted header, possibly another
    // system's traffic. Either way the data can't be trusted.
    bool no_crc = dev.config.crc_on && !info.crc_present;
    if (no_crc) {
        stats.rx_no_crc++;
        if (!forward_bad) return;
    }

    slot->len           = n;
    slot->rssi_dbm      = info.rssi_dbm;
    slot->snr_q4        = info.snr_q4;
    slot->freq_error_hz = info.freq_error_hz;
    slot->rx_time_us    = now;
    slot->profile       = (uint8_t)profile;
    slot->crc_ok        = !crc_error && !no_crc;
    rx_count++;

    if (!slot->crc_ok) return; // forwarded for diagnostics only - not a valid packet

    stats.rx_packets++;
    stats.last_rssi_dbm      = info.rssi_dbm;
    stats.last_snr_q4        = info.snr_q4;
    stats.last_freq_error_hz = info.freq_error_hz;
}

static void handle_tx_timeout(uint64_t now) {
    stats.tx_timeouts++;
    consecutive_tx_failures++;

    sx127x_set_mode(&dev, SX127X_MODE_STANDBY);
    sx127x_clear_irq_flags(&dev, SX127X_IRQ_ALL);

    char detail[8];
    snprintf(detail, sizeof(detail), "%u", (unsigned)consecutive_tx_failures);
    cdc_printf("Radio TX timeout (%s in a row)\n", detail);
    log_radio_event("TX_TIMEOUT", detail);

    if (sx127x_verify_config(&dev) != SX127X_OK) {
        stats.config_mismatches++;
        begin_recovery(now, "TX_TIMEOUT_CONFIG");
    } else if (consecutive_tx_failures >= RADIO_MAX_CONSECUTIVE_TX_FAILURES) {
        begin_recovery(now, "TX_TIMEOUT_REPEATED");
    } else {
        enter_rest(now);
    }
}

static void service_tx(uint64_t now) {
    bool timed_out = now >= deadline_us;

    // On the deadline, always take one last look before calling it.
    if (timed_out || poll_due(now)) {
        uint8_t flags = sx127x_get_irq_flags(&dev);

        if (flags & SX127X_IRQ_TX_DONE) {
            sx127x_clear_irq_flags(&dev, flags);
            stats.tx_done++;
            stats.last_tx_measured_us = (uint32_t)(now - tx_start_us);
            consecutive_tx_failures = 0;
            health_clear_fault(FAULT_RADIO_0);
            enter_rest(now);
            return;
        }

        if (timed_out) {
            handle_tx_timeout(now);
        }
    }
}

static void service_listen(uint64_t now) {
    if (!poll_due(now)) return;

    uint8_t flags = sx127x_get_irq_flags(&dev);
    if (flags & SX127X_IRQ_RX_DONE) {
        handle_rx_done(flags, now); // chip stays in continuous RX by itself
    }
}

static void service_rx_window(uint64_t now) {
    bool timed_out = now >= deadline_us;

    if (!(timed_out || poll_due(now))) return;

    uint8_t flags = sx127x_get_irq_flags(&dev);

    if (flags & SX127X_IRQ_RX_DONE) {
        handle_rx_done(flags, now);
        enter_rest(now);
        return;
    }

    if (flags & SX127X_IRQ_RX_TIMEOUT) {
        sx127x_clear_irq_flags(&dev, flags);
        stats.rx_window_timeouts++;
        enter_rest(now);
        return;
    }

    if (timed_out) {
        // Neither IRQ ever came. A header that failed its own checksum can
        // end a single RX this way; a chip that's no longer configured can
        // too - only the second one needs a reset.
        sx127x_set_mode(&dev, SX127X_MODE_STANDBY);
        sx127x_clear_irq_flags(&dev, SX127X_IRQ_ALL);
        stats.rx_window_timeouts++;

        if (sx127x_verify_config(&dev) != SX127X_OK) {
            stats.config_mismatches++;
            begin_recovery(now, "RX_WINDOW_CONFIG");
        } else {
            enter_rest(now);
        }
    }
}

static void run_watchdog(uint64_t now) {
    next_verify_us = now + RADIO_VERIFY_INTERVAL_US;

    if (sx127x_verify_config(&dev) != SX127X_OK ||
        sx127x_get_mode(&dev) != expected_chip_mode(state)) {
        stats.config_mismatches++;
        begin_recovery(now, "CONFIG_MISMATCH");
    }
}

// ---------------------------------------------------------------------------
// Public API

bool radio_init(const sx127x_pins_t *pins) {
    if (!hw_initialized) {
        if (pins == NULL) {
            return false;
        }
        sx127x_hw_init(&dev, pins);
        hw_initialized = true;
    }

    if (!bring_up_blocking()) {
        return false;
    }

    if (!self_test()) {
        log_radio_event("SELFTEST_FAIL", "NO_TX_DONE");
        failure_reported = true;
        enter_fault(time_us_64());
        return false;
    }

    health_clear_fault(FAULT_RADIO_0);

    const sx127x_config_t *c = &dev.config;
    cdc_printf("Radio initialized: %s, %lu Hz, SF%u, BW %lu Hz, CR 4/%u, %d dBm\n",
        PROFILE_NAMES[profile], (unsigned long)c->frequency_hz, (unsigned)c->spreading_factor,
        (unsigned long)sx127x_bandwidth_hz(c->bandwidth), (unsigned)c->coding_rate_denom, (int)c->tx_power_dbm);
    log_radio_event("INIT_OK", PROFILE_NAMES[profile]);

    enter_rest(time_us_64());
    return true;
}

bool radio_reinit(void) {
    if (!hw_initialized) {
        return false; // radio_init() never ran - no pins to reinit with
    }

    if (!bring_up_blocking()) {
        return false;
    }

    health_clear_fault(FAULT_RADIO_0);
    log_radio_event("REINIT_OK", PROFILE_NAMES[profile]);
    enter_rest(time_us_64());
    return true;
}

void radio_task(void) {
    if (!hw_initialized) return;

    uint64_t now = time_us_64();

    static uint64_t last_call_us = 0;
    if (last_call_us != 0 && now - last_call_us > stats.max_task_gap_us) {
        stats.max_task_gap_us = (uint32_t)(now - last_call_us);
    }
    last_call_us = now;

    switch (state) {
        case RADIO_STATE_FAULT:
            if (now >= next_recovery_us) {
                begin_recovery(now, "RETRY");
            }
            break;
        case RADIO_STATE_RECOVERING:
            recovery_step(now);
            break;
        case RADIO_STATE_TX:
            service_tx(now);
            break;
        case RADIO_STATE_RX_WINDOW:
            service_rx_window(now);
            break;
        case RADIO_STATE_LISTEN:
            service_listen(now);
            break;
        case RADIO_STATE_IDLE:
        case RADIO_STATE_SLEEP:
            break;
    }

    if (is_ready_state(state) && now >= next_verify_us) {
        run_watchdog(now);
    }
}

bool radio_is_ready(void) {
    return is_ready_state(state);
}

bool radio_send(const uint8_t *data, uint8_t len) {
    if (!is_ready_state(state) || data == NULL || len == 0) {
        return false;
    }

    uint32_t toa = sx127x_time_on_air_us(&dev.config, len);

    if (sx127x_transmit_start(&dev, data, len) != SX127X_OK) {
        begin_recovery(time_us_64(), "TX_START");
        return false;
    }

    // Taken after transmit_start, which may have spent 1ms waking from sleep.
    tx_start_us  = time_us_64();
    deadline_us  = tx_start_us + toa + toa / 4 + RADIO_TX_TIMEOUT_MARGIN_US;
    last_poll_us = tx_start_us;

    stats.tx_started++;
    stats.last_tx_airtime_us = toa;
    state = RADIO_STATE_TX;
    return true;
}

uint32_t radio_open_rx_window(uint32_t timeout_ms) {
    if (!is_ready_state(state)) {
        return 0;
    }

    uint32_t tsym = sx127x_symbol_time_us(&dev.config);
    uint64_t symbols = ((uint64_t)timeout_ms * 1000 + tsym - 1) / tsym;
    if (symbols < RADIO_SYMB_TIMEOUT_MIN) symbols = RADIO_SYMB_TIMEOUT_MIN;
    if (symbols > RADIO_SYMB_TIMEOUT_MAX) symbols = RADIO_SYMB_TIMEOUT_MAX;

    if (sx127x_receive_single(&dev, (uint16_t)symbols) != SX127X_OK) {
        begin_recovery(time_us_64(), "RX_WINDOW_START");
        return 0;
    }

    uint64_t now = time_us_64();
    uint32_t window_us = (uint32_t)symbols * tsym;
    deadline_us  = now + window_us + sx127x_time_on_air_us(&dev.config, SX127X_MAX_PAYLOAD) + RADIO_RX_WINDOW_MARGIN_US;
    last_poll_us = now;
    state = RADIO_STATE_RX_WINDOW;

    return (window_us + 999) / 1000;
}

bool radio_receive(radio_packet_t *out) {
    if (rx_count == 0 || out == NULL) {
        return false;
    }

    *out = rx_queue[rx_head];
    rx_head = (uint8_t)((rx_head + 1) % RADIO_RX_QUEUE_LEN);
    rx_count--;
    return true;
}

void radio_set_forward_bad(bool enabled) {
    forward_bad = enabled;
}

bool radio_rx_in_progress(void) {
    if (state != RADIO_STATE_LISTEN) {
        return false;
    }
    uint8_t flags = sx127x_get_irq_flags(&dev);
    return (flags & SX127X_IRQ_VALID_HEADER) && !(flags & SX127X_IRQ_RX_DONE);
}

void radio_reset_stats(void) {
    memset(&stats, 0, sizeof(stats));
}

void radio_set_rest_mode(radio_rest_t rest) {
    if (rest != RADIO_REST_STANDBY && rest != RADIO_REST_LISTEN && rest != RADIO_REST_SLEEP) {
        return;
    }

    rest_mode = rest;

    // Re-entering the mode it's already in would needlessly restart RX
    // (dropping a packet in flight), so only act on an actual change.
    if (is_ready_state(state) && state != state_for_rest(rest)) {
        enter_rest(time_us_64());
    }
}

radio_rest_t radio_get_rest_mode(void) {
    return rest_mode;
}

bool radio_set_profile(radio_profile_t new_profile) {
    if (new_profile >= RADIO_PROFILE_COUNT || !is_ready_state(state)) {
        return false;
    }

    profile = new_profile;

    sx127x_config_t cfg;
    build_config(&cfg);

    sx127x_status_t st = sx127x_configure(&dev, &cfg);
    uint64_t now = time_us_64();

    if (st != SX127X_OK) {
        // Recovery reapplies the requested profile from scratch.
        begin_recovery(now, "PROFILE_CONFIG");
        return false;
    }

    log_radio_event("PROFILE", PROFILE_NAMES[profile]);
    enter_rest(now);
    return true;
}

radio_profile_t radio_get_profile(void) {
    return profile;
}

const char *radio_profile_name(radio_profile_t p) {
    return p < RADIO_PROFILE_COUNT ? PROFILE_NAMES[p] : "UNKNOWN";
}

bool radio_profile_from_name(const char *name, radio_profile_t *out) {
    for (int i = 0; i < RADIO_PROFILE_COUNT; i++) {
        if (strcmp(PROFILE_NAMES[i], name) == 0) {
            *out = (radio_profile_t)i;
            return true;
        }
    }
    return false;
}

bool radio_set_tx_power(int8_t dbm) {
    if (dbm < 2 || dbm > 20 || !is_ready_state(state)) {
        return false;
    }

    // Recorded first so a recovery triggered below applies it too.
    tx_power_dbm = dbm;

    // The PA can only be changed in sleep or standby.
    if (state == RADIO_STATE_LISTEN) {
        sx127x_set_mode(&dev, SX127X_MODE_STANDBY);
    }

    uint64_t now = time_us_64();

    if (sx127x_set_tx_power(&dev, dbm) != SX127X_OK) {
        begin_recovery(now, "TX_POWER");
        return false;
    }

    char detail[8];
    snprintf(detail, sizeof(detail), "%d", dbm);
    log_radio_event("TX_POWER", detail);

    if (state == RADIO_STATE_LISTEN) {
        enter_rest(now); // resume receiving
    }
    return true;
}

int8_t radio_get_tx_power(void) {
    return tx_power_dbm;
}

void radio_shutdown(void) {
    if (!hw_initialized) return;

    rest_mode = RADIO_REST_SLEEP;

    // Mid-recovery the reset line may still be held low, or the chip may
    // not have finished its own reset yet - let it settle before talking.
    if (state == RADIO_STATE_RECOVERING) {
        sx127x_reset_release(&dev);
        sleep_us(SX127X_RESET_SETTLE_US);
    }

    sx127x_set_mode(&dev, SX127X_MODE_SLEEP);
    sx127x_clear_irq_flags(&dev, SX127X_IRQ_ALL);

    if (dev.configured) {
        state = RADIO_STATE_SLEEP;
    } else {
        enter_fault(time_us_64());
    }
}

radio_state_t radio_get_state(void) {
    return state;
}

const char *radio_state_name(radio_state_t s) {
    switch (s) {
        case RADIO_STATE_FAULT:      return "FAULT";
        case RADIO_STATE_RECOVERING: return "RECOVERING";
        case RADIO_STATE_IDLE:       return "IDLE";
        case RADIO_STATE_SLEEP:      return "SLEEP";
        case RADIO_STATE_LISTEN:     return "LISTEN";
        case RADIO_STATE_TX:         return "TX";
        case RADIO_STATE_RX_WINDOW:  return "RX_WINDOW";
    }
    return "UNKNOWN";
}

const radio_stats_t *radio_get_stats(void) {
    return &stats;
}

uint32_t radio_time_on_air_us(uint8_t len) {
    sx127x_config_t cfg;
    build_config(&cfg);
    return sx127x_time_on_air_us(&cfg, len);
}

void radio_print_status(void) {
    sx127x_config_t cfg;
    build_config(&cfg);

    static const char *const REST_NAMES[] = { "STANDBY", "LISTEN", "SLEEP" };

    cdc_printf("Radio: state=%s rest=%s profile=%s configured=%d fault=%d\n",
        radio_state_name(state), REST_NAMES[rest_mode], PROFILE_NAMES[profile],
        dev.configured ? 1 : 0, health_is_set(FAULT_RADIO_0) ? 1 : 0);

    cdc_printf("  %lu Hz, SF%u, BW %lu Hz, CR 4/%u, preamble %u, sync 0x%02X, %d dBm, CRC %s\n",
        (unsigned long)cfg.frequency_hz, (unsigned)cfg.spreading_factor,
        (unsigned long)sx127x_bandwidth_hz(cfg.bandwidth), (unsigned)cfg.coding_rate_denom,
        (unsigned)cfg.preamble_len, (unsigned)cfg.sync_word, (int)cfg.tx_power_dbm, cfg.crc_on ? "on" : "off");

    cdc_printf("  airtime: 16B %lu us, 32B %lu us, 64B %lu us, 255B %lu us\n",
        (unsigned long)sx127x_time_on_air_us(&cfg, 16), (unsigned long)sx127x_time_on_air_us(&cfg, 32),
        (unsigned long)sx127x_time_on_air_us(&cfg, 64), (unsigned long)sx127x_time_on_air_us(&cfg, 255));

    cdc_printf("  tx: started=%lu done=%lu timeouts=%lu last_airtime=%lu us last_measured=%lu us\n",
        (unsigned long)stats.tx_started, (unsigned long)stats.tx_done, (unsigned long)stats.tx_timeouts,
        (unsigned long)stats.last_tx_airtime_us, (unsigned long)stats.last_tx_measured_us);

    cdc_printf("  rx: ok=%lu crc_err=%lu no_crc=%lu dropped=%lu window_timeouts=%lu queued=%u\n",
        (unsigned long)stats.rx_packets, (unsigned long)stats.rx_crc_errors, (unsigned long)stats.rx_no_crc,
        (unsigned long)stats.rx_dropped, (unsigned long)stats.rx_window_timeouts, (unsigned)rx_count);

    cdc_printf("  last rx: rssi=%d dBm snr=%.2f dB freq_err=%ld Hz\n",
        (int)stats.last_rssi_dbm, (double)stats.last_snr_q4 / 4.0, (long)stats.last_freq_error_hz);

    cdc_printf("  main loop: longest gap between radio_task() calls %lu us\n",
        (unsigned long)stats.max_task_gap_us);

    cdc_printf("  health: mismatches=%lu recoveries=%lu ok=%lu failed=%lu\n",
        (unsigned long)stats.config_mismatches, (unsigned long)stats.recoveries_started,
        (unsigned long)stats.recoveries_ok, (unsigned long)stats.recovery_failures);
}
