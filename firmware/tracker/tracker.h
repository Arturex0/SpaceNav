#ifndef TRACKER_H
#define TRACKER_H

#include <stdbool.h>
#include "dl_msgs.h"

// The antenna tracker: configuration (kept in flash), the two axes in
// degrees, elevation homing, the TMC2209 drivers, and the device link
// messages (TRACKER_*). core0 only.

// Drives both EN pins high (drivers off). Call first thing in main(): the
// board has no pull-ups on EN, so until this runs the drivers are enabled.
void tracker_early_init(void);

void tracker_init(void);
void tracker_task(void);

// For the console.
void tracker_print_status(void);
void tracker_probe_and_print(void);
void tracker_pin_test(void);

#endif
