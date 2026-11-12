// Bench test image: does the MS5611 work in I2C mode on a SpaceNav board
// whose PS pin was tied to 3.3 V (= I2C mode) but wired for SPI?
//
// A separate firmware - the flight firmware is untouched. Flash
// spacenav_flight.uf2 back afterwards (`spacenav bootloader --device
// flight` still works from here, or type BOOTSEL on the console).
//
// How the SPI wiring maps onto the chip's I2C-mode pins:
//
//   MS5611 pin   I2C role               wired to
//   SCLK         SCL                    GPIO 18 (SPI0 SCK)  - shared with the radio
//   SDI/SDA      SDA                    GPIO 19 (SPI0 MOSI) - shared with the radio
//   CSB          address bit (0x77 when low, 0x76 when high)   GPIO 21
//   SDO          not used in I2C mode   GPIO 16 (SPI0 MISO)
//
// The RP2040's hardware I2C can't be used: GPIO 18 is I2C1 *SDA* and
// GPIO 19 is I2C1 *SCL* - the opposite of what's needed. So this
// bit-bangs I2C, open-drain only (a pin is either driven low or released,
// never driven high), so it can't fight the chip. The pull-ups are the
// RP2040's internal ones (~50-80 kOhm), since the SPI lines have none on
// the board, which is why the clock is slow (default ~10 kHz).
//
// The radio shares SCK/MOSI, so it's held in reset with its CS high the
// whole time: its SPI traffic would otherwise look like I2C noise to the
// barometer. No radio in this image.
//
// Console (CDC 0) commands:
//   SCAN           re-run the full diagnosis (also runs at boot)
//   READ           one pressure/temperature reading
//   STREAM ON|OFF  a reading every 500 ms (on after a successful SCAN)
//   NOISE          50 readings: mean and standard deviation
//   HALF <us>      I2C half-period in microseconds (default 50 = ~10 kHz)
//   BOOTSEL        reboot into the USB bootloader

#include "pico/stdlib.h"
#include "pico/bootrom.h"
#include "hardware/gpio.h"

#include "usb_device.h"
#include "usb_command.h"
#include "cdc_device.h"
#include "device_link.h"
#include "version.h"
#include "ms5611.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PIN_MISO   16
#define PIN_RADIO_CS 17
#define PIN_SCK    18
#define PIN_MOSI   19
#define PIN_RADIO_RST 20
#define PIN_CSB    21

static uint scl_pin = PIN_SCK;
static uint sda_pin = PIN_MOSI;
static uint half_us = 50;
static bool scl_stuck;               // SCL didn't rise when released

// Found configuration.
static bool    found;
static uint8_t addr;
static uint16_t prom[8];
static bool    prom_ok;
static bool    streaming;

// ---------------------------------------------------------------------------
// Open-drain bit-banging

static void line(uint pin, bool high) {
    if (high) {
        gpio_set_dir(pin, GPIO_IN);          // released: the pull-up raises it
    } else {
        gpio_put(pin, 0);
        gpio_set_dir(pin, GPIO_OUT);         // driven low
    }
}

static void delay(void) { sleep_us(half_us); }

static void scl_high(void) {
    line(scl_pin, true);
    // Weak pull-ups rise slowly; also catches a slave stretching or a short.
    absolute_time_t until = make_timeout_time_us(2000);
    while (!gpio_get(scl_pin)) {
        if (time_reached(until)) { scl_stuck = true; break; }
    }
    delay();
}
static void scl_low(void) { line(scl_pin, false); delay(); }

static void bus_setup(uint scl, uint sda) {
    scl_pin = scl;
    sda_pin = sda;
    uint pins[2] = { scl, sda };
    for (int i = 0; i < 2; i++) {
        gpio_init(pins[i]);                  // SIO, input, output latch 0
        gpio_pull_up(pins[i]);
        gpio_set_dir(pins[i], GPIO_IN);
    }
    sleep_us(200);
}

static void i2c_start(void) {
    line(sda_pin, true); scl_high();
    line(sda_pin, false); delay();
    scl_low();
}

static void i2c_stop(void) {
    line(sda_pin, false); delay();
    scl_high();
    line(sda_pin, true); delay();
}

// True if the byte was ACKed.
static bool i2c_write(uint8_t b) {
    for (int i = 7; i >= 0; i--) {
        line(sda_pin, (b >> i) & 1); delay();
        scl_high();
        scl_low();
    }
    line(sda_pin, true); delay();            // release SDA for the ACK
    scl_high();
    bool ack = !gpio_get(sda_pin);
    scl_low();
    return ack;
}

