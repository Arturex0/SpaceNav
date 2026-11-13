#include "spacenav_board.h"
#include "radio.h"
#include "radio_test.h"
#include "gnss.h"
#include "baro.h"
#include "status_indicator.h"
#include "buzzer_chimes.h"
#include "msc_device.h"
#include "log.h"
#include "usb_command.h"
#include "usb_device.h"
#include "device_link.h"
#include "radio_service.h"
#include "radio_frame.h"
#include "version.h"

#include "pico/stdlib.h"

// Handheld recovery receiver - a SpaceNav board running as a ground unit.
// For now: full board POST, radio listening, and the same device link as
// the modem (CDC 1) so a laptop can use it as a receiver; received packets
// are also printed on the console. Display, distance/bearing to the rocket
// (own GNSS + BNO055 heading) and packet logging come later.

int main(void) {
    usb_device_start();

    // Same reason as the flight computer: give the host time to open the
    // port before the POST output starts.
    sleep_ms(2000);

    // Identical POST to the flight computer (boards/spacenav).
    spacenav_board_init();
    radio_init(&SPACENAV_RADIO_PINS);
    spacenav_board_post_report();

    // Nothing writes to the flight log on the handheld yet, so the drive
    // can be exposed for offload at any time. Once received packets are
    // logged here this needs the same "only while not logging" rule the
    // flight computer applies.
    msc_device_set_enabled(true);

    radio_set_rest_mode(RADIO_REST_LISTEN);
    radio_test_set_identity(0xFE, RADIO_FRAME_DIR_UP);

    const dl_device_info_t info = {
        .device_type  = DL_DEVICE_TYPE_HANDHELD,
        .fw_version   = SPACENAV_FW_VERSION,
        .capabilities = DL_CAPABILITY_RADIO | DL_CAPABILITY_MSC | DL_CAPABILITY_GNSS | DL_CAPABILITY_BARO,
    };
    device_link_init(&info);
    radio_service_init();

    // Static: radio_packet_t is ~270 bytes.
    static radio_packet_t pkt;

    while (true) {
        gnss_task();
        baro_task();
        log_task();   // no sessions on the handheld; finishes any metadata repair after boot
        radio_task();
        while (radio_receive(&pkt)) {
            radio_service_on_packet(&pkt);
            radio_test_on_packet(&pkt);
        }
        radio_service_task();
        radio_test_task();
        device_link_task();
        status_indicator_tick();
        buzzer_chime_tick();
        usb_command_task();
    }
}
