// Host tests for the MS5611 barometer driver (boards/spacenav/ms5611.c):
// the datasheet's compensation example, second-order (cold) compensation,
// the AN520 PROM CRC, and the SPI command sequence against a small
// simulated chip (CS framing, PROM words, conversion timing, ADC read).
// Build and run: make -C tests/host

#include <stdio.h>
#include <string.h>
#include <assert.h>
#include "pico/stdlib.h"

#include "../../boards/spacenav/ms5611.c"

static int failures = 0;
#define CHECK(cond, ...) do { if (!(cond)) { failures++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

// ---- simulated MS5611 ------------------------------------------------------

spi_inst_t fake_spi0;
#define CS 21
static uint64_t NOW = 1000000;
uint64_t time_us_64(void) { return NOW; }
void sleep_us(uint64_t u) { NOW += u; }
void sleep_ms(uint32_t m) { NOW += (uint64_t)m * 1000; }

static uint16_t PROM[8];
static uint32_t SIM_D1, SIM_D2;
static bool     absent;
static int      cs_low, nbyte;
static uint8_t  cmd;
static uint8_t  out[3];             // bytes clocked out after the command
static uint32_t adc_result;         // what the next ADC_READ returns
static uint32_t conv_value;         // value of the conversion in progress
static uint64_t conv_done_us;       // 0 = none in progress
static bool     reset_seen;
static int      commands;

static uint32_t sim_conv_us(uint8_t osr) {
    static const uint32_t t[] = { 600, 1170, 2280, 4540, 9040 };
    return t[osr / 2];
}

static void sim_command(uint8_t c) {
    commands++;
    // A finished conversion latches its result.
    if (conv_done_us && NOW >= conv_done_us) { adc_result = conv_value; conv_done_us = 0; }
    if (c == 0x1E) { reset_seen = true; adc_result = 0; conv_done_us = 0; return; }
    if (c >= 0xA0 && c <= 0xAE && !(c & 1)) {
        uint16_t w = PROM[(c - 0xA0) / 2];
        out[0] = (uint8_t)(w >> 8); out[1] = (uint8_t)w;
        return;
    }
    if (c == 0x00) {
        // Read during a conversion, or with nothing converted: 0.
        uint32_t v = conv_done_us ? 0 : adc_result;
        out[0] = (uint8_t)(v >> 16); out[1] = (uint8_t)(v >> 8); out[2] = (uint8_t)v;
        adc_result = 0;   // a result is read once
        return;
    }
    if ((c & 0xF0) == 0x40 || (c & 0xF0) == 0x50) {
        uint8_t osr = c & 0x0F;
        assert(osr <= 8 && !(osr & 1));
        conv_value = (c & 0xF0) == 0x40 ? SIM_D1 : SIM_D2;
        conv_done_us = NOW + sim_conv_us(osr);
        return;
    }
    assert(!"unknown MS5611 command");
}

static uint8_t xfer(uint8_t b) {
    if (absent) return 0xFF;            // MISO pulled high, nobody driving it
    if (nbyte++ == 0) { cmd = b; sim_command(b); return 0; }
    int i = nbyte - 2;
    return i < 3 ? out[i] : 0;
}

uint spi_init(spi_inst_t *s, uint b) { (void)s; return b; }
void spi_set_format(spi_inst_t *s, uint a, int b, int c, int d) { (void)s; (void)a; (void)b; (void)c; (void)d; }
int spi_write_blocking(spi_inst_t *s, const uint8_t *src, size_t n) { (void)s; assert(cs_low); for (size_t i = 0; i < n; i++) xfer(src[i]); return (int)n; }
int spi_read_blocking(spi_inst_t *s, uint8_t t, uint8_t *d, size_t n) { (void)s; assert(cs_low); for (size_t i = 0; i < n; i++) d[i] = xfer(t); return (int)n; }
int spi_write_read_blocking(spi_inst_t *s, const uint8_t *src, uint8_t *d, size_t n) { (void)s; assert(cs_low); for (size_t i = 0; i < n; i++) d[i] = xfer(src[i]); return (int)n; }
void gpio_set_function(uint p, int f) { (void)p; (void)f; }
void gpio_init(uint p) { (void)p; }
void gpio_put(uint p, bool v) { if (p == CS) { if (!v) { cs_low = 1; nbyte = 0; } else cs_low = 0; } }
void gpio_set_dir(uint p, bool o) { (void)p; (void)o; }
void gpio_pull_up(uint p) { (void)p; }
void gpio_pull_down(uint p) { (void)p; }
bool gpio_get(uint p) { (void)p; return false; }

// Datasheet example coefficients (MS5611-01BA03, "Pressure and
// temperature calculation" typical values).
static const uint16_t EXAMPLE_C[7] = { 0, 40127, 36924, 23317, 23282, 33464, 28312 };

static void load_example_prom(void) {
    for (int i = 0; i < 7; i++) PROM[i] = EXAMPLE_C[i];
    PROM[7] = 0x1230;                   // serial bits; CRC nibble filled in below
    PROM[7] |= ms5611_crc4(PROM);
}

// ---- tests -----------------------------------------------------------------

