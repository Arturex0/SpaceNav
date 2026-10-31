#include "usb_device.h"
#include "cdc_device.h"
#include "usb_command.h"

#include "pico/multicore.h"
#include "tusb.h"

static void usb_core1_main(void) {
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
    multicore_launch_core1(usb_core1_main);
}
