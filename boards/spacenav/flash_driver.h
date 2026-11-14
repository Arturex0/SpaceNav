#ifndef FLASH_DRIVER_H
#define FLASH_DRIVER_H

// W25N04KV SPI NAND flash (512 MB) on SPI1: CS 25, SCK 26, MISO 24, MOSI 27.
//
// Implements log_nand.h for the flight log, plus bring-up, ID check, bus
// speed selection and a bus test. Page transfers use DMA; programs and
// erases are started and then polled, so the caller never waits through the
// chip's busy time (0.25-0.7 ms per page, 2-10 ms per block erase).
//
// Bus speed: flash_init() starts at 1 MHz, reads the ID, then tries the
// fastest clock first (FLASH_SPI_FAST_HZ) and keeps the first one at which
// the ID and a page read back identically to 1 MHz. Writes are checked by
// flash_bus_test() (the LOG BUSTEST console command).

#include <stdbool.h>
#include <stdint.h>
#include "log_nand.h"

#define FLASH_SPI_PORT   spi1
#define FLASH_CS_PIN     25
#define FLASH_CLK_PIN    26
#define FLASH_MISO_PIN   24
#define FLASH_MOSI_PIN   27

#define FLASH_SPI_SLOW_HZ   (1000u * 1000u)
#define FLASH_SPI_FAST_HZ   (31250u * 1000u)   // RP2040 at 125 MHz: clk_peri / 4

// Status register addresses (read with 0Fh, write with 1Fh).
#define W25N_PROTECTION_REG 0xA0
#define W25N_CONFIG_REG     0xB0
#define W25N_STATUS_REG     0xC0

typedef enum {
    FLASH_ID_OK = 0,
    FLASH_ID_NOT_RESPONDING, // id bytes read back all-0x00 or all-0xFF - nothing on the bus
    FLASH_ID_MISMATCH,       // responds, but not with the expected W25N signature
} flash_id_status_t;

// Bus, reset, registers (protection off, ECC on, buffer read mode), DMA,
// and the bus speed. Safe to call when no chip answers (it stays at 1 MHz).
void flash_init(void);
bool flash_is_initialized(void);
flash_id_status_t flash_check_id(void);

uint8_t flash_read_register(uint8_t reg);
void    flash_write_register(uint8_t reg, uint8_t value);

// The SPI clock in use, Hz (the actual rate, not the requested one).
uint32_t flash_clock_hz(void);

// Bad-block marks on page 0's spare area: the first two spare bytes.
// Factory-good blocks read FFh FFh.
void flash_read_bad_block_mark(uint32_t block, uint8_t mark[2]);

// Erases `block`, writes `pages` pseudo-random pages, reads them back and
// compares, at the current clock. Destroys the block's contents. Reports
// how many bytes differed and the measured throughput. Blocking.
typedef struct {
    bool     ok;
    uint32_t bad_bytes;
    uint32_t write_kbps;   // kB/s, programming included
    uint32_t read_kbps;    // kB/s
} flash_bus_test_t;
flash_bus_test_t flash_bus_test(uint32_t block, uint32_t pages);

// DMA transfers that didn't finish in time (bytes lost on the bus) and
// were stopped. Should stay 0.
uint32_t flash_dma_timeouts(void);

// Raw page read for diagnostics and the USB drive (same as nand_read).
static inline int flash_read(uint32_t page, uint16_t col, void *buf, uint16_t len) {
    return nand_read(page, col, buf, len) == NAND_FAIL ? -1 : 0;
}

#endif
