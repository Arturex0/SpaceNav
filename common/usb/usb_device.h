#ifndef USB_DEVICE_H
#define USB_DEVICE_H

// Starts the USB device stack on core1: sets up the cdc TX queue and the
// command queue, then launches core1 running tud_task() + cdc_io_task()
// forever. Call first thing in main(), before anything else prints.
//
// Ordering matters for correctness, not just speed: the board's POST
// produces plenty of cdc_printf output - the queue needs queue_init()
// before anything can be pushed into it, and core1 needs to already be
// draining it before that burst of boot diagnostics arrives, or most of
// it gets silently dropped by the queue's own overflow policy.
//
// Core1 is dedicated to USB from then on.
void usb_device_start(void);

#endif
