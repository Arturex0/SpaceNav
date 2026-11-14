#ifndef CRASH_REPORT_H
#define CRASH_REPORT_H

// Finding out why a board stopped, without needing USB (core 1 runs USB, so
// when core 1 dies the console goes with it).
//
// - A hard fault on either core records the faulting address and reboots.
// - Core 1 bumps crash_core1_beat every pass of its loop and records which
//   step it's in (crash_core1_stage) in code that might get stuck. Core 0
//   calls crash_report_watch() from its main loop: if core 1's loop hasn't
//   moved for 2 s, it records the step and reboots.
// Records go into watchdog scratch registers 0-3, which survive the reset;
// crash_report_print() shows them at the next boot and clears them.

#include <stdint.h>

extern volatile uint32_t crash_core1_beat;
extern volatile uint32_t crash_core1_stage;

// Stage codes (what core 1 was doing).
enum {
    CRASH_STAGE_LOOP      = 1,    // its main loop (tud_task, cdc)
    CRASH_STAGE_MSC_READ  = 10,   // USB drive: read callback entered
    CRASH_STAGE_MSC_LOCK  = 11,   //   waiting for the flash bus
    CRASH_STAGE_MSC_FLASH = 12,   //   reading the flash
    CRASH_STAGE_NAND_WAIT = 20,   // flash: waiting for the chip to finish an operation
    CRASH_STAGE_NAND_CMD  = 21,   //   page read command
    CRASH_STAGE_NAND_TRD  = 22,   //   waiting for the page to load
    CRASH_STAGE_NAND_DATA = 23,   //   data transfer (DMA)
};

void crash_report_watch(void);    // core 0, every main-loop pass
void crash_report_print(void);    // once at boot, after USB is up (keeps a copy)
void crash_report_show(void);     // the CRASH console command: the record again

#endif
