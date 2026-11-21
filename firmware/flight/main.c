#include "pico/stdlib.h"
#include <stdio.h>
#include "pico/sync.h"
#include "pico/multicore.h"
#include "flash_driver.h"
#include "radio.h"
#include "mode_manager.h"
#include "gnss.h"
#include "main.h"
#include "camera.h"
#include "cdc_device.h"
#include "usb_command.h"
#include "usb_device.h"
#include "spacenav_board.h"
#include "radio_test.h"
#include "radio_frame.h"
#include "device_link.h"
#include "fc_config.h"
#include "telemetry.h"
#include "uplink.h"
#include "version.h"
#include "imu.h"
#include "battery.h"
#include "baro.h"
#include "pad_reference.h"
#include "led.h"
#include "crc32.h"
#include "crash_report.h"
#include "log.h"
#include "health.h"
#include "status_indicator.h"
#include "bsp/board.h"
#include "tusb.h"
#include "buzzer.h"
#include "buzzer_chimes.h"
#include "armed_alert.h"
// #include "notes.h"
#include "hardware/pwm.h"
#include "hardware/clocks.h"
#include <stdarg.h>
#include <string.h>


// Handle mode switching
// Init everything


void core1_task(){

    // GNSS INIT

    setup_gnss();

    while(true){
        gnss_task();
    }

}


// Restarting (REBOOT over USB, or the radio REBOOT command) only in STANDBY:
// never armed, in flight or in recovery.
static bool fc_reboot_allowed(void) {
    return get_flight_mode() == STANDBY_MODE;
}

// The log's last page and metadata to flash, the radio quiet, then restart.
static void fc_before_reboot(void) {
    radio_shutdown();
    log_flush();
}

// Radio bench-test commands are only safe on the ground, never armed or
// in flight - same gate as sensor resets.
static bool radio_test_allowed(void) {
    enum FlightMode mode = get_flight_mode();
    return mode == CONFIG_MODE || mode == STANDBY_MODE;
}

// Everything radio, once per main loop iteration: the link layer, every
// received packet to the uplink handler (and the console printer), the
// downlink schedule, and the device link on the second USB port.
static void radio_service(void) {
    static radio_packet_t pkt;   // static: ~270 bytes

    radio_task();
    while (radio_receive(&pkt)) {
        uplink_on_packet(&pkt);
        radio_test_on_packet(&pkt);
    }
    telemetry_task();
    uplink_task();
    radio_test_task();
    device_link_task();
}


