#include "tracker.h"
#include "health.h"
#include "cdc_device.h"
#include "usb_command.h"
#include "usb_device.h"
#include "device_link.h"
#include "version.h"

#include "pico/stdlib.h"

// Antenna tracker motion controller: two TMC2209 stepper drivers (azimuth,
// elevation) driven from a Pico, commanded by the ground station over the
// binary device link (CDC 1). Console (CDC 0): STATUS, PROBE, HELP.
// Design and wiring: docs/tracker.md.

int main(void) {
    // Before anything else: the EN lines have no pull-ups, so the drivers
    // are on until these pins are driven high.
    tracker_early_init();

    usb_device_start();
    health_init();

    const dl_device_info_t info = {
        .device_type  = DL_DEVICE_TYPE_TRACKER,
        .fw_version   = SPACENAV_FW_VERSION,
        .capabilities = DL_CAPABILITY_TRACKER,
    };
    device_link_init(&info);
    tracker_init();

    cdc_printf("SpaceNav tracker ready - STATUS for details\n");

    while (true) {
        device_link_task();
        usb_command_task();
        tracker_task();
    }
}
