#ifndef TELEMETRY_H
#define TELEMETRY_H

#include <stdint.h>
#include <stdbool.h>
#include "mode_manager.h"

// Flight computer downlink (docs/protocols.md 1.5-1.9, 1.12, 1.14):
// builds STATUS / FLIGHT / BEACON / SUMMARY / EVENT / ID / ACK frames and
// sends them on the schedule for the current flight state. Also owns the
// radio's rest mode per state (listening on the ground, receiver off in
// flight, sleeping between recovery beacons with an RX window after each),
// and the announced profile switches.
//
// core0 only. Call telemetry_init() after radio_init() and fc_config_init().

void telemetry_init(void);
void telemetry_task(void);

// Called by set_flight_mode() on every actual mode change.
void telemetry_on_mode_change(enum FlightMode from, enum FlightMode to);

// Discrete event (RL_EVENT_*): sent as 3 EVENT copies, logged to flash, and
// - for flight events - latched into the sticky bits of every later frame.
void telemetry_report_event(uint8_t event, int32_t value);

// From uplink.c: an encoded ACK payload to send ahead of anything else.
bool telemetry_queue_ack(const uint8_t *ack, uint8_t len);

// Send a STATUS / ID as soon as possible (REQUEST_STATUS / REQUEST_ID).
void telemetry_request(uint8_t msg_type);

// SET_RADIO: announce, switch, then revert unless an authenticated uplink
// arrives on the new settings within 10 s. False if a switch is already
// in progress.
bool telemetry_commanded_radio(uint8_t profile, int8_t tx_power_dbm);

// From uplink.c: signal of the last valid uplink frame addressed to us,
// and whether it passed authentication (confirms a commanded switch).
void telemetry_uplink_seen(int16_t rssi_dbm, int8_t snr_q4, bool authenticated);
void telemetry_note_uplink_crc_error(void);

// Runtime override of the recovery beacon period (SET_BEACON_INTERVAL).
void telemetry_set_beacon_interval(uint16_t seconds);

// Bench switch: when disabled nothing is transmitted at all.
void telemetry_set_enabled(bool enabled);
bool telemetry_is_enabled(void);

uint32_t telemetry_session_nonce(void);

void telemetry_print_status(void);

#endif
