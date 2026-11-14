// W25N04KV SPI NAND driver - see flash_driver.h and log_nand.h.

#include "flash_driver.h"
#include "cdc_device.h"
#include "crash_report.h"
#include "pico.h"

#include "pico/stdlib.h"
#include "pico/mutex.h"
#include "hardware/sync.h"
#include "hardware/dma.h"
#include "hardware/gpio.h"
#include "hardware/spi.h"

#include <string.h>

// Instructions (datasheet section 8.1).
#define CMD_RESET       0xFF
#define CMD_JEDEC_ID    0x9F
#define CMD_READ_SR     0x0F
#define CMD_WRITE_SR    0x1F
#define CMD_WRITE_EN    0x06
#define CMD_BLOCK_ERASE 0xD8
#define CMD_LOAD        0x02   // Load Program Data: column, data; unloaded bytes become FFh
#define CMD_EXECUTE     0x10   // Program Execute: page address
#define CMD_PAGE_READ   0x13   // Page Data Read: page address -> data buffer
#define CMD_READ_DATA   0x03   // Read Data (buffer read mode): column, 1 dummy, data

// Status register 3 (C0h).
#define SR_BUSY       0x01
#define SR_E_FAIL     0x04
#define SR_P_FAIL     0x08
#define SR_ECC_MASK   0x30
#define SR_ECC_UNCORR 0x20   // ECC-1:ECC-0 = 10: bit flips detected, not corrected

// Configuration register (B0h): ECC-E and BUF (buffer read mode).
#define CONFIG_ECC_E  0x10
#define CONFIG_BUF    0x08

#define ID_MANUFACTURER 0xEF
#define ID_MEMORY_TYPE  0xAA
#define ID_CAPACITY     0x23   // 4 Gbit

// Generous limits on the datasheet maxima (60 us / 700 us / 10 ms).
#define READ_TIMEOUT_US     2000u
#define PROGRAM_TIMEOUT_US  5000u
#define ERASE_TIMEOUT_US    30000u
#define RESET_TIMEOUT_US    10000u

// Below this many bytes, plain blocking SPI beats setting up DMA.
#define DMA_MIN_BYTES 32u

static bool initialized = false;
static uint32_t clock_hz = 0;
static int dma_tx = -1, dma_rx = -1;
static recursive_mutex_t bus_mutex;
static volatile uint32_t dma_timeouts = 0;

#define DMA_TIMEOUT_US 50000u   // 2 kB takes 16 ms even at 1 MHz

static enum { OP_NONE, OP_PROGRAM, OP_ERASE } op = OP_NONE;
static uint64_t op_deadline_us = 0;

// ---------------------------------------------------------------- SPI

static inline void cs_low(void)  { gpio_put(FLASH_CS_PIN, 0); }
static inline void cs_high(void) { gpio_put(FLASH_CS_PIN, 1); }