static uint8_t i2c_read(bool ack) {
    uint8_t b = 0;
    line(sda_pin, true);
    for (int i = 7; i >= 0; i--) {
        delay();
        scl_high();
        if (gpio_get(sda_pin)) b |= (uint8_t)(1u << i);
        scl_low();
    }
    line(sda_pin, !ack); delay();
    scl_high();
    scl_low();
    line(sda_pin, true);
    return b;
}

// A slave left mid-byte (e.g. by radio SPI traffic before this image ran)
// can hold SDA low: clock it out, then STOP.
static void bus_recover(void) {
    line(sda_pin, true);
    for (int i = 0; i < 9 && !gpio_get(sda_pin); i++) {
        scl_low();
        scl_high();
    }
    i2c_start();
    i2c_stop();
}

static bool probe(uint8_t a) {
    i2c_start();
    bool ack = i2c_write((uint8_t)(a << 1));
    i2c_stop();
    return ack;
}

// ---------------------------------------------------------------------------
// MS5611 over I2C (same commands as SPI)

static bool ms_command(uint8_t cmd) {
    i2c_start();
    bool ok = i2c_write((uint8_t)(addr << 1)) && i2c_write(cmd);
    i2c_stop();
    return ok;
}

static bool ms_read(uint8_t cmd, uint8_t *data, int len) {
    if (!ms_command(cmd)) return false;
    i2c_start();
    if (!i2c_write((uint8_t)((addr << 1) | 1))) { i2c_stop(); return false; }
    for (int i = 0; i < len; i++) data[i] = i2c_read(i < len - 1);
    i2c_stop();
    return true;
}

static bool ms_reset_and_prom(void) {
    if (!ms_command(0x1E)) return false;
    sleep_ms(3);                             // PROM reload, 2.8 ms
    for (int i = 0; i < 8; i++) {
        uint8_t b[2];
        if (!ms_read((uint8_t)(0xA0 + 2 * i), b, 2)) return false;
        prom[i] = (uint16_t)((b[0] << 8) | b[1]);
    }
    return true;
}

static bool ms_convert(uint8_t cmd, uint32_t *out) {
    if (!ms_command(cmd)) return false;
    sleep_ms(10);                            // OSR 4096: 9.04 ms max
    uint8_t b[3];
    if (!ms_read(0x00, b, 3)) return false;
    *out = ((uint32_t)b[0] << 16) | ((uint32_t)b[1] << 8) | b[2];
    return *out != 0;
}

static bool ms_sample(ms5611_reading_t *r, uint32_t *d1, uint32_t *d2) {
    if (!ms_convert(0x58, d2)) return false;   // D2, OSR 4096
    if (!ms_convert(0x48, d1)) return false;   // D1, OSR 4096
    *r = ms5611_compensate(prom, *d1, *d2);
    return true;
}

// ---------------------------------------------------------------------------
// Diagnosis

static const char *level_name(int pu, int pd) {
    if (pu && !pd) return "floating (follows the pull) - nothing driving it";
    if (pu && pd)  return "HIGH - something drives it high";
    if (!pu && !pd) return "LOW - something holds it low";
    return "inverted?!";
}

static void line_check(void) {
    static const struct { uint pin; const char *name; } L[] = {
        { PIN_MISO, "GPIO16 MISO / SDO" }, { PIN_SCK, "GPIO18 SCK / SCL" },
        { PIN_MOSI, "GPIO19 MOSI / SDA" }, { PIN_CSB, "GPIO21 CS / CSB" },
    };
    cdc_printf("1. Line levels with nothing driven by the RP2040 (radio held in reset):\n");
    for (size_t i = 0; i < sizeof(L) / sizeof(L[0]); i++) {
        gpio_init(L[i].pin);
        gpio_set_dir(L[i].pin, GPIO_IN);
        gpio_pull_up(L[i].pin);   sleep_us(500); int pu = gpio_get(L[i].pin);
        gpio_pull_down(L[i].pin); sleep_us(500); int pd = gpio_get(L[i].pin);
        cdc_printf("   %-20s %s\n", L[i].name, level_name(pu, pd));
    }
    gpio_disable_pulls(PIN_MISO);
    gpio_disable_pulls(PIN_CSB);

    // Can GPIO 21 pull CSB low at all? If it still reads high while driven
    // low, the net is tied hard to 3.3 V. Only a few microseconds, so a
    // short costs nothing.
    gpio_put(PIN_CSB, 0);
    gpio_set_dir(PIN_CSB, GPIO_OUT);
    sleep_us(5);
    int driven_low = gpio_get(PIN_CSB);
    gpio_set_dir(PIN_CSB, GPIO_IN);
    cdc_printf("   GPIO21 driven low reads %d -> %s\n", driven_low,
        driven_low ? "CSB is tied hard to 3.3 V (in I2C mode that just means address 0x76)"
                   : "drives fine (any pull-up there is a resistor)");

    // CSB back to a driven level for the scans.
    gpio_put(PIN_CSB, 0);
    gpio_set_dir(PIN_CSB, GPIO_OUT);
}

