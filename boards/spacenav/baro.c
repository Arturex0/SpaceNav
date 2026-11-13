#include "baro.h"
#include "ms5611.h"
#include "spacenav_board.h"
#include "health.h"
#include "cdc_device.h"
#include "log.h"

#include "hardware/gpio.h"
#include "hardware/spi.h"
#include "pico/stdlib.h"
#include "pico/sync.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BARO_PRESSURE_OSR   MS5611_OSR_4096
#define BARO_TEMP_OSR       MS5611_OSR_4096
#define BARO_TEMP_EVERY_N   8           // pressure conversions per temperature one
#define BARO_FAIL_LIMIT     5           // bad readings in a row before FAULT_BARO_0
#define BARO_RETRY_US       (1000 * 1000ULL)

// Plausibility limits: the sensor's rated range (10..1200 mbar,
// -40..85 degC) with a little slack. Anything outside is a bad read, not
// weather.
#define BARO_P_MIN_PA       1000
#define BARO_P_MAX_PA       120000
#define BARO_T_MIN_C100     (-4500)
#define BARO_T_MAX_C100     9000

// ISA: h = 44330.77 m * (1 - (P / 1013.25 hPa) ^ 0.190263).
#define ISA_P0_PA           101325.0f
#define ISA_SCALE_M         44330.77f
#define ISA_EXPONENT        0.190263f

#define GROUND_TAU_S        10.0f       // ground reference time constant while not held

typedef enum {
    ST_IDLE,            // nothing in progress - start the next conversion
    ST_WAIT_TEMP,       // D2 conversion running
    ST_WAIT_PRESSURE,   // D1 conversion running
    ST_OFFLINE,         // chip not usable - retry its reset once a second
    ST_RESETTING,       // recovery RESET sent, PROM reload in progress
} baro_state_t;

static ms5611_t dev;
static bool initialized;

static baro_state_t state = ST_OFFLINE;
static uint64_t due_us;
static uint32_t d2_raw;             // latest temperature conversion
static bool     have_d2;
static uint8_t  pressure_since_temp;
static uint8_t  fail_streak;

static mutex_t     baro_mutex;
static baro_data_t latest;          // published copy, under baro_mutex

static bool  ground_held;
static bool  ground_valid;
static float ground_pa;
static float ground_alt_m;          // ISA altitude of ground_pa
static uint64_t last_sample_us;

static uint32_t bad_reads;          // since boot
static uint32_t chip_resets;        // recovery resets since boot

static float isa_altitude_m(float pa) {
    return ISA_SCALE_M * (1.0f - powf(pa / ISA_P0_PA, ISA_EXPONENT));
}

static bool plausible(const ms5611_reading_t *r) {
    return r->pressure_pa >= BARO_P_MIN_PA && r->pressure_pa <= BARO_P_MAX_PA &&
           r->temperature_c100 >= BARO_T_MIN_C100 && r->temperature_c100 <= BARO_T_MAX_C100;
}

static void set_ground(float pa) {
    ground_pa = pa;
    ground_alt_m = isa_altitude_m(pa);
    ground_valid = true;
}

// SPI0 is the radio's bus too. Setting it up here as well means the
// barometer works even before radio_init() runs (it runs after the board
// POST); radio_init() re-initialises the same peripheral with the same
// settings afterwards, which is harmless. Both CS lines are driven high
// first: a CS left floating defaults to the RP2040's pad pull-down, which
// would select that chip during the other one's transfers.
static void bus_init(void) {
    gpio_init(SPACENAV_RADIO_PIN_CS);
    gpio_put(SPACENAV_RADIO_PIN_CS, 1);
    gpio_set_dir(SPACENAV_RADIO_PIN_CS, GPIO_OUT);

    ms5611_init_cs(&dev, SPACENAV_RADIO_SPI, SPACENAV_BARO_PIN_CS);

    spi_init(SPACENAV_RADIO_SPI, SPACENAV_RADIO_SPI_BAUD);   // 8 MHz - the MS5611 takes up to 20
    spi_set_format(SPACENAV_RADIO_SPI, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST);
    gpio_set_function(SPACENAV_RADIO_PIN_MISO, GPIO_FUNC_SPI);
    gpio_set_function(SPACENAV_RADIO_PIN_MOSI, GPIO_FUNC_SPI);
    gpio_set_function(SPACENAV_RADIO_PIN_SCK,  GPIO_FUNC_SPI);
}

static void publish_invalid(void) {
    mutex_enter_blocking(&baro_mutex);
    latest.valid = false;
    mutex_exit(&baro_mutex);
}

