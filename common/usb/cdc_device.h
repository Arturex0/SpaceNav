#ifndef CDC_DEVICE_H
#define CDC_DEVICE_H

#include <stddef.h>

// Must be called once on boot, before core1 (which runs cdc_io_task) starts.
void cdc_io_init(void);

// Formats a message like printf and queues it for transmission.
// \n is converted to \r\n. Safe to call from either core; non-blocking -
// if the queue is full the message is dropped rather than stalling the caller.
void cdc_printf(const char *fmt, ...);

// Queues a raw block of bytes for transmission, unmodified (no \n -> \r\n
// conversion). Intended for pass-through data such as raw NMEA sentences,
// where the original framing must be preserved.
// Safe to call from either core; non-blocking, truncates if longer than
// the internal message limit and drops if the queue is full.
void cdc_write_raw(const char *data, size_t len);

// Drains queued messages and writes them to the USB CDC endpoint.
// Must be called repeatedly from the same core that runs tud_task()
// (core1, in tud_task_core1) - this function is the only thing allowed
// to touch tud_cdc_* directly.
void cdc_io_task(void);

#endif
