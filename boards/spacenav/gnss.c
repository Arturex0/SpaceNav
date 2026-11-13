#include "gnss.h"
#include "led.h"
#include "log.h"
#include <math.h>
#include <string.h>
#include "cdc_device.h"
#include "debug_mode.h"
#include "pico/time.h"

#define GPS_BUF_SIZE 2048
#define MAX_SENTENCE 128

// GPS week-number rollover correction: the original GPS nav message uses a
// 10-bit week counter that wraps every 1024 weeks (~19.7 years). A receiver
// whose firmware hasn't been updated for the current rollover cycle reports
// dates exactly one (or more) cycles too early. GNSS_MIN_PLAUSIBLE_UNIX_TIME
// is a "this could not possibly be a real current date" floor - nudge it
// forward every few years so it stays safely in the past relative to "now".
#define GNSS_WEEK_ROLLOVER_SECONDS   (1024ULL * 7 * 86400) // 619,315,200s
#define GNSS_MIN_PLAUSIBLE_UNIX_TIME 1704067200u           // 2024-01-01 UTC

// -----------------------------
// Ring buffer (lock-free)
// -----------------------------
typedef struct {
    char data[GPS_BUF_SIZE];
    volatile uint16_t head;
    volatile uint16_t tail;
} ring_buffer_t;

static ring_buffer_t gps_rb = {0};

// -----------------------------
// GPS data
// -----------------------------
static gps_data_t gps_data_core;
static gps_data_t protected_gps_data;

mutex_t gps_mutex;
static volatile bool gga_ready = false;

// Set the instant a recognizable NMEA sentence *shape* is assembled - not
// a fix, not even a valid checksum (process_sentence's minmea_sentence_id
// call below uses strict=false), just proof the module is genuinely
// talking NMEA. This is deliberately not set from raw bytes in the ISR:
// an unconnected/unsoldered RX line floats, and electrical noise on a
// floating line can trigger the UART's RX interrupt with bytes that were
// never actually sent by anything - a single stray edge is not real
// evidence of life, but matching the '$' prefix, comma-delimited
// structure and proper line termination required to even reach
// MINMEA_UNKNOWN (let alone a recognized type) is astronomically harder
// for noise to produce by chance. One-way latch, never cleared/reset;
// this isn't a continuous "is it still alive right now" watchdog.
static volatile bool gnss_sentence_seen = false;

// -----------------------------
// Ring buffer functions
// -----------------------------
static inline void rb_push(ring_buffer_t *rb, char c) {
    uint16_t next = (rb->head + 1) % GPS_BUF_SIZE;

    if (next != rb->tail) {
        rb->data[rb->head] = c;
        rb->head = next;
    }
}

static inline bool rb_pop(ring_buffer_t *rb, char *c) {
    if (rb->tail == rb->head) return false;

    *c = rb->data[rb->tail];
    rb->tail = (rb->tail + 1) % GPS_BUF_SIZE;
    return true;
}

// -----------------------------
// UART ISR (CRITICAL)
// -----------------------------
void gnss_uart_isr() {
    while (uart_is_readable(GNSS_PORT)) {
        char c = uart_getc(GNSS_PORT);
        rb_push(&gps_rb, c);
    }
}

// -----------------------------
// Init
// -----------------------------
void setup_gnss() {
    mutex_init(&gps_mutex);

    uart_init(GNSS_PORT, GNSS_BAUD_RATE);

    gpio_set_function(GNSS_TX_PIN, GPIO_FUNC_UART);
    gpio_set_function(GNSS_RX_PIN, GPIO_FUNC_UART);

    // Without this, a disconnected/unsoldered RX line floats and can pick
    // up electrical noise that the UART hardware reads as real bytes, with
    // nothing actually connected. UART idles high, so a pull-up settles a
    // disconnected line to the same state a genuine but currently-silent
    // module's TX line would also sit at.
    gpio_pull_up(GNSS_RX_PIN);

    uart_set_format(GNSS_PORT, 8, 1, UART_PARITY_NONE);

    // Enable UART interrupt
    irq_set_exclusive_handler(UART0_IRQ, gnss_uart_isr);
    irq_set_enabled(UART0_IRQ, true);
    uart_set_irq_enables(GNSS_PORT, true, false);
}

bool gnss_check_alive_ms(uint32_t timeout_ms) {
    absolute_time_t deadline = make_timeout_time_ms(timeout_ms);

    while (!gnss_sentence_seen) {
        // This runs during POST, before the main loop starts calling
        // gnss_task() on its own - without driving it here too, nothing
        // would ever drain the ring buffer the ISR is filling, and
        // gnss_sentence_seen could never become true even for a module
        // that's genuinely connected and talking.
        gnss_task();

        if (time_reached(deadline)) {
            return false;
        }
        sleep_ms(10);
    }

    return true;
}