// Proves the bit-banging itself: the same code on the BNO055's bus
// (GPIO 4 SDA / 5 SCL, which has real pull-ups) must find it at 0x28/0x29.
static void self_check(void) {
    bus_setup(5, 4);
    scl_stuck = false;
    bus_recover();
    char list[64] = "";
    for (uint8_t a = 0x08; a <= 0x77; a++) {
        if (probe(a)) {
            size_t l = strlen(list);
            if (l < sizeof(list) - 6) snprintf(list + l, sizeof(list) - l, " 0x%02X", a);
        }
    }
    cdc_printf("0. Bit-bang self-check on the IMU bus (GPIO5 SCL, GPIO4 SDA): %s%s\n",
        list[0] ? "ACK from" : "NOTHING - the bit-banging itself is broken, ignore the results below", list);
    gpio_disable_pulls(4);
    gpio_disable_pulls(5);
}

static void scan_all(uint scl, uint sda, const char *label) {
    cdc_printf("   %s (SCL GPIO%u, SDA GPIO%u):\n", label, scl, sda);
    bus_setup(scl, sda);
    cdc_printf("     idle SCL=%d SDA=%d\n", gpio_get(scl), gpio_get(sda));
    for (int csb = 0; csb < 2; csb++) {
        gpio_put(PIN_CSB, csb);
        sleep_us(200);
        scl_stuck = false;
        bus_recover();
        int n = 0;
        char list[96] = "";
        for (uint8_t a = 0x08; a <= 0x77; a++) {
            if (probe(a)) {
                n++;
                size_t l = strlen(list);
                if (l < sizeof(list) - 6) snprintf(list + l, sizeof(list) - l, " 0x%02X", a);
                if (!found && (a == 0x76 || a == 0x77)) {
                    found = true;
                    addr = a;
                }
            }
        }
        cdc_printf("     CSB %s: %s%s%s\n", csb ? "high" : "low ",
            n ? "ACK from" : "no device answered", list, scl_stuck ? "  (SCL didn't rise - held low?)" : "");
        if (found) return;   // keep CSB and the pin mapping that worked
    }
}

static void print_reading(void) {
    ms5611_reading_t r;
    uint32_t d1, d2;
    if (!ms_sample(&r, &d1, &d2)) {
        cdc_printf("read FAILED (no ACK or ADC returned 0)\n");
        return;
    }
    double alt = 44330.77 * (1.0 - pow(r.pressure_pa / 101325.0, 0.190263));
    cdc_printf("P %ld Pa (%.2f hPa)  T %ld.%02ld C  ISA alt %.1f m  [D1 %lu D2 %lu]\n",
        (long)r.pressure_pa, r.pressure_pa / 100.0,
        (long)(r.temperature_c100 / 100), (long)labs(r.temperature_c100 % 100), alt,
        (unsigned long)d1, (unsigned long)d2);
}