static void test_crc(void) {
    // AN520's worked example.
    const uint16_t an520[8] = { 0x3132, 0x3334, 0x3536, 0x3738, 0x3940, 0x4142, 0x4344, 0x4500 };
    CHECK(ms5611_crc4(an520) == 0x0B, "AN520 CRC = 0x%X, want 0xB", ms5611_crc4(an520));

    load_example_prom();
    CHECK(ms5611_prom_ok(PROM), "valid PROM rejected");
    uint16_t bad[8];
    memcpy(bad, PROM, sizeof(bad));
    bad[3] ^= 0x0100;
    CHECK(!ms5611_prom_ok(bad), "PROM with a flipped bit accepted");

    uint16_t zeros[8] = { 0 }, ones[8];
    for (int i = 0; i < 8; i++) ones[i] = 0xFFFF;
    CHECK(!ms5611_prom_ok(zeros), "all-zero PROM (absent chip) accepted");
    CHECK(!ms5611_prom_ok(ones), "all-0xFFFF PROM (absent chip) accepted");
}

static void test_compensation(void) {
    load_example_prom();

    // Datasheet example: D1 9085466, D2 8569150 -> 20.07 degC, 1000.09 mbar.
    ms5611_reading_t r = ms5611_compensate(PROM, 9085466, 8569150);
    CHECK(r.temperature_c100 == 2007, "TEMP %ld, want 2007", (long)r.temperature_c100);
    CHECK(r.pressure_pa == 100009, "P %ld, want 100009", (long)r.pressure_pa);

    // Below 20 degC the second-order terms apply. D2 for ~0 degC, worked
    // through the datasheet formulas by hand:
    //   dT = 8000000 - 33464*256 = -566784
    //   TEMP1 = 2000 + dT*28312/2^23 = 2000 - 1912 = 88 (truncated toward 0)
    //   T2 = dT^2 / 2^31 = 149, TEMP = 88 - 149 = -61
    r = ms5611_compensate(PROM, 9085466, 8000000);
    CHECK(r.temperature_c100 == -61, "cold TEMP %ld, want -61", (long)r.temperature_c100);
    // Same D1 when cold must read differently from the first-order result,
    // and stay physical.
    CHECK(r.pressure_pa > 80000 && r.pressure_pa < 110000, "cold P %ld out of range", (long)r.pressure_pa);

    // Below -15 degC the extra terms add on; it must still be monotonic in
    // D1 (more raw counts = more pressure).
    ms5611_reading_t a = ms5611_compensate(PROM, 8000000, 7000000);
    ms5611_reading_t b = ms5611_compensate(PROM, 8100000, 7000000);
    CHECK(a.temperature_c100 < -1500, "very cold TEMP %ld not below -15 C", (long)a.temperature_c100);
    CHECK(b.pressure_pa > a.pressure_pa, "pressure not monotonic in D1 (%ld vs %ld)", (long)a.pressure_pa, (long)b.pressure_pa);
}

static void test_driver_sequence(void) {
    ms5611_t dev;
    load_example_prom();
    SIM_D1 = 9085466; SIM_D2 = 8569150;
    absent = false;

    ms5611_init_cs(&dev, spi0, CS);
    CHECK(!cs_low, "CS not left deselected");
    CHECK(ms5611_reset_and_read_prom(&dev), "PROM read failed");
    CHECK(reset_seen, "RESET not sent");
    CHECK(memcmp(dev.prom, PROM, sizeof(PROM)) == 0, "PROM words read back wrong");

    // Reading before the conversion has finished gives 0.
    ms5611_start_temperature(&dev, MS5611_OSR_4096);
    CHECK(ms5611_read_adc(&dev) == 0, "ADC read mid-conversion wasn't 0");
    ms5611_start_temperature(&dev, MS5611_OSR_4096);
    sleep_us(ms5611_conversion_us(MS5611_OSR_4096));
    uint32_t d2 = ms5611_read_adc(&dev);
    CHECK(d2 == SIM_D2, "D2 %lu, want %lu", (unsigned long)d2, (unsigned long)SIM_D2);

    ms5611_start_pressure(&dev, MS5611_OSR_4096);
    sleep_us(ms5611_conversion_us(MS5611_OSR_4096));
    uint32_t d1 = ms5611_read_adc(&dev);
    CHECK(d1 == SIM_D1, "D1 %lu, want %lu", (unsigned long)d1, (unsigned long)SIM_D1);

    ms5611_reading_t r = ms5611_compensate(dev.prom, d1, d2);
    CHECK(r.pressure_pa == 100009 && r.temperature_c100 == 2007, "end to end %ld Pa %ld", (long)r.pressure_pa, (long)r.temperature_c100);

    // Every OSR's wait covers the datasheet maximum.
    for (int osr = 0; osr <= 8; osr += 2) {
        CHECK(ms5611_conversion_us((ms5611_osr_t)osr) >= sim_conv_us((uint8_t)osr), "OSR %d wait too short", osr);
    }

    // Absent chip: MISO floats high, every PROM word 0xFFFF -> rejected.
    absent = true;
    CHECK(!ms5611_reset_and_read_prom(&dev), "absent chip accepted");
    CHECK(!dev.prom_valid, "absent chip marked valid");
    absent = false;
}

int main(void) {
    test_crc();
    test_compensation();
    test_driver_sequence();
    if (failures) {
        printf("test_baro: %d FAILED\n", failures);
        return 1;
    }
    printf("test_baro: all passed\n");
    return 0;
}
