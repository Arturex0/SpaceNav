#ifndef UPLINK_H
#define UPLINK_H

#include "radio.h"

// Flight computer uplink (docs/protocols.md 1.10-1.13): validates COMMAND
// frames addressed to this vehicle, authenticates them (command_auth.c),
// enforces which commands each flight state allows, executes them and
// queues the ACK with telemetry.c.
//
// core0 only. Call uplink_init() after fc_config_init() and telemetry_init().

void uplink_init(void);

// Hand every packet from radio_receive() to this.
void uplink_on_packet(const radio_packet_t *pkt);

// Drives the locate buzzer. Call every main loop iteration.
void uplink_task(void);

#endif