// Publishes a good reading: altitude, ground reference, log line.
static void accept_sample(const ms5611_reading_t *r, uint64_t now) {
    float pa = (float)r->pressure_pa;

    if (!ground_valid) {
        set_ground(pa);
    } else if (!ground_held) {
        float dt = last_sample_us ? (float)(now - last_sample_us) * 1e-6f : 0.0f;
        if (dt > 1.0f) dt = 1.0f;
        set_ground(ground_pa + (pa - ground_pa) * (dt / (GROUND_TAU_S + dt)));
    }
    last_sample_us = now;

    float pressure_alt = isa_altitude_m(pa);

    mutex_enter_blocking(&baro_mutex);
    latest.pressure_pa = r->pressure_pa;
    latest.temperature_c = (float)r->temperature_c100 / 100.0f;
    latest.pressure_alt_m = pressure_alt;
    latest.altitude_m = pressure_alt - ground_alt_m;
    latest.timestamp_us = now;
    latest.sample_count++;
    latest.valid = true;
    baro_data_t copy = latest;
    mutex_exit(&baro_mutex);

    if (log_is_active()) {
        char line[64];
        int len = snprintf(line, sizeof(line), "BARO,%llu,%ld,%.2f,%.2f\n",
            (unsigned long long)now, (long)copy.pressure_pa,
            (double)copy.temperature_c, (double)copy.altitude_m);
        if (len > 0 && (size_t)len < sizeof(line)) {
            log_append((const uint8_t *)line, (size_t)len);
        }
    }
}

static void go_offline(uint64_t now) {
    state = ST_OFFLINE;
    due_us = now + BARO_RETRY_US;
    have_d2 = false;
    publish_invalid();
}

static void bad_reading(uint64_t now, const char *why) {
    bad_reads++;
    if (++fail_streak >= BARO_FAIL_LIMIT) {
        if (!health_is_set(FAULT_BARO_0)) {
            cdc_printf("Barometer: %u bad readings in a row (%s) - retrying the chip every 1 s\n",
                (unsigned)fail_streak, why);
        }
        health_report_fault(FAULT_BARO_0);
        fail_streak = 0;
        go_offline(now);
    } else {
        state = ST_IDLE;   // try the next conversion
    }
}

// Reset + PROM + one blocking reading. True if everything checked out.
static bool bring_up(bool verbose) {
    have_d2 = false;
    pressure_since_temp = 0;
    fail_streak = 0;

    if (!ms5611_reset_and_read_prom(&dev)) {
        if (verbose) {
            cdc_printf("MS5611 PROM CRC check failed (words %04X %04X %04X %04X %04X %04X %04X %04X)\n",
                dev.prom[0], dev.prom[1], dev.prom[2], dev.prom[3],
                dev.prom[4], dev.prom[5], dev.prom[6], dev.prom[7]);
        }
        return false;
    }

    ms5611_start_temperature(&dev, BARO_TEMP_OSR);
    sleep_us(ms5611_conversion_us(BARO_TEMP_OSR));
    uint32_t d2 = ms5611_read_adc(&dev);
    ms5611_start_pressure(&dev, BARO_PRESSURE_OSR);
    sleep_us(ms5611_conversion_us(BARO_PRESSURE_OSR));
    uint32_t d1 = ms5611_read_adc(&dev);

    ms5611_reading_t r = ms5611_compensate(dev.prom, d1, d2);
    if (d1 == 0 || d2 == 0 || !plausible(&r)) {
        if (verbose) {
            cdc_printf("MS5611 first reading implausible (D1 %lu, D2 %lu -> %ld Pa, %ld.%02ld C)\n",
                (unsigned long)d1, (unsigned long)d2, (long)r.pressure_pa,
                (long)(r.temperature_c100 / 100), (long)labs(r.temperature_c100 % 100));
        }
        return false;
    }

    d2_raw = d2;
    have_d2 = true;
    accept_sample(&r, time_us_64());
    state = ST_IDLE;
    return true;
}

static void report_bring_up(bool ok) {
    if (ok) {
        health_clear_fault(FAULT_BARO_0);
        baro_data_t d;
        baro_get_data(&d);
        cdc_printf("MS5611 initialized: %ld Pa, %.2f C\n", (long)d.pressure_pa, (double)d.temperature_c);
    } else {
        health_report_fault(FAULT_BARO_0);
        cdc_printf("MS5611 not responding - barometer unavailable\n");
        go_offline(time_us_64());
    }
}

void baro_init(void) {
    if (!initialized) {
        mutex_init(&baro_mutex);
        memset(&latest, 0, sizeof(latest));
        initialized = true;
    }

    cdc_printf("Checking MS5611...\n");
    bus_init();
    report_bring_up(bring_up(true));
}

void baro_reinit(void) {
    if (!initialized) {
        baro_init();
        return;
    }
    report_bring_up(bring_up(true));
}

// Starts the next conversion: temperature when one is due, else pressure.
static void start_next(uint64_t now) {
    if (!have_d2 || pressure_since_temp >= BARO_TEMP_EVERY_N) {
        ms5611_start_temperature(&dev, BARO_TEMP_OSR);
        due_us = now + ms5611_conversion_us(BARO_TEMP_OSR);
        state = ST_WAIT_TEMP;
    } else {
        ms5611_start_pressure(&dev, BARO_PRESSURE_OSR);
        due_us = now + ms5611_conversion_us(BARO_PRESSURE_OSR);
        state = ST_WAIT_PRESSURE;
    }
}