// Moves `len` bytes with two DMA channels: TX from `tx` (or zeros), RX into
// `rx` (or discarded), so the SPI FIFOs never stall or overrun. Never waits
// forever: if the transfer doesn't finish in time (bytes lost), both
// channels are stopped, the FIFO drained, and it reports failure.
static bool spi_dma(const uint8_t *tx, uint8_t *rx, size_t len) {
    // The zero byte the TX channel sends must be in RAM. Read from flash
    // (a const), the transfer sometimes never finished when core 1 served
    // the USB drive: diagnosed 2026-11-14 with crash_report (core 1 stuck
    // in CRASH_STAGE_NAND_DATA), gone with this in RAM.
    static uint8_t zero = 0;
    static uint8_t sink;

    dma_channel_config ct = dma_channel_get_default_config((uint)dma_tx);
    channel_config_set_transfer_data_size(&ct, DMA_SIZE_8);
    channel_config_set_dreq(&ct, spi_get_dreq(FLASH_SPI_PORT, true));
    channel_config_set_read_increment(&ct, tx != NULL);
    channel_config_set_write_increment(&ct, false);
    dma_channel_configure((uint)dma_tx, &ct, &spi_get_hw(FLASH_SPI_PORT)->dr,
                          tx ? tx : &zero, len, false);

    dma_channel_config cr = dma_channel_get_default_config((uint)dma_rx);
    channel_config_set_transfer_data_size(&cr, DMA_SIZE_8);
    channel_config_set_dreq(&cr, spi_get_dreq(FLASH_SPI_PORT, false));
    channel_config_set_read_increment(&cr, false);
    channel_config_set_write_increment(&cr, rx != NULL);
    dma_channel_configure((uint)dma_rx, &cr, rx ? rx : &sink,
                          &spi_get_hw(FLASH_SPI_PORT)->dr, len, false);

    dma_start_channel_mask((1u << dma_tx) | (1u << dma_rx));
    uint64_t deadline = time_us_64() + DMA_TIMEOUT_US;
    while (dma_channel_is_busy((uint)dma_rx) || dma_channel_is_busy((uint)dma_tx)) {
        if (time_us_64() > deadline) {
            dma_channel_abort((uint)dma_tx);
            dma_channel_abort((uint)dma_rx);
            while (spi_is_busy(FLASH_SPI_PORT)) tight_loop_contents();
            while (spi_is_readable(FLASH_SPI_PORT)) (void)spi_get_hw(FLASH_SPI_PORT)->dr;
            spi_get_hw(FLASH_SPI_PORT)->icr = SPI_SSPICR_RORIC_BITS;
            dma_timeouts++;
            return false;
        }
    }
    return true;
}

static bool spi_out(const uint8_t *data, size_t len) {
    if (len >= DMA_MIN_BYTES && dma_tx >= 0) return spi_dma(data, NULL, len);
    spi_write_blocking(FLASH_SPI_PORT, data, len);
    return true;
}

static bool spi_in(uint8_t *data, size_t len) {
    if (len >= DMA_MIN_BYTES && dma_rx >= 0) return spi_dma(NULL, data, len);
    spi_read_blocking(FLASH_SPI_PORT, 0, data, len);
    return true;
}

static void command(const uint8_t *cmd, size_t len) {
    cs_low();
    spi_write_blocking(FLASH_SPI_PORT, cmd, len);
    cs_high();
}

static void write_enable(void) {
    const uint8_t c = CMD_WRITE_EN;
    command(&c, 1);
}

static void page_command(uint8_t instr, uint32_t page) {
    const uint8_t c[4] = { instr, (uint8_t)(page >> 16), (uint8_t)(page >> 8), (uint8_t)page };
    command(c, sizeof c);
}

uint8_t flash_read_register(uint8_t reg) {
    const uint8_t c[2] = { CMD_READ_SR, reg };
    uint8_t v = 0;
    cs_low();
    spi_write_blocking(FLASH_SPI_PORT, c, 2);
    spi_read_blocking(FLASH_SPI_PORT, 0, &v, 1);
    cs_high();
    return v;
}

void flash_write_register(uint8_t reg, uint8_t value) {
    const uint8_t c[3] = { CMD_WRITE_SR, reg, value };
    command(c, sizeof c);
}

// Polls BUSY until clear; returns the last status (with SR_BUSY set on timeout).
static uint8_t wait_ready(uint32_t timeout_us) {
    uint64_t deadline = time_us_64() + timeout_us;
    uint8_t sr;
    do {
        sr = flash_read_register(W25N_STATUS_REG);
        if (!(sr & SR_BUSY)) return sr;
    } while (time_us_64() < deadline);
    return sr;
}

// ---------------------------------------------------------------- log_nand.h

void nand_lock(void)   { recursive_mutex_enter_blocking(&bus_mutex); }
void nand_unlock(void) { recursive_mutex_exit(&bus_mutex); }
bool nand_lock_timeout_us(uint32_t timeout_us) {
    return recursive_mutex_enter_timeout_us(&bus_mutex, timeout_us);
}

// Records the step on core 1 only (for crash_report's stall detector).
static inline void stage(uint32_t s) { if (get_core_num() == 1) crash_core1_stage = s; }

