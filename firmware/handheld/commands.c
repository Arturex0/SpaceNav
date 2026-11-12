#include "usb_command.h"
#include "radio_test.h"
#include "cdc_device.h"
#include "radio_service.h"

#include <stdlib.h>
#include <string.h>

// Handheld command set: "RADIO ..." only, for now.
void usb_command_handle_line(const char *line) {
    const char *rest;

    if ((rest = usb_command_match(line, "RADIO")) != NULL) {
        radio_test_command(rest);
        return;
    }

    // LINK STATUS | LINK GUARD <ms>: the device link's radio service.
    if ((rest = usb_command_match(line, "LINK")) != NULL) {
        while (*rest == ' ') rest++;
        if (strncmp(rest, "GUARD", 5) == 0 && (rest[5] == ' ' || rest[5] == '\0')) {
            char *end;
            long ms = strtol(rest + 5, &end, 10);
            if (end == rest + 5 || *end != '\0' || ms < 0 || ms > 500) {
                cdc_printf("Usage: LINK GUARD <0-500 ms>\n");
                return;
            }
            radio_service_set_talk_guard_us((uint32_t)ms * 1000);
        } else if (strcmp(rest, "STATUS") != 0 && rest[0] != '\0') {
            cdc_printf("LINK STATUS | LINK GUARD <0-500 ms>\n");
            return;
        }
        radio_service_print_status();
        return;
    }

    cdc_printf("Unknown command: %s\n", line);
}
