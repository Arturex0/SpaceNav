#ifndef RADIO_TEST_H
#define RADIO_TEST_H

// Bench/range-test harness for radio.c, driven by "RADIO ..." console
// commands. It doesn't drain the radio itself - each firmware's main loop
// pops packets with radio_receive() and hands every one to
// radio_test_on_packet() (alongside its real consumers), which prints it.
//
// Two boards make a complete link test: one runs "RADIO BEACON <ms>
// [bytes]" (protocol TEST frames), the other "RADIO MODE LISTEN" and
// reports each test frame's sequence number, RSSI/SNR/frequency error and
// the running loss.
//
// Everything except STATUS can be gated by the firmware (the flight
// computer only allows it in CONFIG_MODE / STANDBY_MODE, same as sensor
// resets), and a running beacon stops on its own the moment the gate
// closes.

#include <stdbool.h>
#include <stdint.h>
#include "radio.h"

// `allowed` is polled before every test command and on every tick while a
// beacon runs. NULL (the default) means always allowed.
void radio_test_set_gate(bool (*allowed)(void));

// Header fields for the TEST frames this device sends (default vehicle 1,
// downlink). The flight computer passes its own vehicle id.
void radio_test_set_identity(uint8_t vehicle_id, uint8_t dir);

// Handles everything after the "RADIO" keyword, e.g. "TX hello".
void radio_test_command(const char *args);

// Prints one received packet (unless "RADIO PRINT OFF").
void radio_test_on_packet(const radio_packet_t *pkt);

// Call every main loop iteration, after radio_task().
void radio_test_task(void);

#endif