static nand_status_t read_locked(uint32_t page, uint16_t col, void *buf, uint16_t len) {
    // A program or erase still running has to finish before the data
    // buffer can be reloaded (its owner polls the result later: reading a
    // page doesn't clear the fail bits).
    stage(CRASH_STAGE_NAND_WAIT);
    if (op != OP_NONE && (wait_ready(ERASE_TIMEOUT_US) & SR_BUSY)) return NAND_FAIL;

    stage(CRASH_STAGE_NAND_CMD);
    page_command(CMD_PAGE_READ, page);
    stage(CRASH_STAGE_NAND_TRD);
    uint8_t sr = wait_ready(READ_TIMEOUT_US);
    if (sr & SR_BUSY) return NAND_FAIL;

    stage(CRASH_STAGE_NAND_DATA);
    const uint8_t c[4] = { CMD_READ_DATA, (uint8_t)(col >> 8), (uint8_t)col, 0x00 };
    cs_low();
    spi_write_blocking(FLASH_SPI_PORT, c, sizeof c);
    bool ok = spi_in((uint8_t *)buf, len);
    cs_high();
    if (!ok) return NAND_FAIL;
    return ((sr & SR_ECC_MASK) == SR_ECC_UNCORR) ? NAND_ECC_FAIL : NAND_OK;
}

nand_status_t nand_read(uint32_t page, uint16_t col, void *buf, uint16_t len) {
    if (!initialized || page >= NAND_PAGE_COUNT) return NAND_FAIL;
    nand_lock();
    nand_status_t st = read_locked(page, col, buf, len);
    nand_unlock();
    return st;
}

nand_status_t nand_program_start(uint32_t page, const uint8_t *data) {
    if (!initialized || page >= NAND_PAGE_COUNT) return NAND_FAIL;
    nand_lock();
    nand_status_t st = NAND_FAIL;
    if (!(op != OP_NONE && (wait_ready(ERASE_TIMEOUT_US) & SR_BUSY))) {
        op = OP_NONE;
        write_enable();
        const uint8_t c[3] = { CMD_LOAD, 0x00, 0x00 };   // column 0
        cs_low();
        spi_write_blocking(FLASH_SPI_PORT, c, sizeof c);
        bool ok = spi_out(data, NAND_PAGE_SIZE);
        cs_high();
        if (ok) {
            write_enable();
            page_command(CMD_EXECUTE, page);
            op = OP_PROGRAM;
            op_deadline_us = time_us_64() + PROGRAM_TIMEOUT_US;
            st = NAND_OK;
        }
    }
    nand_unlock();
    return st;
}

nand_status_t nand_erase_start(uint32_t block) {
    if (!initialized || block >= NAND_BLOCK_COUNT) return NAND_FAIL;
    nand_lock();
    nand_status_t st = NAND_FAIL;
    if (!(op != OP_NONE && (wait_ready(ERASE_TIMEOUT_US) & SR_BUSY))) {
        write_enable();
        page_command(CMD_BLOCK_ERASE, block * NAND_PAGES_PER_BLOCK);
        op = OP_ERASE;
        op_deadline_us = time_us_64() + ERASE_TIMEOUT_US;
        st = NAND_OK;
    }
    nand_unlock();
    return st;
}

nand_status_t nand_poll(void) {
    if (op == OP_NONE) return NAND_OK;
    nand_lock();
    nand_status_t st;
    uint8_t sr = flash_read_register(W25N_STATUS_REG);
    if (sr & SR_BUSY) {
        if (time_us_64() < op_deadline_us) st = NAND_BUSY;
        else { op = OP_NONE; st = NAND_FAIL; }
    } else {
        bool failed = (op == OP_PROGRAM) ? (sr & SR_P_FAIL) : (sr & SR_E_FAIL);
        op = OP_NONE;
        st = failed ? NAND_FAIL : NAND_OK;
    }
    nand_unlock();
    return st;
}

uint32_t flash_dma_timeouts(void) { return dma_timeouts; }

// ---------------------------------------------------------------- bring-up

