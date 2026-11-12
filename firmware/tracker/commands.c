#include "usb_command.h"
#include "cdc_device.h"
#include "tracker.h"
#include "tmc2209.h"

#include <stdio.h>
#include <stdlib.h>

// Console commands for people (software uses the device link).
void usb_command_handle_line(const char *line) {
    const char *rest;
    if (usb_command_match(line, "STATUS")) {
        tracker_print_status();
    } else if (usb_command_match(line, "PROBE")) {
        tracker_probe_and_print();
    } else if ((rest = usb_command_match(line, "REG")) != NULL) {
        // REG <address 0-3> <register, hex>: one raw TMC2209 register.
        char *end;
        long addr = strtol(rest, &end, 10);
        long reg = strtol(end, &end, 16);
        uint32_t v;
        if (addr < 0 || addr > 3 || reg < 0 || reg > 0x7F) {
            cdc_printf("REG <address 0-3> <register hex>\n");
        } else if (tmc_read((uint8_t)addr, (uint8_t)reg, &v)) {
            cdc_printf("REG %ld 0x%02lx = 0x%08lx\n", addr, reg, (unsigned long)v);
        } else {
            cdc_printf("REG %ld 0x%02lx: no answer\n", addr, reg);
        }
    } else if (usb_command_match(line, "PINTEST")) {
        tracker_pin_test();
    } else if (usb_command_match(line, "HELP")) {
        cdc_printf("STATUS - axes, drivers, switch | PROBE - find the driver UART wiring and addresses\n");
        cdc_printf("REG <addr> <reg hex> - read a raw TMC2209 register (e.g. REG 0 6A = microstep counter)\n");
        cdc_printf("PINTEST - which control pin reaches which driver (wiring check; motors may twitch)\n");
    } else {
        cdc_printf("Unknown command: %s (HELP lists them)\n", line);
    }
}
