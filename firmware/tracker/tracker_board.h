#ifndef TRACKER_BOARD_H
#define TRACKER_BOARD_H

// Antenna tracker motion controller: a Raspberry Pi Pico driving two
// TMC2209 stepper drivers. Wiring: docs/tracker.md.
//
// These are the defaults; every pin is part of the saved configuration
// (TRACKER_SET_CONFIG, then save and restart), so a different wiring needs
// no new firmware. On the bench tracker the horizontal (azimuth) motor's
// driver is on GP6/7/8 and the vertical (elevation) one on GP2/3/4.

#define TRK_DEFAULT_AZ_STEP_PIN   6
#define TRK_DEFAULT_AZ_DIR_PIN    7
#define TRK_DEFAULT_AZ_EN_PIN     8      // active low
#define TRK_DEFAULT_EL_STEP_PIN   2
#define TRK_DEFAULT_EL_DIR_PIN    3
#define TRK_DEFAULT_EL_EN_PIN     4      // active low
#define TRK_DEFAULT_EL_SWITCH_PIN 5      // elevation home switch, to GND

#define TRK_DEFAULT_AZ_UART_ADDR  2      // its MS2 pin high
#define TRK_DEFAULT_EL_UART_ADDR  0

// Driver UART (one bus, both drivers, addresses from their MS1/MS2 pins).
// The firmware can use either pin for either direction: TRACKER_PROBE_UART
// finds out how it's actually wired.
#define TRK_UART_PIN_A    0
#define TRK_UART_PIN_B    1
#define TRK_UART_BAUD     115200

#endif