int main() {

    // Camera control pin low (camera off) before anything else - the
    // board init below only runs ~2 s after power-up.
    camera_init();

    // First, before anything prints - starting USB enumeration this early
    // costs nothing and means the device is ready to produce visible
    // output as soon as physically possible (see usb_device.h for why the
    // ordering also matters for correctness).
    usb_device_start();

    // Wait for 2 seconds
    sleep_ms(2000);


    // // remove at some point 
    // while (!tud_cdc_connected()) {
    //     sleep_ms(10);
    // }

    crash_report_print();   // why the last reset happened, if it was a crash
    init();

    // if(gpio_get(SPACENAV_BUTTON_PIN) == 0 || tud_mounted()){
    //     set_flight_mode(CONFIG_MODE);
    // }else{
    //     set_flight_mode(STANDBY_MODE);
    // }

    

    // if(get_flight_mode() == CONFIG_MODE){
    //     cdc_printf("Entered config mode\n");
    // }else{
    //     cdc_printf("Entered standby mode\n");
    // }

    // while(1){
    //     sleep_ms(1000);
    // }


    // check if button is pressed or usb was moubnted.

    // Wait for the terminal to be ready. init() already finished - and
    // played all of its own chimes to completion - before returning, so
    // there's nothing left to tick here.
    sleep_ms(2000);

    // TODO: detect pc conection and enter MSC mode



    // uint8_t buffer1[2112];

    // int result = flash_read(0, 0, buffer1, 2112);
    // if (result != 0) {
    //     cdc_printf("Error reading flash: %d\n", result);
    // } else {
    //     cdc_printf("Flash Data (first 2112 bytes):\n");
    //     print_hex_data(buffer1, 2112);
    // }


 


    // log_init();
    // log_start_new_session();

    // log_append((const uint8_t *)"Hello, World!\n", 14);
    // log_append((const uint8_t *)"Logging data to NAND flash.\n", 28);
    // log_append((const uint8_t *)"This is a test of the logging system.\n", 37);

    // log_flush();


    // multicore_launch_core1(core1_task);


    

    if(gpio_get(SPACENAV_BUTTON_PIN) == 0){
        set_flight_mode(CONFIG_MODE);
        cdc_printf("Entered config mode\n");

        // lfs_ls("/");
        // file_read();
        // file_read_buff();
        // flash_read_first_20_pages();
        // // flash_write_page(0);
        // file_append(1024);
        // lfs_ls("/");
        // flash_read_first_20_pages();
        // // flash_write_page(2);
        // // flash_read_first_20_pages();
        // // flash_write_page(3);
        // // flash_read_first_20_pages();
        // file_append(1024);
        // lfs_ls("/");
        // flash_read_first_20_pages();
        // file_append(1024);
        // lfs_ls("/");
        // flash_read_first_20_pages();


        // uint8_t buffer1[2112];

        // for (int page = 0; page < 128; page++) {

        //     int result = flash_read(page, 0, buffer1, 2112);
        //     if (result != 0) {
        //         cdc_printf("Error reading flash page %d: %d\n", page, result);
        //         continue;
        //     }

        //     cdc_printf("Flash page %d \n", page);
        //     print_hex_data(buffer1, 2112);
        // }

        // CONFIG_MODE needs its own running loop - without this, nothing
        // ever calls gnss_task() again after init()'s POST window closes,
        // so the ring buffer the UART ISR keeps filling never gets
        // drained and debug features like GNSS forwarding never fire.
        while(1){
            gnss_task();
            baro_task();
            pad_reference_task();
            battery_task();
            log_task();
            crash_report_watch();
            radio_service();
            status_indicator_tick();
            buzzer_chime_tick();
            usb_command_task();
        }



    }else{
        set_flight_mode(STANDBY_MODE);
        cdc_printf("Entered standby mode\n");

        // Starts writing the flight log. If the log can't be used (not
        // formatted, no space, flash missing) FAULT_LOG_NOT_RECORDING
        // comes up within a second and arming is refused; the identity is
        // kept so a session starts by itself after LOG FORMAT.
        const fc_config_t *cfg = fc_config_active();
        log_identity_t ident = {
            .fw_version  = SPACENAV_FW_VERSION,
            .boot_count  = cfg->boot_count,
            .vehicle_id  = cfg->vehicle_id,
            .device_type = 1,
        };
        memcpy(ident.callsign, cfg->callsign, sizeof ident.callsign);
        log_start_new_session(&ident);
    }


    while(true){
        //  1. Read sensors - each sensor tags and logs its own reading at
        //     its own read point (gnss_task on its own async cadence,
        //     imu_sample and baro_task on this loop's cadence), instead of one combined
        //     row assembled here.
        gnss_task();

        // run imu sample at 490Hz
        static uint64_t last_imu_sample = 0;
        if (time_us_64() - last_imu_sample >= 2040) { // ~490Hz
            last_imu_sample = time_us_64();
            imu_sample();
        }

        // Pressure at up to ~95 Hz (main-loop limited, ~50 today) - its own schedule, never blocks (baro.h).
        baro_task();
        pad_reference_task();

        battery_task();

        // Buffered log records to the flash (never waits on the chip for long).
        log_task();
        crash_report_watch();

        status_indicator_tick();
        buzzer_chime_tick();
        armed_alert_tick();
        usb_command_task();
        //  2. Navigate - calculates rocket position
        //  3. transmit - telemetry downlink, uplink commands, radio upkeep.
        radio_service();
        //  4. updates flght mode
        // update_flight_mode();
        //  6. possible time frame constraints

        // sleep_ms(1);



        if(gpio_get(SPACENAV_BUTTON_PIN) == 0){

            // Nothing calls radio_task() once the halt loop below starts,
            // so leave the radio asleep rather than mid-TX or listening.
            radio_shutdown();

            log_flush();

            // Blocks until finished - nothing will ever call
            // buzzer_chime_tick() again once the halt loop below starts.
            buzzer_chime_play_power_down();

            while (true)
            {
                sleep_ms(1000);
            }


        }

    }

    return 0;

}



void init (){

    // Health, button, LED, buzzer, status indicator, flash, battery,
    // barometer, IMU, GNSS and the flight log - shared with the handheld (boards/spacenav).
    spacenav_board_init();

    // RADIO INIT - reset, probe, full configure with register readback,
    // and a 2dBm self-test transmission. Reports/clears FAULT_RADIO_0
    // itself. Doesn't halt boot on failure: radio_task() keeps retrying
    // in the background, so a radio that comes good later recovers on
    // its own.
    radio_init(&SPACENAV_RADIO_PINS);
    radio_test_set_gate(radio_test_allowed);

    // Persistent settings (vehicle id, callsign, key, boot counter), then
    // the downlink and uplink built on them.
    fc_config_init();
    radio_test_set_identity(fc_config_active()->vehicle_id, RADIO_FRAME_DIR_DOWN);
    telemetry_init();
    uplink_init();

    // The binary link on USB CDC 1: identifies the board to the ground
    // software (no radio service on the flight computer).
    const dl_device_info_t info = {
        .device_type  = DL_DEVICE_TYPE_FLIGHT,
        .fw_version   = SPACENAV_FW_VERSION,
        .capabilities = DL_CAPABILITY_MSC | DL_CAPABILITY_GNSS | DL_CAPABILITY_BARO,
    };
    device_link_init(&info);
    device_link_set_reboot_hooks(fc_reboot_allowed, fc_before_reboot);

    // Health summary + boot-ready chime (if nothing critical).
    spacenav_board_post_report();

}



