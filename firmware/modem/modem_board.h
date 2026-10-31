#ifndef MODEM_BOARD_H
#define MODEM_BOARD_H

// Ground radio modem: a Raspberry Pi Pico + RFM96W (433MHz) breakout.
// Wired to the same GPIOs the SpaceNav PCB uses, so the two boards stay
// interchangeable and the pinout only has to be learned once:
//
//   RFM96W   Pico GPIO
//   MISO     16  (SPI0 RX)
//   NSS      17  (SPI0 CSn, driven as plain GPIO)
//   SCK      18  (SPI0 SCK)
//   MOSI     19  (SPI0 TX)
//   RESET    20
//   DIO0      6
//   DIO1      7
//   VIN/GND  3V3(OUT) / GND

#define MODEM_RADIO_SPI       spi0
#define MODEM_RADIO_SPI_BAUD  (8 * 1000 * 1000)
#define MODEM_RADIO_PIN_MISO  16
#define MODEM_RADIO_PIN_CS    17
#define MODEM_RADIO_PIN_SCK   18
#define MODEM_RADIO_PIN_MOSI  19
#define MODEM_RADIO_PIN_RST   20
#define MODEM_RADIO_PIN_DIO0  6
#define MODEM_RADIO_PIN_DIO1  7

#endif
