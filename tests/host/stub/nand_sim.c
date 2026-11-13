// Simulated NAND for the host tests - see nand_sim.h.

#include "nand_sim.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PAGE_BYTES (NAND_PAGE_SIZE + SIM_SPARE)

typedef struct {
    uint8_t *data;                    // NULL = erased
    int      last_programmed;         // page index, -1 after erase
    uint8_t  programmed[NAND_PAGES_PER_BLOCK];
} block_t;

static block_t blocks[NAND_BLOCK_COUNT];
static uint64_t clock_us;
static int fail_program_page = -1, fail_erase_block = -1;
static int cut_countdown = -1;
static bool power_off;
static int busy_polls;
static nand_status_t op_result;
static bool op_pending;
static int locked;
static uint32_t n_programs, n_erases;

static void die(const char *msg, uint32_t a) {
    fprintf(stderr, "nand_sim: %s (%u)\n", msg, a);
    abort();
}

static uint8_t *block_data(uint32_t b) {
    if (!blocks[b].data) {
        blocks[b].data = malloc(NAND_PAGES_PER_BLOCK * PAGE_BYTES);
        memset(blocks[b].data, 0xFF, NAND_PAGES_PER_BLOCK * PAGE_BYTES);
    }
    return blocks[b].data;
}

void sim_reset(void) {
    for (uint32_t b = 0; b < NAND_BLOCK_COUNT; b++) {
        free(blocks[b].data);
        blocks[b].data = NULL;
        blocks[b].last_programmed = -1;
        memset(blocks[b].programmed, 0, sizeof blocks[b].programmed);
    }
    clock_us = 0;
    fail_program_page = fail_erase_block = -1;
    cut_countdown = -1;
    power_off = false;
    op_pending = false;
    locked = 0;
    n_programs = n_erases = 0;
}

uint64_t sim_now_us(void) { return clock_us; }
void sim_advance_us(uint64_t us) { clock_us += us; }

void sim_set_spare(uint32_t block, uint8_t b0, uint8_t b1) {
    uint8_t *p = block_data(block);
    p[NAND_PAGE_SIZE] = b0;
    p[NAND_PAGE_SIZE + 1] = b1;
}

void sim_write_raw(uint32_t page, const void *data, uint32_t len) {
    uint32_t b = page / NAND_PAGES_PER_BLOCK, p = page % NAND_PAGES_PER_BLOCK;
    memcpy(block_data(b) + p * PAGE_BYTES, data, len);
    blocks[b].programmed[p] = 1;
    if ((int)p > blocks[b].last_programmed) blocks[b].last_programmed = (int)p;
}

void sim_fail_program(uint32_t page) { fail_program_page = (int)page; }
void sim_fail_erase(uint32_t block) { fail_erase_block = (int)block; }
void sim_cut_after(int ops) { cut_countdown = ops; }
bool sim_power_cut(void) { return power_off; }
void sim_power_on(void) { power_off = false; op_pending = false; locked = 0; cut_countdown = -1; }
uint32_t sim_programs(void) { return n_programs; }
uint32_t sim_erases(void) { return n_erases; }

const uint8_t *sim_page(uint32_t page) {
    uint32_t b = page / NAND_PAGES_PER_BLOCK;
    return blocks[b].data ? blocks[b].data + (page % NAND_PAGES_PER_BLOCK) * PAGE_BYTES : NULL;
}

static bool cut_now(void) {
    if (cut_countdown < 0) return false;
    if (cut_countdown-- > 0) return false;
    power_off = true;
    return true;
}

// ---------------------------------------------------------------- log_nand.h

void nand_lock(void) { if (locked) die("nand_lock while locked (would deadlock)", 0); locked = 1; }
bool nand_try_lock(void) { if (locked) return false; locked = 1; return true; }
void nand_unlock(void) { if (!locked) die("nand_unlock while unlocked", 0); locked = 0; }

nand_status_t nand_read(uint32_t page, uint16_t col, void *buf, uint16_t len) {
    if (page >= NAND_PAGE_COUNT || (uint32_t)col + len > PAGE_BYTES) die("read out of range", page);
    if (op_pending) die("read while a program/erase is in progress", page);
    if (power_off) { memset(buf, 0xFF, len); return NAND_OK; }
    const uint8_t *p = sim_page(page);
    if (p) memcpy(buf, p + col, len); else memset(buf, 0xFF, len);
    return NAND_OK;
}

nand_status_t nand_program_start(uint32_t page, const uint8_t *data) {
    if (page >= NAND_PAGE_COUNT) die("program out of range", page);
    if (op_pending) die("program while busy", page);
    if (power_off) { op_pending = true; busy_polls = 1 << 30; return NAND_OK; }
    uint32_t b = page / NAND_PAGES_PER_BLOCK, pi = page % NAND_PAGES_PER_BLOCK;
    if (blocks[b].programmed[pi]) die("page programmed twice without an erase", page);
    if ((int)pi <= blocks[b].last_programmed) die("pages programmed out of order", page);
    n_programs++;

    uint8_t *dst = block_data(b) + pi * PAGE_BYTES;
    uint32_t n = NAND_PAGE_SIZE;
    if (cut_now()) n = NAND_PAGE_SIZE / 2;          // torn: only part of the page made it
    for (uint32_t i = 0; i < n; i++) dst[i] &= data[i];
    blocks[b].programmed[pi] = 1;
    blocks[b].last_programmed = (int)pi;

    op_pending = true;
    busy_polls = power_off ? (1 << 30) : 2;
    op_result = NAND_OK;
    if ((int)page == fail_program_page) { op_result = NAND_FAIL; fail_program_page = -1; }
    return NAND_OK;
}

nand_status_t nand_erase_start(uint32_t block) {
    if (block >= NAND_BLOCK_COUNT) die("erase out of range", block);
    if (op_pending) die("erase while busy", block);
    if (power_off) { op_pending = true; busy_polls = 1 << 30; return NAND_OK; }
    n_erases++;
    op_pending = true;
    busy_polls = 3;
    op_result = NAND_OK;
    if ((int)block == fail_erase_block) { op_result = NAND_FAIL; fail_erase_block = -1; return NAND_OK; }

    if (cut_now()) {   // torn: half the pages erased
        uint8_t *d = block_data(block);
        memset(d, 0xFF, (NAND_PAGES_PER_BLOCK / 2) * PAGE_BYTES);
        busy_polls = 1 << 30;
        return NAND_OK;
    }
    free(blocks[block].data);
    blocks[block].data = NULL;
    blocks[block].last_programmed = -1;
    memset(blocks[block].programmed, 0, sizeof blocks[block].programmed);
    return NAND_OK;
}

nand_status_t nand_poll(void) {
    if (!op_pending) return NAND_OK;
    if (busy_polls-- > 0) return NAND_BUSY;
    op_pending = false;
    return op_result;
}
