#ifndef SPACENAV_BOARD_H
#define SPACENAV_BOARD_H

#include "sx127x.h"

// SpaceNav PCB - shared by the flight and handheld firmware. Wiring that
// other modules on this board need to agree on lives here; module-private
// pins (flash, GNSS UART, LEDs, ...) are still in their own drivers.

#define SPACENAV_BUTTON_PIN      3

#define SPACENAV_RADIO_SPI       spi0
#define SPACENAV_RADIO_SPI_BAUD  (8 * 1000 * 1000)
#define SPACENAV_RADIO_PIN_MISO  16
#define SPACENAV_RADIO_PIN_CS    17
#define SPACENAV_RADIO_PIN_SCK   18
#define SPACENAV_RADIO_PIN_MOSI  19
#define SPACENAV_RADIO_PIN_RST   20
#define SPACENAV_RADIO_PIN_DIO0  6
#define SPACENAV_RADIO_PIN_DIO1  7

// MS5611 barometer: on the radio's SPI0 bus (same MISO/MOSI/SCK, same
// 8 MHz mode 0), with its own chip select. baro.c drives both CS lines.
#define SPACENAV_BARO_PIN_CS     21

// For radio_init().
extern const sx127x_pins_t SPACENAV_RADIO_PINS;

// Power-on self test for everything on the board except the radio:
// health, button, LED, buzzer (+ boot chime), status indicator, flash,
// battery, barometer, IMU, GNSS and the flight log. Every check reports into health.c and
// none of them halts boot. Needs usb_device_start() to have run first so
// the POST output isn't lost.
void spacenav_board_init(void);

// Prints the health summary and plays the boot-ready chime if no critical
// fault is set. Call once all bring-up (board + radio) is done.
void spacenav_board_post_report(void);

#endif
