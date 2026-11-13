#ifndef NAND_SIM_H
#define NAND_SIM_H

// A simulated SPI NAND chip implementing log_nand.h for the host tests.
// It enforces the rules a real chip has (a page is programmed once between
// erases, pages of a block in increasing order, no reads while busy) and
// can inject factory bad blocks, program / erase failures and power cuts.

#include <stdbool.h>
#include <stdint.h>
#include "log_nand.h"

#define SIM_SPARE 128u

void     sim_reset(void);                         // erased chip, no faults, clock at 0
uint64_t sim_now_us(void);
void     sim_advance_us(uint64_t us);

void sim_set_spare(uint32_t block, uint8_t b0, uint8_t b1);   // page 0 spare bytes (bad-block mark)
void sim_write_raw(uint32_t page, const void *data, uint32_t len);   // seed contents (old formats)
void sim_fail_program(uint32_t page);             // the next program of this page fails (P-FAIL)
void sim_fail_erase(uint32_t block);              // the next erase of this block fails (E-FAIL)
void sim_cut_after(int ops);                      // the ops-th program/erase from now is torn, then power is off
bool sim_power_cut(void);
void sim_power_on(void);

const uint8_t *sim_page(uint32_t page);           // main area; NULL if the block is erased
uint32_t sim_programs(void);
uint32_t sim_erases(void);

#endif
