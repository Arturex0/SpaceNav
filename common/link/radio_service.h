#ifndef RADIO_SERVICE_H
#define RADIO_SERVICE_H

#include "radio.h"

// The radio half of the device link for ground devices (modem, handheld) -
// docs/protocols.md 2.6-2.7:
//  - forwards every received packet to the host as RX_FRAME
//  - TRANSMIT queue: send now, or in a vehicle's next talk window
//  - follows the vehicle's announced profile switches and scans for it
//    when it goes quiet (auto-follow, on by default)
//  - reports TX results and radio events, fills the status radio block
//
// core0 only. Call radio_service_init() after device_link_init() and
// radio_init().

void radio_service_init(void);

// Hand every packet from radio_receive() to this.
void radio_service_on_packet(const radio_packet_t *pkt);

// Call every main loop iteration, after radio_task().
void radio_service_task(void);

// How long after the end of the vehicle's frame a talk-window
// transmission starts. The vehicle needs a moment after transmitting
// before it's listening again; sending earlier than that is wasted.
void     radio_service_set_talk_guard_us(uint32_t us);
uint32_t radio_service_talk_guard_us(void);

void radio_service_print_status(void);

#endif
