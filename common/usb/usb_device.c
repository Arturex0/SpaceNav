#include "usb_device.h"
#include "cdc_device.h"
#include "usb_command.h"

#include "pico/multicore.h"
#include "pico/flash.h"
#include "tusb.h"

static void usb_core1_main(void) {
    // Lets core0 write the RP2040's own flash (config storage) with
    // flash_safe_execute(): core1 gets parked in RAM for the few tens of
    // ms that takes, instead of crashing while XIP is unavailable.
    flash_safe_execute_core_init();

    tud_init(0);

    while (true) {
        tud_task();
        cdc_io_task();
    }
}

void usb_device_start(void) {
    // Neither has any dependency on anything else at boot: cdc_io_init
    // and usb_command_init only set up static in-RAM queues, and
    // multicore_launch_core1 only needs the chip's own startup code
    // (which always runs before main()) to have completed. stdio is
    // deliberately not used anywhere - cdc_printf exists precisely to not
    // depend on it.
    cdc_io_init();
    usb_command_init();
    // 8 kB rather than the SDK's default 2 kB: core 1 also serves the USB
    // drive (MSC), whose callbacks read the flight log's flash.
    static uint32_t core1_stack[2048];
    multicore_launch_core1_with_stack(usb_core1_main, core1_stack, sizeof core1_stack);
}
