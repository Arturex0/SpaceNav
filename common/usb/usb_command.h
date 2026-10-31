#ifndef USB_COMMAND_H
#define USB_COMMAND_H

#include <stdint.h>

// Longest accepted command line, including its NUL terminator - shared by
// the line assembler in cdc_device.c and the queue here so the two can't
// disagree. Sized for "RADIO TX <text>" with room for a useful payload.
#define USB_CMD_MAX_LEN 64

// Must be called once on boot, before core1 (which runs tud_task() and
// can start receiving bytes immediately) starts - same ordering
// requirement as cdc_io_init().
void usb_command_init(void);

// Queues one received line (no terminator included) for usb_command_task()
// to actually execute. Called by cdc_device.c's tud_cdc_rx_cb - must stay
// non-blocking and cheap, since that callback runs inside tud_task() on
// core1, which can't afford to stall.
void usb_command_submit(const char *line, uint16_t len);

// Drains queued commands and executes them (e.g. a sensor reset). Call
// from core0's main loop, never from core1/tud_task - command handling
// can legitimately block for tens of milliseconds to seconds (resetting
// a sensor re-runs its full init sequence), which core1 can't absorb
// without stalling the entire USB stack.
void usb_command_task(void);

// Executes one command line (NUL-terminated, no line ending). Not
// implemented here - every firmware provides its own (its commands.c),
// since each one has a different command set. Called from
// usb_command_task() on core0.
void usb_command_handle_line(const char *line);

// If the first word of `line` is exactly `keyword`, returns a pointer to
// the rest of the line (just past the keyword, leading spaces not yet
// skipped); otherwise NULL. Shared helper for the per-firmware parsers.
const char *usb_command_match(const char *line, const char *keyword);

#endif