static bool id_ok(void) {
    const uint8_t c = CMD_JEDEC_ID;
    uint8_t id[4] = { 0 };
    cs_low();
    spi_write_blocking(FLASH_SPI_PORT, &c, 1);
    spi_read_blocking(FLASH_SPI_PORT, 0, id, sizeof id);   // id[0] is the dummy byte
    cs_high();
    return id[1] == ID_MANUFACTURER && id[2] == ID_MEMORY_TYPE && id[3] == ID_CAPACITY;
}

flash_id_status_t flash_check_id(void) {
    const uint8_t c = CMD_JEDEC_ID;
    uint8_t id[4] = { 0 };
    cs_low();
    spi_write_blocking(FLASH_SPI_PORT, &c, 1);
    spi_read_blocking(FLASH_SPI_PORT, 0, id, sizeof id);
    cs_high();

    bool all_zero = (id[1] | id[2] | id[3]) == 0x00;
    bool all_ff   = (id[1] & id[2] & id[3]) == 0xFF;
    if (all_zero || all_ff) return FLASH_ID_NOT_RESPONDING;
    if (id[1] != ID_MANUFACTURER || id[2] != ID_MEMORY_TYPE || id[3] != ID_CAPACITY) return FLASH_ID_MISMATCH;
    return FLASH_ID_OK;
}

// Keeps the fastest clock at which the ID, the configuration register and
// the first bytes of page 0 read back exactly as they do at 1 MHz.
static void choose_clock(void) {
    static const uint32_t candidates[] = { FLASH_SPI_FAST_HZ, 20833u * 1000u, 15625u * 1000u, 7813u * 1000u };
    uint8_t reference[64], check[64];

    clock_hz = spi_set_baudrate(FLASH_SPI_PORT, FLASH_SPI_SLOW_HZ);
    if (!id_ok()) return;
    uint8_t config_ref = flash_read_register(W25N_CONFIG_REG);
    if (nand_read(0, 0, reference, sizeof reference) == NAND_FAIL) return;

    for (size_t i = 0; i < sizeof candidates / sizeof candidates[0]; i++) {
        uint32_t actual = spi_set_baudrate(FLASH_SPI_PORT, candidates[i]);
        bool good = true;
        for (int round = 0; round < 4 && good; round++) {
            good = id_ok() && flash_read_register(W25N_CONFIG_REG) == config_ref
                && nand_read(0, 0, check, sizeof check) != NAND_FAIL
                && memcmp(check, reference, sizeof check) == 0;
        }
        if (good) {
            clock_hz = actual;
            return;
        }
        cdc_printf("Flash: %lu Hz failed its read check, trying slower\n", (unsigned long)actual);
    }
    clock_hz = spi_set_baudrate(FLASH_SPI_PORT, FLASH_SPI_SLOW_HZ);
}

void flash_init(void) {
    static bool once = false;
    if (!once) {
        recursive_mutex_init(&bus_mutex);
        dma_tx = dma_claim_unused_channel(true);
        dma_rx = dma_claim_unused_channel(true);
        once = true;
    }

    clock_hz = spi_init(FLASH_SPI_PORT, FLASH_SPI_SLOW_HZ);
    spi_set_format(FLASH_SPI_PORT, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST);   // mode 0

    gpio_init(FLASH_CS_PIN);
    gpio_set_dir(FLASH_CS_PIN, GPIO_OUT);
    gpio_put(FLASH_CS_PIN, 1);
    gpio_set_function(FLASH_CLK_PIN, GPIO_FUNC_SPI);
    gpio_set_function(FLASH_MOSI_PIN, GPIO_FUNC_SPI);
    gpio_set_function(FLASH_MISO_PIN, GPIO_FUNC_SPI);
    // Clean edges for tens of MHz on the board's traces.
    gpio_set_slew_rate(FLASH_CLK_PIN, GPIO_SLEW_RATE_FAST);
    gpio_set_slew_rate(FLASH_MOSI_PIN, GPIO_SLEW_RATE_FAST);
    gpio_set_slew_rate(FLASH_CS_PIN, GPIO_SLEW_RATE_FAST);
    gpio_set_drive_strength(FLASH_CLK_PIN, GPIO_DRIVE_STRENGTH_8MA);
    gpio_set_drive_strength(FLASH_MOSI_PIN, GPIO_DRIVE_STRENGTH_8MA);

    const uint8_t reset = CMD_RESET;
    command(&reset, 1);
    op = OP_NONE;
    initialized = true;
    wait_ready(RESET_TIMEOUT_US);

    flash_write_register(W25N_PROTECTION_REG, 0x00);                  // all blocks writable
    flash_write_register(W25N_CONFIG_REG, CONFIG_ECC_E | CONFIG_BUF); // ECC on, buffer read mode

    choose_clock();
    cdc_printf("Flash: SPI clock %lu kHz\n", (unsigned long)(clock_hz / 1000));
}