// -----------------------------
// Process sentence
// -----------------------------
void process_sentence(const char *sentence) {

    enum minmea_sentence_id id = minmea_sentence_id(sentence, false);

    if (id != MINMEA_INVALID) {
        gnss_sentence_seen = true;
    }

    switch (id) {

        case MINMEA_SENTENCE_GGA: {
            struct minmea_sentence_gga frame;

            // Only accept the fix if the receiver actually reports one -
            // an unparsed/zero fix_quality still parses cleanly but means
            // "no fix", and must not be treated as a real reading.
            if (minmea_parse_gga(&frame, sentence) && frame.fix_quality > 0) {

                gps_data_core.lat = minmea_tocoord(&frame.latitude);
                gps_data_core.lon = minmea_tocoord(&frame.longitude);
                gps_data_core.alt = minmea_tofloat(&frame.altitude);
                gps_data_core.fix = frame.fix_quality;
                gps_data_core.num_satellites = frame.satellites_tracked;
                gps_data_core.hours = frame.time.hours;
                gps_data_core.minutes = frame.time.minutes;
                gps_data_core.seconds = frame.time.seconds;
                gps_data_core.microseconds = frame.time.microseconds;

                gga_ready = true;
            }
        } break;

        case MINMEA_SENTENCE_RMC: {
            struct minmea_sentence_rmc frame;

            if (minmea_parse_rmc(&frame, sentence) && frame.valid) {
                struct timespec ts;
                if (minmea_gettime(&ts, &frame.date, &frame.time) == 0) {

                    // Correct for GPS week-number rollover (see define above).
                    while (ts.tv_sec < GNSS_MIN_PLAUSIBLE_UNIX_TIME) {
                        ts.tv_sec += GNSS_WEEK_ROLLOVER_SECONDS;
                    }

                    gps_data_core.unix_time = (uint32_t)ts.tv_sec;

                    // Back-calculate the UTC time the *session* started at,
                    // rather than tagging it with whenever this fix happened
                    // to arrive - GPS usually isn't locked yet when logging
                    // begins, so "now" is not "session start".
                    log_tag_session_utc(gps_data_core.unix_time, time_us_64());
                }
            }
        } break;

        default:
            break;
    }
}

// -----------------------------
// GPS task (call frequently)
// -----------------------------
void gnss_task() {

    static char sentence[MAX_SENTENCE];
    static uint16_t idx = 0;
    char c;

    // Drain buffer (non-blocking)
    while (rb_pop(&gps_rb, &c)) {

        if (c == '\n') {
            sentence[idx] = 0;

            // Debug-mode only: forwards every reconstructed line
            // verbatim to USB CDC, regardless of whether minmea
            // recognizes it - an unrecognized/malformed sentence is
            // itself useful when debugging a wiring or module issue.
            if (debug_mode_is_enabled(DEBUG_GNSS_FORWARD)) {
                cdc_write_raw(sentence, idx);
                cdc_write_raw("\r\n", 2);

            }

            process_sentence(sentence);
            idx = 0;

        } else {
            if (idx < MAX_SENTENCE - 1) {
                sentence[idx++] = c;
            } else {
                idx = 0; // overflow protection
            }
        }
    }

    // Commit latest GPS atomically
    if (gga_ready) {
        gps_data_core.timestamp_us = time_us_64();
        gps_data_core.valid = true;

        mutex_enter_blocking(&gps_mutex);
        protected_gps_data = gps_data_core;
        mutex_exit(&gps_mutex);

        gga_ready = false;

        led_flash_color(0, 0, 255, 10);

        // LOGGING

        if (log_is_active()) {
            lg_gps_t r = {
                .lat = (int32_t)llroundf(gps_data_core.lat * 1e7f),
                .lon = (int32_t)llroundf(gps_data_core.lon * 1e7f),
                .alt = (int32_t)lroundf(gps_data_core.alt * 100.0f),
                .unix_time = gps_data_core.unix_time,
                .fix = (uint8_t)gps_data_core.fix,
                .sats = (uint8_t)gps_data_core.num_satellites,
            };
            LOG_RECORD(GPS, gps, &r, gps_data_core.timestamp_us);
        }


        cdc_printf("GPS data: %llu, %.6f, %.6f, %.2f, %d, %d, %lu\n",
                   (unsigned long long)gps_data_core.timestamp_us,
                   gps_data_core.lat, gps_data_core.lon, gps_data_core.alt,
                   gps_data_core.fix, gps_data_core.num_satellites,
                   (unsigned long)gps_data_core.unix_time);
    }
}

// -----------------------------
// Getter
// -----------------------------
void get_gps_data(gps_data_t *out) {
    mutex_enter_blocking(&gps_mutex);
    *out = protected_gps_data;
    mutex_exit(&gps_mutex);
}
