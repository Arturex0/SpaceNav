#include "modem_board.h"
#include "radio.h"
#include "radio_test.h"
#include "health.h"
#include "cdc_device.h"
#include "usb_command.h"
#include "usb_device.h"

#include "pico/stdlib.h"

// Ground radio modem - a USB radio for the ground station / laptop. For
// now it's driven by the same text "RADIO ..." commands as the flight
// computer (radio_test.c prints every packet it hears); the framed binary
// host protocol replaces that later.

static const sx127x_pins_t MODEM_RADIO_PINS = {
    .spi       = MODEM_RADIO_SPI,
    .spi_baud  = MODEM_RADIO_SPI_BAUD,
    .pin_miso  = MODEM_RADIO_PIN_MISO,
    .pin_mosi  = MODEM_RADIO_PIN_MOSI,
    .pin_sck   = MODEM_RADIO_PIN_SCK,
    .pin_cs    = MODEM_RADIO_PIN_CS,
    .pin_reset = MODEM_RADIO_PIN_RST,
    .pin_dio0  = MODEM_RADIO_PIN_DIO0,
    .pin_dio1  = MODEM_RADIO_PIN_DIO1,
};

int main(void) {
    usb_device_start();

    // Gives the host time to enumerate and open the port, so the radio
    // bring-up report below isn't dropped before anyone is listening.
    sleep_ms(2000);

    health_init();

    // Same bring-up as the flight computer: reset, probe, configure with
    // readback, 2dBm self-test. Retries in the background on failure.
    radio_init(&MODEM_RADIO_PINS);

    // A receiver's natural state: listening whenever it isn't transmitting.
    radio_set_rest_mode(RADIO_REST_LISTEN);

    cdc_printf("SpaceNav modem ready - RADIO STATUS for details\n");

    while (true) {
        radio_task();
        radio_test_task();
        usb_command_task();
    }
}
