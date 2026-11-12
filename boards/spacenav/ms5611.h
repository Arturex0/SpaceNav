#ifndef MS5611_H
#define MS5611_H

#include <stdbool.h>
#include <stdint.h>

#include "hardware/spi.h"

// TE MS5611-01BA03 barometric pressure sensor (MS561101BA03-50), SPI mode.
//
// The chip has no registers - only commands: reset, start a pressure (D1)
// or temperature (D2) conversion, read the 24-bit result, and read the
// 16-bit factory calibration words from PROM. A conversion runs on its
// own after its command; the result has to be read with ADC_READ once it
// has finished, and reads as 0 if it hasn't (or if no conversion was
// started). The result is held until the next conversion command, so
// reading late is fine.
//
// SPI mode 0 or 3, MSB first, up to 20 MHz. CSB is active low; SDO is
// released while CSB is high, so the chip can share a bus.
//
// This file is only the chip: commands, the PROM and its CRC, and the
// datasheet's compensation maths. Scheduling, health and logging are in
// baro.c.

// Oversampling ratio. Higher = less noise, longer conversion. The value
// is the offset added to the D1/D2 command byte.
typedef enum {
    MS5611_OSR_256  = 0x00,
    MS5611_OSR_512  = 0x02,
    MS5611_OSR_1024 = 0x04,
    MS5611_OSR_2048 = 0x06,
    MS5611_OSR_4096 = 0x08,
} ms5611_osr_t;

typedef struct {
    spi_inst_t *spi;
    uint        pin_cs;
    // PROM words 0..7: 0 = factory data, 1..6 = C1..C6, 7 = serial + CRC4.
    uint16_t    prom[8];
    bool        prom_valid;   // read back with a matching CRC
} ms5611_t;

// Compensated reading.
typedef struct {
    int32_t pressure_pa;      // Pa (= 0.01 mbar, the datasheet's P unit)
    int32_t temperature_c100; // 0.01 degC (the datasheet's TEMP unit)
} ms5611_reading_t;

// CSB as an output, driven high (deselected). Does not touch the SPI
// peripheral or its pins - the bus is shared and set up by the caller.
void ms5611_init_cs(ms5611_t *dev, spi_inst_t *spi, uint pin_cs);

// Sends RESET, waits the 2.8 ms PROM reload, then reads and CRC-checks all
// eight PROM words. True if the CRC matched. A missing chip reads all
// 0x0000 or all 0xFFFF, which is rejected even though the CRC of those
// happens to be consistent for one of them.
bool ms5611_reset_and_read_prom(ms5611_t *dev);

// The same in two halves, for callers that can't block: send RESET, then
// at least MS5611_RESET_US later read the PROM (true if the CRC matched).
#define MS5611_RESET_US 3000
void ms5611_reset(ms5611_t *dev);
bool ms5611_read_prom(ms5611_t *dev);

// Starts a conversion and returns immediately. Wait at least
// ms5611_conversion_us(osr) before ms5611_read_adc().
void ms5611_start_pressure(ms5611_t *dev, ms5611_osr_t osr);
void ms5611_start_temperature(ms5611_t *dev, ms5611_osr_t osr);

// The 24-bit result of the last conversion. 0 means the conversion
// wasn't finished, was never started, or the chip isn't answering.
uint32_t ms5611_read_adc(ms5611_t *dev);

// Datasheet maximum conversion time for an OSR, plus a small margin.
uint32_t ms5611_conversion_us(ms5611_osr_t osr);

// --- Pure functions (no hardware) - unit-tested on the host -----------

// AN520 CRC-4 over the eight PROM words (word 7's low nibble, the stored
// CRC, is excluded). Returns the 4-bit CRC.
uint8_t ms5611_crc4(const uint16_t prom[8]);

// True if prom[7]'s low nibble matches the CRC of the rest, and the
// coefficients aren't the all-0 / all-1 pattern of an absent chip.
bool ms5611_prom_ok(const uint16_t prom[8]);

// Datasheet first- and second-order compensation of raw D1 (pressure) and
// D2 (temperature) with the PROM coefficients C1..C6 (prom[1..6]).
ms5611_reading_t ms5611_compensate(const uint16_t prom[8], uint32_t d1, uint32_t d2);

#endif
