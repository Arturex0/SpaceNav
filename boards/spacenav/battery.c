#include "battery.h"

#include <stdio.h>

#include "hardware/adc.h"
#include "pico/stdlib.h"

#include "cdc_device.h"
#include "log.h"

#define SAMPLE_PERIOD_US 10000      // one burst every 10 ms
#define LOG_PERIOD_US    100000     // a log line every 100 ms
#define BURST_LEN        8          // conversions averaged per burst (~2 us each)
#define FILTER_SHIFT     2          // IIR weight 1/4 per burst: ~40 ms time constant

static bool initialized;
static uint32_t filtered_q4;        // filtered ADC code, x16 (4 fractional bits)
static uint64_t last_sample_us;
static uint64_t last_log_us;

// Sum of BURST_LEN conversions (0 .. BURST_LEN * 4095). The RP2040 ADC's
// known DNL spikes at a few codes are smoothed out by the averaging.
static uint32_t read_burst(void) {
    adc_select_input(BATTERY_ADC_INPUT);
    uint32_t sum = 0;
    for (int i = 0; i < BURST_LEN; i++) {
        sum += adc_read();
    }
    return sum;
}

// ADC code (x16) -> mV at the pin.
static uint32_t pin_mv_from_q4(uint32_t code_q4) {
    return (uint32_t)(((uint64_t)code_q4 * BATTERY_ADC_VREF_MV) / (4096u * 16u));
}

// ADC code (x16) -> mV at the battery, before the "no battery" cut-off.
static uint32_t battery_mv_from_q4(uint32_t code_q4) {
    uint64_t num = (uint64_t)code_q4 * BATTERY_ADC_VREF_MV * (BATTERY_R_TOP_OHMS + BATTERY_R_BOTTOM_OHMS);
    uint64_t den = (uint64_t)4096u * 16u * BATTERY_R_BOTTOM_OHMS;
    return (uint32_t)((num + den / 2) / den);
}

void battery_init(void) {
    adc_init();
    adc_gpio_init(BATTERY_ADC_PIN);     // high-impedance, digital input disabled
    // Seed the filter with a real reading, not 0, so the first telemetry
    // frame doesn't report a battery ramping up from nothing.
    filtered_q4 = (read_burst() * 16u) / BURST_LEN;
    last_sample_us = time_us_64();
    last_log_us = last_sample_us;
    initialized = true;
}

void battery_task(void) {
    if (!initialized) return;
    uint64_t now = time_us_64();
    if (now - last_sample_us < SAMPLE_PERIOD_US) return;
    last_sample_us = now;

    uint32_t burst_q4 = (read_burst() * 16u) / BURST_LEN;
    // filtered += (new - filtered) / 4, in signed arithmetic.
    int32_t delta = (int32_t)burst_q4 - (int32_t)filtered_q4;
    filtered_q4 = (uint32_t)((int32_t)filtered_q4 + delta / (1 << FILTER_SHIFT));

    if (log_is_active() && now - last_log_us >= LOG_PERIOD_US) {
        last_log_us = now;
        char line[40];
        int len = snprintf(line, sizeof(line), "BATT,%llu,%u\n",
            (unsigned long long)now, (unsigned)battery_get_mv());
        if (len > 0 && (size_t)len < sizeof(line)) {
            log_append((const uint8_t *)line, (size_t)len);
        }
    }
}

uint16_t battery_get_mv(void) {
    if (!initialized) return 0;
    uint32_t mv = battery_mv_from_q4(filtered_q4);
    if (mv < BATTERY_PRESENT_MIN_MV) return 0;
    return mv > UINT16_MAX ? UINT16_MAX : (uint16_t)mv;
}

void battery_print_status(void) {
    if (!initialized) {
        cdc_printf("Battery: not initialized\n");
        return;
    }
    uint32_t q4 = filtered_q4;
    uint32_t mv = battery_mv_from_q4(q4);
    cdc_printf("Battery: %lu.%03lu V%s\n", (unsigned long)(mv / 1000), (unsigned long)(mv % 1000),
        mv < BATTERY_PRESENT_MIN_MV ? " (below 1 V: no battery connected, reported as unknown)" : "");
    cdc_printf("  ADC code %lu.%02lu of 4095, %lu mV at GPIO %d\n",
        (unsigned long)(q4 / 16), (unsigned long)((q4 % 16) * 100 / 16),
        (unsigned long)pin_mv_from_q4(q4), BATTERY_ADC_PIN);
    cdc_printf("  divider %d / %d ohm (x%d.%03d), full scale %lu mV\n",
        BATTERY_R_TOP_OHMS, BATTERY_R_BOTTOM_OHMS,
        (BATTERY_R_TOP_OHMS + BATTERY_R_BOTTOM_OHMS) / BATTERY_R_BOTTOM_OHMS,
        ((BATTERY_R_TOP_OHMS + BATTERY_R_BOTTOM_OHMS) % BATTERY_R_BOTTOM_OHMS) * 1000 / BATTERY_R_BOTTOM_OHMS,
        (unsigned long)battery_mv_from_q4(4095u * 16u));
}