void baro_task(void) {
    if (!initialized) return;
    uint64_t now = time_us_64();
    if ((int64_t)(now - due_us) < 0) return;

    switch (state) {
        // Recovery never blocks (the blocking bring_up() is only for boot
        // and the reset command): RESET, come back for the PROM, then the
        // normal cycle - the fault clears at its first good sample, and
        // BARO_FAIL_LIMIT bad ones send it back here.
        case ST_OFFLINE:
            chip_resets++;
            ms5611_reset(&dev);
            due_us = now + MS5611_RESET_US;
            state = ST_RESETTING;
            break;

        case ST_RESETTING:
            if (ms5611_read_prom(&dev)) {
                have_d2 = false;
                fail_streak = 0;
                state = ST_IDLE;
            } else {
                go_offline(now);
            }
            break;

        case ST_IDLE:
            start_next(now);
            break;

        case ST_WAIT_TEMP: {
            uint32_t d2 = ms5611_read_adc(&dev);
            if (d2 == 0) {
                bad_reading(now, "temperature read 0");
                break;
            }
            d2_raw = d2;
            have_d2 = true;
            pressure_since_temp = 0;
            // Straight on to pressure, no extra loop iteration.
            ms5611_start_pressure(&dev, BARO_PRESSURE_OSR);
            due_us = now + ms5611_conversion_us(BARO_PRESSURE_OSR);
            state = ST_WAIT_PRESSURE;
            break;
        }

        case ST_WAIT_PRESSURE: {
            uint32_t d1 = ms5611_read_adc(&dev);
            pressure_since_temp++;
            if (d1 == 0) {
                bad_reading(now, "pressure read 0");
                break;
            }
            ms5611_reading_t r = ms5611_compensate(dev.prom, d1, d2_raw);
            if (!plausible(&r)) {
                // Could be a bad temperature word too - take a fresh one.
                have_d2 = false;
                bad_reading(now, "out of range");
                break;
            }
            fail_streak = 0;
            if (health_is_set(FAULT_BARO_0)) {
                health_clear_fault(FAULT_BARO_0);
            }
            accept_sample(&r, now);
            // Next conversion right away, not on the next loop pass: the
            // main loop is often slower than a conversion, so a pass spent
            // idle would cost a whole sample.
            start_next(now);
            break;
        }
    }
}

void baro_get_data(baro_data_t *out) {
    if (!initialized) {
        memset(out, 0, sizeof(*out));
        return;
    }
    mutex_enter_blocking(&baro_mutex);
    *out = latest;
    mutex_exit(&baro_mutex);
}

void baro_hold_ground_reference(bool hold) {
    ground_held = hold;
}

uint32_t baro_get_ground_reference_pa(void) {
    return ground_valid ? (uint32_t)lroundf(ground_pa) : 0;
}

void baro_zero_ground_reference(void) {
    baro_data_t d;
    baro_get_data(&d);
    if (!d.valid) return;
    set_ground((float)d.pressure_pa);
    mutex_enter_blocking(&baro_mutex);
    latest.altitude_m = 0.0f;
    mutex_exit(&baro_mutex);
}

void baro_print_status(void) {
    if (!initialized) {
        cdc_printf("Barometer: not initialized\n");
        return;
    }
    baro_data_t d;
    baro_get_data(&d);

    cdc_printf("Barometer (MS5611, SPI0, CS GPIO %d): %s\n", SPACENAV_BARO_PIN_CS,
        health_is_set(FAULT_BARO_0) ? "FAULT" : (d.valid ? "ok" : "no data yet"));
    cdc_printf("  PROM %s: C1 %u C2 %u C3 %u C4 %u C5 %u C6 %u\n",
        dev.prom_valid ? "CRC ok" : "CRC BAD",
        dev.prom[1], dev.prom[2], dev.prom[3], dev.prom[4], dev.prom[5], dev.prom[6]);
    if (d.valid) {
        uint64_t age_ms = (time_us_64() - d.timestamp_us) / 1000;
        cdc_printf("  pressure %ld Pa (%.2f hPa), temperature %.2f C, %llu ms ago\n",
            (long)d.pressure_pa, (double)d.pressure_pa / 100.0, (double)d.temperature_c,
            (unsigned long long)age_ms);
        cdc_printf("  pressure altitude %.2f m (ISA), %.2f m above reference\n",
            (double)d.pressure_alt_m, (double)d.altitude_m);
    }
    cdc_printf("  reference %.1f Pa (%s), %lu samples, %lu bad reads, %lu recovery resets\n",
        (double)ground_pa, ground_held ? "held" : "tracking",
        (unsigned long)d.sample_count, (unsigned long)bad_reads, (unsigned long)chip_resets);
}
