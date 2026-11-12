#include "modem_board.h"
#include "radio.h"
#include "radio_test.h"
#include "radio_frame.h"
#include "health.h"
#include "cdc_device.h"
#include "usb_command.h"
#include "usb_device.h"
#include "device_link.h"
#include "radio_service.h"
#include "version.h"

#include "pico/stdlib.h"

// Ground radio modem - a USB radio for the ground station / laptop.
// Software talks to it over the binary device link (CDC 1, radio_service.c:
// every received frame forwarded, transmit queue with talk windows,
// profile auto-follow). People can use the console (CDC 0): the same
// "RADIO ..." commands as the flight computer, and every packet printed.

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

    // Ground-side test frames go "up", from a vehicle id no real vehicle uses.
    radio_test_set_identity(0xFE, RADIO_FRAME_DIR_UP);

    const dl_device_info_t info = {
        .device_type  = DL_DEVICE_TYPE_MODEM,
        .fw_version   = SPACENAV_FW_VERSION,
        .capabilities = DL_CAPABILITY_RADIO,
    };
    device_link_init(&info);
    radio_service_init();

    cdc_printf("SpaceNav modem ready - RADIO STATUS for details\n");

    // Static: radio_packet_t is ~270 bytes.
    static radio_packet_t pkt;

    while (true) {
        radio_task();
        while (radio_receive(&pkt)) {
            radio_service_on_packet(&pkt);
            radio_test_on_packet(&pkt);
        }
        radio_service_task();
        radio_test_task();
        device_link_task();
        usb_command_task();
    }
}