bool flash_is_initialized(void) { return initialized; }
uint32_t flash_clock_hz(void)   { return clock_hz; }

void flash_read_bad_block_mark(uint32_t block, uint8_t mark[2]) {
    mark[0] = mark[1] = 0xFF;
    if (nand_read(block * NAND_PAGES_PER_BLOCK, NAND_SPARE_MARK_COL, mark, 2) == NAND_FAIL) {
        mark[0] = mark[1] = 0x00;   // unreadable counts as bad
    }
}

// ---------------------------------------------------------------- bus test

static uint32_t xorshift(uint32_t *s) {
    uint32_t x = *s;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return *s = x;
}

static void fill_pattern(uint8_t *buf, uint32_t seed) {
    uint32_t s = seed * 2654435761u + 1u;
    for (uint32_t i = 0; i < NAND_PAGE_SIZE; i += 4) {
        uint32_t v = xorshift(&s);
        memcpy(buf + i, &v, 4);
    }
}

static nand_status_t wait_op(void) {
    nand_status_t st;
    while ((st = nand_poll()) == NAND_BUSY) { tight_loop_contents(); }
    return st;
}

flash_bus_test_t flash_bus_test(uint32_t block, uint32_t pages) {
    static uint8_t out[NAND_PAGE_SIZE], in[NAND_PAGE_SIZE];
    flash_bus_test_t r = { .ok = false };
    if (!initialized || block >= NAND_BLOCK_COUNT) return r;
    if (pages == 0 || pages > NAND_PAGES_PER_BLOCK) pages = NAND_PAGES_PER_BLOCK;

    nand_lock();
    bool io_ok = nand_erase_start(block) == NAND_OK && wait_op() == NAND_OK;

    uint64_t t0 = time_us_64();
    for (uint32_t p = 0; p < pages && io_ok; p++) {
        fill_pattern(out, block * NAND_PAGES_PER_BLOCK + p);
        io_ok = nand_program_start(block * NAND_PAGES_PER_BLOCK + p, out) == NAND_OK && wait_op() == NAND_OK;
    }
    uint64_t t1 = time_us_64();
    for (uint32_t p = 0; p < pages && io_ok; p++) {
        fill_pattern(out, block * NAND_PAGES_PER_BLOCK + p);
        if (nand_read(block * NAND_PAGES_PER_BLOCK + p, 0, in, NAND_PAGE_SIZE) == NAND_FAIL) { io_ok = false; break; }
        for (uint32_t i = 0; i < NAND_PAGE_SIZE; i++) r.bad_bytes += (in[i] != out[i]);
    }
    uint64_t t2 = time_us_64();

    // Leave the block erased again.
    if (nand_erase_start(block) == NAND_OK) wait_op();
    nand_unlock();

    uint64_t bytes = (uint64_t)pages * NAND_PAGE_SIZE;
    if (t1 > t0) r.write_kbps = (uint32_t)(bytes * 1000u / (t1 - t0));
    if (t2 > t1) r.read_kbps  = (uint32_t)(bytes * 1000u / (t2 - t1));
    r.ok = io_ok && r.bad_bytes == 0;
    return r;
}
