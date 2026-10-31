#include "usb_command.h"
#include "sensor_reset.h"
#include "radio_test.h"
#include "cdc_device.h"

#include <stdio.h>
#include <string.h>

#define CMD_TOKEN_MAX 16

// Flight computer command set: "RESET <SENSOR>" (e.g. "RESET GNSS") and
// "RADIO ..." (handed whole to radio_test.c). More commands add another
// branch here, not a new parser.
void usb_command_handle_line(const char *line) {
    const char *rest;

    if ((rest = usb_command_match(line, "RADIO")) != NULL) {
        radio_test_command(rest);
        return;
    }

    char cmd[CMD_TOKEN_MAX] = {0};
    char arg[CMD_TOKEN_MAX] = {0};
    int matched = sscanf(line, "%15s %15s", cmd, arg);

    if (matched == 2 && strcmp(cmd, "RESET") == 0) {
        reset_sensor_t sensor;
        if (sensor_reset_from_name(arg, &sensor)) {
            sensor_reset_trigger(sensor);
        } else {
            cdc_printf("Unknown sensor: %s\n", arg);
        }
        return;
    }

    cdc_printf("Unknown command: %s\n", line);
}
