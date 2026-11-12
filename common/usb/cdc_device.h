#ifndef CDC_DEVICE_H
#define CDC_DEVICE_H

#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

// The device exposes two CDC (serial) interfaces:
#define CDC_ITF_CONSOLE 0   // text console - cdc_printf + typed commands
#define CDC_ITF_LINK    1   // binary device link (device_link.c)

// Largest single message cdc_link_write() accepts - one COBS-encoded
// device link frame, delimiter included.
#define CDC_LINK_MAX_MESSAGE 520

// Must be called once on boot, before core1 (which runs cdc_io_task) starts.
void cdc_io_init(void);

// Formats a message like printf and queues it for transmission on the
// console. \n is converted to \r\n. Safe to call from either core;
// non-blocking - if the queue is full the message is dropped rather than
// stalling the caller.
void cdc_printf(const char *fmt, ...);

// Queues a raw block of bytes for the console, unmodified (no \n -> \r\n
// conversion). Intended for pass-through data such as raw NMEA sentences,
// where the original framing must be preserved.
// Safe to call from either core; non-blocking, truncates if longer than
// the internal message limit and drops if the queue is full.
void cdc_write_raw(const char *data, size_t len);

// Link interface, core0 side. cdc_link_write() queues one complete
// encoded message (false if the host isn't connected or the queue is
// full - nothing is queued then). cdc_link_read() returns whatever bytes
// have arrived, `cap` must be at least 64.
bool     cdc_link_write(const uint8_t *data, size_t len);
size_t   cdc_link_read(uint8_t *buf, size_t cap);
bool     cdc_link_connected(void);
uint32_t cdc_link_rx_dropped(void);

// Drains queued messages and writes them to the USB CDC endpoints.
// Must be called repeatedly from the same core that runs tud_task()
// (core1, in usb_device.c) - this function is the only thing allowed
// to touch tud_cdc_* directly.
void cdc_io_task(void);

#endif
