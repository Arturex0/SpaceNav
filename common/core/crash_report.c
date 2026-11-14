// See crash_report.h.

#include "crash_report.h"
#include "cdc_device.h"

#include "pico/stdlib.h"
#include "hardware/watchdog.h"
#include "hardware/structs/watchdog.h"
#include "hardware/structs/sio.h"

#define MAGIC_FAULT 0xC0DEFA17u
#define MAGIC_STALL 0xC0DE5741u
#define STALL_US    2000000u

volatile uint32_t crash_core1_beat = 0;
volatile uint32_t crash_core1_stage = 0;

static uint32_t last_beat = 0;
static uint64_t last_change_us = 0;
static bool armed = false;

void crash_report_watch(void) {
    uint64_t now = time_us_64();
    uint32_t beat = crash_core1_beat;
    if (!armed || beat != last_beat) {
        armed = true;
        last_beat = beat;
        last_change_us = now;
        return;
    }
    if (now - last_change_us > STALL_US) {
        watchdog_hw->scratch[0] = MAGIC_STALL;
        watchdog_hw->scratch[1] = crash_core1_stage;
        watchdog_hw->scratch[2] = beat;
        watchdog_hw->scratch[3] = (uint32_t)(now / 1000u);
        watchdog_reboot(0, 0, 10);
        while (true) tight_loop_contents();
    }
}

// Called from the fault handler with the stacked exception frame:
// r0 r1 r2 r3 r12 lr pc xpsr.
void __attribute__((used)) crash_report_hardfault(uint32_t *frame) {
    watchdog_hw->scratch[0] = MAGIC_FAULT;
    watchdog_hw->scratch[1] = frame[6];        // pc
    watchdog_hw->scratch[2] = frame[5];        // lr
    watchdog_hw->scratch[3] = sio_hw->cpuid;   // which core
    watchdog_reboot(0, 0, 10);
    while (true) {}
}

// Replaces the SDK's default (a breakpoint loop). Picks the stack the frame
// was pushed on and hands it to the C function.
void __attribute__((naked)) isr_hardfault(void) {
    __asm volatile(
        "movs r0, #4          \n"
        "mov  r1, lr          \n"
        "tst  r0, r1          \n"
        "beq  1f              \n"
        "mrs  r0, psp         \n"
        "b    2f              \n"
        "1: mrs r0, msp       \n"
        "2: ldr r2, =crash_report_hardfault \n"
        "bx   r2              \n");
}

static uint32_t saved[4];   // this boot's copy of the record

static void print_saved(bool always) {
    if (saved[0] == MAGIC_FAULT) {
        cdc_printf("LAST RESET: hard fault on core %lu at pc 0x%08lx (lr 0x%08lx)\n",
                   (unsigned long)saved[3], (unsigned long)saved[1], (unsigned long)saved[2]);
    } else if (saved[0] == MAGIC_STALL) {
        cdc_printf("LAST RESET: core 1 (USB) stopped for 2 s in stage %lu (loop count %lu, %lu ms after boot)\n",
                   (unsigned long)saved[1], (unsigned long)saved[2], (unsigned long)saved[3]);
    } else if (always) {
        cdc_printf("Last reset: normal (no crash recorded)\n");
    }
}

void crash_report_print(void) {
    for (int i = 0; i < 4; i++) saved[i] = watchdog_hw->scratch[i];
    watchdog_hw->scratch[0] = 0;
    print_saved(false);
}

void crash_report_show(void) { print_saved(true); }
