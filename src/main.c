#include "pico/stdlib.h"
#include "lfs_config.h"
#include "flash_driver.h"

// Handle mode switching
// Init everything


// enum FlightMode {
//     CONFIG_MODE,
//     STANDBY_MODE,
//     ARMED_MODE,
//     ASCENT_MODE,
//     DESCENT_MODE,
//     RECOVERY_MODE
// };

// FlightMode current_mode = STANDBY_MODE;



int main(){

    stdio_init_all();

    flash_init();

    printf("Flash initalized");

    read_flash_id();


    uint8_t protection_reg = flash_read_register(W25N_STATUS_REG);
    printf("Protection Register: 0x%02X\n", protection_reg);

    // Read Protection Register
    uint8_t config_reg = flash_read_register(W25N_CONFIG_REG);
    printf("Configuration Register: 0x%02X\n", config_reg);

    // Read Configuration Register
    uint8_t status_reg = flash_read_register(W25N_STATUS_REG);
    printf("Status Register: 0x%02X\n", status_reg);


    fs_mount();

    printf("FS mounted");


    test_boot();

    printf("test boot done");

    fs_unmount();

    printf("FS unmounted");

    // // If config button is presses jump to CONFIG MODE

    return 0;

}