static void diagnose(void) {
    found = false;
    prom_ok = false;
    streaming = false;
    cdc_printf("\n=== MS5611 I2C-mode test (I2C half-period %u us) ===\n", half_us);
    self_check();
    line_check();

    cdc_printf("2. I2C scan, every address 0x08-0x77, CSB low then high:\n");
    scan_all(PIN_SCK, PIN_MOSI, "as wired");
    if (!found) scan_all(PIN_MOSI, PIN_SCK, "SCL/SDA swapped (in case the board swaps them)");
    if (!found) {
        cdc_printf("RESULT: no MS5611 at 0x76/0x77 with either pin mapping.\n");
        cdc_printf("  Next: check 3.3 V at its VDD, PS really at 3.3 V, solder joints, and that\n");
        cdc_printf("  SCLK/SDA reach GPIO 18/19 (try HALF 200 for a slower clock, then SCAN).\n");
        return;
    }
    cdc_printf("   -> MS5611 at 0x%02X (SCL GPIO%u, SDA GPIO%u, CSB %s)\n",
        addr, scl_pin, sda_pin, gpio_get(PIN_CSB) ? "high" : "low");

    cdc_printf("3. Reset + calibration PROM:\n");
    if (!ms_reset_and_prom()) {
        cdc_printf("RESULT: answers its address but the PROM read failed.\n");
        return;
    }
    prom_ok = ms5611_prom_ok(prom);
    cdc_printf("   %04X %04X %04X %04X %04X %04X %04X %04X  CRC %s (stored %X, computed %X)\n",
        prom[0], prom[1], prom[2], prom[3], prom[4], prom[5], prom[6], prom[7],
        prom_ok ? "OK" : "BAD", prom[7] & 0xF, ms5611_crc4(prom));
    cdc_printf("   C1 %u C2 %u C3 %u C4 %u C5 %u C6 %u\n", prom[1], prom[2], prom[3], prom[4], prom[5], prom[6]);

    cdc_printf("4. First readings:\n   ");
    print_reading();
    cdc_printf("   ");
    print_reading();
    if (prom_ok) {
        cdc_printf("RESULT: the MS5611 WORKS in I2C mode on this wiring. Streaming every 500 ms (STREAM OFF to stop).\n");
        streaming = true;
    } else {
        cdc_printf("RESULT: talks I2C, but the calibration CRC is bad - readings can't be trusted.\n");
    }
}

static void noise(void) {
    double sum = 0, sum2 = 0;
    int n = 0;
    for (int i = 0; i < 50; i++) {
        ms5611_reading_t r;
        uint32_t d1, d2;
        if (!ms_sample(&r, &d1, &d2)) continue;
        sum += r.pressure_pa;
        sum2 += (double)r.pressure_pa * r.pressure_pa;
        n++;
    }
    if (n < 2) {
        cdc_printf("NOISE: only %d good readings of 50\n", n);
        return;
    }
    double mean = sum / n, sd = sqrt(fmax(0.0, sum2 / n - mean * mean));
    cdc_printf("NOISE: %d/50 good, mean %.1f Pa, std dev %.2f Pa (~%.0f cm)\n", n, mean, sd, sd * 8.4);
}

// ---------------------------------------------------------------------------
// Console

void usb_command_handle_line(const char *line_in) {
    const char *rest;
    if (usb_command_match(line_in, "SCAN")) { diagnose(); return; }
    if (usb_command_match(line_in, "BOOTSEL")) {
        cdc_printf("Rebooting into the USB bootloader\n");
        sleep_ms(100);
        reset_usb_boot(0, 0);
    }
    if (usb_command_match(line_in, "NOISE")) {
        if (found) noise(); else cdc_printf("No MS5611 found - SCAN first\n");
        return;
    }
    if (usb_command_match(line_in, "READ")) {
        if (found) print_reading(); else cdc_printf("No MS5611 found - SCAN first\n");
        return;
    }
    if ((rest = usb_command_match(line_in, "STREAM"))) {
        while (*rest == ' ') rest++;
        streaming = found && strcmp(rest, "ON") == 0;
        cdc_printf("Stream %s\n", streaming ? "on" : "off");
        return;
    }
    if ((rest = usb_command_match(line_in, "HALF"))) {
        long v = strtol(rest, NULL, 10);
        if (v >= 5 && v <= 1000) half_us = (uint)v;
        cdc_printf("I2C half-period %u us (~%u Hz) - SCAN to retry\n", half_us, 500000u / half_us);
        return;
    }
    cdc_printf("SCAN | READ | STREAM ON|OFF | NOISE | HALF <us> | BOOTSEL\n");
}

int main(void) {
    usb_device_start();

    // Radio quiet before anything touches SCK/MOSI: CS high, held in reset.
    gpio_init(PIN_RADIO_CS);
    gpio_put(PIN_RADIO_CS, 1);
    gpio_set_dir(PIN_RADIO_CS, GPIO_OUT);
    gpio_init(PIN_RADIO_RST);
    gpio_put(PIN_RADIO_RST, 0);
    gpio_set_dir(PIN_RADIO_RST, GPIO_OUT);

    // Same identity as the flight computer so `spacenav bootloader
    // --device flight` can take it back to the bootloader.
    const dl_device_info_t info = {
        .device_type  = DL_DEVICE_TYPE_FLIGHT,
        .fw_version   = SPACENAV_FW_VERSION,
        .capabilities = 0,
    };
    device_link_init(&info);

    sleep_ms(3000);   // time to open the console
    diagnose();

    uint64_t next = time_us_64();
    while (true) {
        usb_command_task();
        device_link_task();
        if (streaming && time_us_64() >= next) {
            next = time_us_64() + 500000;
            print_reading();
        }
    }
}
