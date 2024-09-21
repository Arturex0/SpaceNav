#include "pico/stdlib.h"
#include "lfs_config.h"
#include "flash_driver.h"

// Handle mode switching
// Init everything


enum FlightMode {
    CONFIG_MODE,
    STANDBY_MODE,
    ARMED_MODE,
    ASCENT_MODE,
    DESCENT_MODE,
    RECOVERY_MODE
};

enum FlightMode current_mode = STANDBY_MODE;



int main(){



    fs_mount();

    printf("FS mounted");


    test_boot();

    printf("test boot done");

    fs_unmount();

    printf("FS unmounted");

    // // If config button is presses jump to CONFIG MODE


    while(true){
        //  1. Read sensors 
        //  2. Navigate - calculates rocket position 
        //  3. transmit - transmits the data
        //  4. updates flght mode 
        //  5. logs the data to the flash memmory 
        //  6. possible time frame constraints 
    }

    return 0;

}



void setFlightMode(enum )
void updateFlightMode() // This function will check if a condition is met to switch to other flight mode



void init (){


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

}
