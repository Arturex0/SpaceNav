#include "spacenav_board.h"
#include "radio.h"
#include "radio_test.h"
#include "gnss.h"
#include "status_indicator.h"
#include "buzzer_chimes.h"
#include "msc_device.h"
#include "usb_command.h"
#include "usb_device.h"

#include "pico/stdlib.h"

// Handheld recovery receiver - a SpaceNav board running as a ground unit.
// Skeleton for now: full board POST, radio listening, received packets
// printed over USB by radio_test.c. Display, distance/bearing to the
// rocket (own GNSS + BNO055 heading) and packet logging come later.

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

    while (true) {
        gnss_task();
        radio_task();
        radio_test_task();
        status_indicator_tick();
        buzzer_chime_tick();
        usb_command_task();
    }
}
