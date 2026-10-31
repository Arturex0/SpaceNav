#ifndef RADIO_TEST_H
#define RADIO_TEST_H

// Bench/range-test harness for radio.c, driven by "RADIO ..." USB commands.
// Stands in for the real telemetry layer until packet design exists: it's
// currently the only consumer of radio_receive(), printing everything that
// arrives over cdc.
//
// Two boards running this firmware make a complete link test: one runs
// "RADIO BEACON <ms>", the other "RADIO MODE LISTEN" and reports each test
// packet's sequence number, RSSI/SNR/frequency error and the running loss.
//
// Everything except STATUS can be gated by the firmware (the flight
// computer only allows it in CONFIG_MODE / STANDBY_MODE, same as sensor
// resets), and a running beacon stops on its own the moment the gate
// closes.

#include <stdbool.h>

// `allowed` is polled before every test command and on every tick while a
// beacon runs. NULL (the default) means always allowed.
void radio_test_set_gate(bool (*allowed)(void));

// Handles everything after the "RADIO" keyword, e.g. "TX hello".
void radio_test_command(const char *args);

// Call every main loop iteration, after radio_task().
void radio_test_task(void);

#endif
