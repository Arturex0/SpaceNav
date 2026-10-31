#include "usb_command.h"
#include "radio_test.h"
#include "cdc_device.h"

// Handheld command set: "RADIO ..." only, for now.
void usb_command_handle_line(const char *line) {
    const char *rest;

    if ((rest = usb_command_match(line, "RADIO")) != NULL) {
        radio_test_command(rest);
        return;
    }

    cdc_printf("Unknown command: %s\n", line);
}
