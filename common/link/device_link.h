#ifndef DEVICE_LINK_H
#define DEVICE_LINK_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "dl_msgs.h"
#include "dl_framing.h"

// Device link protocol, device side (docs/protocols.md section 2), over
// the CDC_ITF_LINK serial interface. Handles framing, request dispatch,
// the common messages (GET_INFO, GET_STATUS, PING, RESET_STATS,
// ENTER_BOOTLOADER) and the 1 Hz HEARTBEAT. Services such as
// radio_service.c register handlers for their own message types.
//
// core0 only. Non-blocking.

typedef struct {
    uint8_t  device_type;   // DL_DEVICE_TYPE_*
    uint16_t fw_version;    // major << 8 | minor
    uint32_t capabilities;  // DL_CAPABILITY_*
} dl_device_info_t;

// A handler must answer every request exactly once, with
// device_link_respond() or device_link_respond_error().
typedef void (*dl_request_handler_t)(const dl_message_t *req);

// Fills the service-owned parts of a status block (GET_STATUS and
// HEARTBEAT) - the radio fields, on devices with a radio.
typedef void (*dl_status_filler_t)(dl_device_status_t *status);

void device_link_init(const dl_device_info_t *info);

// False if `type` is already taken or the table is full.
bool device_link_register(uint8_t type, dl_request_handler_t handler);

void device_link_set_status_filler(dl_status_filler_t filler);
void device_link_set_reset_stats_hook(void (*hook)(void));

void device_link_task(void);

// REBOOT (and the flight computer's radio REBOOT command): `allowed` may
// refuse it (NULL = always allowed; checked again just before restarting),
// `before` runs right before the restart (e.g. flush the flight log).
void device_link_set_reboot_hooks(bool (*allowed)(void), void (*before)(void));

// Runs the `before` hook, then restarts the chip. Never returns.
void device_link_reboot_now(void);

bool device_link_respond(const dl_message_t *req, const uint8_t *payload, size_t len);
bool device_link_respond_error(const dl_message_t *req, uint8_t code);

// Unsolicited event. False (and counted as dropped) if it couldn't be
// queued; false without counting if no host is connected.
bool device_link_send_event(uint8_t type, const uint8_t *payload, size_t len);

// Whether a host has the link port open - lets services skip building
// events nobody will read.
bool device_link_host_connected(void);

#endif
