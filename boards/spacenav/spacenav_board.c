#include "spacenav_board.h"
#include "health.h"
#include "cdc_device.h"
#include "led.h"
#include "buzzer.h"
#include "buzzer_chimes.h"
#include "status_indicator.h"
#include "flash_driver.h"
#include "imu.h"
#include "battery.h"
#include "baro.h"
#include "gnss.h"
#include "log.h"

#include "pico/stdlib.h"

const sx127x_pins_t SPACENAV_RADIO_PINS = {
    .spi       = SPACENAV_RADIO_SPI,
    .spi_baud  = SPACENAV_RADIO_SPI_BAUD,
    .pin_miso  = SPACENAV_RADIO_PIN_MISO,
    .pin_mosi  = SPACENAV_RADIO_PIN_MOSI,
    .pin_sck   = SPACENAV_RADIO_PIN_SCK,
    .pin_cs    = SPACENAV_RADIO_PIN_CS,
    .pin_reset = SPACENAV_RADIO_PIN_RST,
    .pin_dio0  = SPACENAV_RADIO_PIN_DIO0,
    .pin_dio1  = SPACENAV_RADIO_PIN_DIO1,
};

void spacenav_board_init(void) {

    // Must be first - every POST check below reports into this.
    health_init();

    // Initialize the button
    gpio_init(SPACENAV_BUTTON_PIN);
    gpio_set_dir(SPACENAV_BUTTON_PIN, GPIO_IN);
    gpio_pull_up(SPACENAV_BUTTON_PIN);

    // Initialize the LED
    led_init();
    led_off();

    buzzer_init();

    // Signals power as early as physically possible - before any POST
    // check below has even started, let alone reported anything.
    // Blocks until finished, so init stays self-contained and doesn't
    // depend on the main loop to ever tick it to completion.
    buzzer_chime_play_boot();

    // Needs led_init() and buzzer_init() to have already run - it drives
    // both. Everything it displays comes from health.c, so it's fine for
    // it to start before any POST checks below have reported anything -
    // it'll just show the nominal heartbeat until a fault actually gets
    // reported.
    status_indicator_init();

    // Initialize all sensors and perform POST health checks

    // FLASH INIT

    flash_init();
    cdc_printf("Flash initalized\n");

    switch (flash_check_id()) {
        case FLASH_ID_NOT_RESPONDING:
            health_report_fault(FAULT_FLASH_NOT_RESPONDING);
            break;
        case FLASH_ID_MISMATCH:
            health_report_fault(FAULT_FLASH_ID_MISMATCH);
            break;
        case FLASH_ID_OK:
            health_clear_fault(FAULT_FLASH_NOT_RESPONDING);
            health_clear_fault(FAULT_FLASH_ID_MISMATCH);
            break;
    }

    uint8_t protection_reg = flash_read_register(W25N_STATUS_REG);
    cdc_printf("Protection Register: 0x%02X\n", protection_reg);

    // Read Protection Register
    uint8_t config_reg = flash_read_register(W25N_CONFIG_REG);
    cdc_printf("Configuration Register: 0x%02X\n", config_reg);
    // Read Configuration Register
    uint8_t status_reg = flash_read_register(W25N_STATUS_REG);
    cdc_printf("Status Register: 0x%02X\n", status_reg);


    // BATTERY - the divider on GPIO 28. No fault bit: a board on USB power
    // with no battery is a normal bench setup, so it just reports unknown.
    battery_init();
    battery_print_status();

    // BARO INIT - MS5611 on SPI0 (shared with the radio, which is brought
    // up after this POST). Sets up the bus and deselects the radio first,
    // checks the PROM CRC and one reading, and reports FAULT_BARO_0 itself
    // on failure. Doesn't halt boot: baro_task() keeps retrying.
    baro_init();

    // IMU INIT - reports FAULT_IMU_0 itself on failure; does not halt
    // boot, since the device should still log/operate without it and
    // only the eventual arm-gate needs to actually refuse on this fault.
    imu_init();

    // GNSS INIT - this only checks the module is actually transmitting
    // *something*, not that it has a fix. A GGA/RMC reporting "no fix" is
    // perfectly fine and still counts as alive; this only catches a
    // module that's dead, unpowered, or wired wrong. Blocks up to 2s -
    // comfortably longer than one full output cycle even at a 1Hz update
    // rate, so a module that's merely slow to start doesn't false-fault.
    setup_gnss();
    if (gnss_check_alive_ms(2000)) {
        health_clear_fault(FAULT_GPS_0);

    } else {
        health_report_fault(FAULT_GPS_0);
        cdc_printf("GNSS module unresponsive\n");
    }

    // LOG INIT - only attempted if flash actually looked healthy above.
    // Without this, log_init() would still try to read/write metadata on
    // a chip already known to be absent or the wrong part - harmless
    // now that flash_wait_for_completion() is bounded (it'll time out
    // rather than hang), but still a wasted ~50ms per attempt, and still
    // a chance of acting on garbage read back from a non-responding bus.
    if (!health_is_set(FAULT_FLASH_NOT_RESPONDING) && !health_is_set(FAULT_FLASH_ID_MISMATCH)) {
        log_init();
        log_update_space_faults();
    } else {
        cdc_printf("Skipping log init - flash is not usable\n");
    }
}

void spacenav_board_post_report(void) {

    // report the health status after checking and should probably and write them to the log file if possible.
    uint32_t faults = health_get_faults();
    cdc_printf("Health status: 0x%08lx\n", (unsigned long)faults);
    for (uint32_t bit = 1; bit != 0; bit <<= 1) {
        if (faults & bit) {
            cdc_printf("  - %s%s\n", health_fault_name((fault_flag_t)bit),
                health_fault_is_critical((fault_flag_t)bit) ? " (critical)" : " (advisory)");
        }
    }

    if (!health_has_critical_fault()) {
        buzzer_chime_play_boot_ready();
    }

    // Not implemented yet - noted here as a reminder since they came up
    // while sketching this: an "armed" chime, a "low battery" chime, and
    // the earlier boot_coin/boot_confirm/fail/lock ideas.
}
