#include "ms5611.h"

#include "hardware/gpio.h"
#include "pico/time.h"

// Commands (datasheet, "Commands").
#define CMD_RESET       0x1E
#define CMD_CONVERT_D1  0x40    // + OSR offset
#define CMD_CONVERT_D2  0x50    // + OSR offset
#define CMD_ADC_READ    0x00
#define CMD_PROM_READ   0xA0    // + 2 * word address (0..7)

// ---------------------------------------------------------------------------
// SPI primitives - CSB framed, same shape as the SX127x driver's.

static inline void cs_select(const ms5611_t *dev)   { gpio_put(dev->pin_cs, 0); }
static inline void cs_deselect(const ms5611_t *dev) { gpio_put(dev->pin_cs, 1); }

static void send_command(ms5611_t *dev, uint8_t cmd) {
    cs_select(dev);
    spi_write_blocking(dev->spi, &cmd, 1);
    cs_deselect(dev);
}

// One command byte, then `len` bytes clocked out (MSB first).
static void command_read(ms5611_t *dev, uint8_t cmd, uint8_t *data, size_t len) {
    cs_select(dev);
    spi_write_blocking(dev->spi, &cmd, 1);
    spi_read_blocking(dev->spi, 0x00, data, len);
    cs_deselect(dev);
}

// ---------------------------------------------------------------------------
// Hardware

void ms5611_init_cs(ms5611_t *dev, spi_inst_t *spi, uint pin_cs) {
    dev->spi = spi;
    dev->pin_cs = pin_cs;
    dev->prom_valid = false;
    for (int i = 0; i < 8; i++) dev->prom[i] = 0;

    // Level before direction, so the line never glitches low (selected).
    gpio_init(pin_cs);
    gpio_put(pin_cs, 1);
    gpio_set_dir(pin_cs, GPIO_OUT);
}

// RESET reloads the PROM into the chip's internal registers: 2.8 ms.
void ms5611_reset(ms5611_t *dev) {
    send_command(dev, CMD_RESET);
}

bool ms5611_reset_and_read_prom(ms5611_t *dev) {
    ms5611_reset(dev);
    sleep_us(MS5611_RESET_US);
    return ms5611_read_prom(dev);
}

bool ms5611_read_prom(ms5611_t *dev) {
    for (int i = 0; i < 8; i++) {
        uint8_t b[2] = { 0, 0 };
        command_read(dev, (uint8_t)(CMD_PROM_READ + 2 * i), b, 2);
        dev->prom[i] = (uint16_t)((b[0] << 8) | b[1]);
    }
    dev->prom_valid = ms5611_prom_ok(dev->prom);
    return dev->prom_valid;
}

void ms5611_start_pressure(ms5611_t *dev, ms5611_osr_t osr) {
    send_command(dev, (uint8_t)(CMD_CONVERT_D1 + osr));
}

void ms5611_start_temperature(ms5611_t *dev, ms5611_osr_t osr) {
    send_command(dev, (uint8_t)(CMD_CONVERT_D2 + osr));
}

uint32_t ms5611_read_adc(ms5611_t *dev) {
    uint8_t b[3] = { 0, 0, 0 };
    command_read(dev, CMD_ADC_READ, b, 3);
    return ((uint32_t)b[0] << 16) | ((uint32_t)b[1] << 8) | b[2];
}

uint32_t ms5611_conversion_us(ms5611_osr_t osr) {
    // Datasheet maximum conversion times, plus 100 us.
    switch (osr) {
        case MS5611_OSR_256:  return  600 + 100;
        case MS5611_OSR_512:  return 1170 + 100;
        case MS5611_OSR_1024: return 2280 + 100;
        case MS5611_OSR_2048: return 4540 + 100;
        case MS5611_OSR_4096: return 9040 + 100;
    }
    return 9040 + 100;
}

// ---------------------------------------------------------------------------
// Pure functions

uint8_t ms5611_crc4(const uint16_t prom_in[8]) {
    // AN520: CRC over all 16 bytes of the PROM with the CRC nibble itself
    // (and the rest of word 7's low byte) zeroed.
    uint16_t prom[8];
    for (int i = 0; i < 8; i++) prom[i] = prom_in[i];
    prom[7] &= 0xFF00;

    uint16_t rem = 0;
    for (int cnt = 0; cnt < 16; cnt++) {
        if (cnt & 1) rem ^= (uint16_t)(prom[cnt >> 1] & 0x00FF);
        else         rem ^= (uint16_t)(prom[cnt >> 1] >> 8);
        for (int bit = 8; bit > 0; bit--) {
            if (rem & 0x8000) rem = (uint16_t)((rem << 1) ^ 0x3000);
            else              rem = (uint16_t)(rem << 1);
        }
    }
    return (uint8_t)((rem >> 12) & 0x0F);
}

bool ms5611_prom_ok(const uint16_t prom[8]) {
    // A floating or absent MISO reads every word the same (all 0x0000 with
    // the line pulled low, all 0xFFFF pulled high). All-zero even passes
    // the CRC, so reject both patterns outright, and any zero coefficient
    // (no real part has one).
    bool all_zero = true, all_ones = true;
    for (int i = 0; i < 8; i++) {
        if (prom[i] != 0x0000) all_zero = false;
        if (prom[i] != 0xFFFF) all_ones = false;
    }
    if (all_zero || all_ones) return false;
    for (int i = 1; i <= 6; i++) {
        if (prom[i] == 0) return false;
    }
    return (prom[7] & 0x000F) == ms5611_crc4(prom);
}

ms5611_reading_t ms5611_compensate(const uint16_t prom[8], uint32_t d1, uint32_t d2) {
    const int64_t c1 = prom[1], c2 = prom[2], c3 = prom[3];
    const int64_t c4 = prom[4], c5 = prom[5], c6 = prom[6];

    // First order (datasheet, "Pressure and temperature calculation").
    int64_t dt   = (int64_t)d2 - c5 * 256;                  // D2 - C5 * 2^8
    int64_t temp = 2000 + (dt * c6) / 8388608;              // 2000 + dT * C6 / 2^23
    int64_t off  = c2 * 65536 + (c4 * dt) / 128;            // C2 * 2^16 + C4 * dT / 2^7
    int64_t sens = c1 * 32768 + (c3 * dt) / 256;            // C1 * 2^15 + C3 * dT / 2^8

    // Second order, below 20 degC ("Second order temperature compensation").
    if (temp < 2000) {
        int64_t t2    = (dt * dt) / 2147483648LL;           // dT^2 / 2^31
        int64_t d     = temp - 2000;
        int64_t off2  = 5 * d * d / 2;
        int64_t sens2 = 5 * d * d / 4;
        if (temp < -1500) {
            int64_t e = temp + 1500;
            off2  += 7 * e * e;
            sens2 += 11 * e * e / 2;
        }
        temp -= t2;
        off  -= off2;
        sens -= sens2;
    }

    int64_t p = (((int64_t)d1 * sens) / 2097152 - off) / 32768;   // (D1 * SENS / 2^21 - OFF) / 2^15

    ms5611_reading_t r = {
        .pressure_pa      = (int32_t)p,
        .temperature_c100 = (int32_t)temp,
    };
    return r;
}
