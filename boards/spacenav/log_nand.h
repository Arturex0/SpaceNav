#ifndef LOG_NAND_H
#define LOG_NAND_H

// The NAND operations the flight log needs, and the chip's geometry.
//
// flash_driver.c implements these for the W25N04KV on the board; the host
// tests implement them with a simulated chip (tests/host/stub/nand_sim.c)
// so the whole log store (log_store.c) can be tested on a computer,
// including bad blocks and power cuts.
//
// W25N04KV (datasheet rev C, 2022): 4096 blocks x 64 pages x 2048 bytes
// (+128 spare bytes per page, of which we use none), pages programmed in
// order within a block, ~100k erase cycles, up to 80 bad blocks.
// Worst cases: page read 60 us, page program 700 us, block erase 10 ms.

#include <stdbool.h>
#include <stdint.h>

#define NAND_PAGE_SIZE        2048u
#define NAND_PAGES_PER_BLOCK  64u
#ifndef NAND_BLOCK_COUNT
#define NAND_BLOCK_COUNT      4096u   // the host tests build with a smaller chip
#endif
#define NAND_PAGE_COUNT       (NAND_PAGES_PER_BLOCK * NAND_BLOCK_COUNT)
#define NAND_BLOCK_BYTES      (NAND_PAGE_SIZE * NAND_PAGES_PER_BLOCK)

// Spare-area byte that carries the factory bad-block mark (non-FFh on page 0
// of a bad block). The log never writes the spare area, so this byte stays
// FFh on every good block it uses.
#define NAND_SPARE_MARK_COL   2048u

typedef enum {
    NAND_OK       = 0,
    NAND_BUSY     = 1,   // nand_poll(): the program / erase is still running
    NAND_FAIL     = -1,  // the chip reported a program or erase failure, or a timeout
    NAND_ECC_FAIL = -2,  // nand_read(): uncorrectable bit errors (the data is still copied)
} nand_status_t;

// Blocking: page read into the chip's buffer, then `len` bytes from column
// `col`. ~60 us + the transfer. Waits for any operation still running.
nand_status_t nand_read(uint32_t page, uint16_t col, void *buf, uint16_t len);

// Starts programming one page (NAND_PAGE_SIZE bytes of main area; the spare
// area is left FFh) and returns once the chip is busy with it. Finish with
// nand_poll(). Only one program / erase can be outstanding.
nand_status_t nand_program_start(uint32_t page, const uint8_t *data);

// Starts erasing one block. Finish with nand_poll().
nand_status_t nand_erase_start(uint32_t block);

// NAND_BUSY while the last program / erase runs; then NAND_OK or NAND_FAIL
// (reported once). NAND_OK when nothing was started.
nand_status_t nand_poll(void);

// Bus ownership, for the USB drive (core 1) reading while the log (core 0)
// writes. The log holds it from starting an operation until it completes.
void nand_lock(void);
bool nand_try_lock(void);
void nand_unlock(void);

#endif
