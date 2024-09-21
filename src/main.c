#include "pico/stdlib.h"
#include "lfs_config.h"
#include "flash_driver.h"
#include "utils.h"
#include "radio.h"

// Handle mode switching
// Init everything






int main(){

    init();
    // Check if config button is pressed

    setFlightMode(STANDBY_MODE);

    

    

    // // If config button is presses jump to CONFIG MODE


    while(true){
        //  1. Read sensors 
        readSensorData();
        //  2. Navigate - calculates rocket position 
        //  3. transmit - transmits the data
        radioController();
        //  4. updates flght mode 
        updateFlightMode();
        //  5. logs the data to the flash memmory
        logFlightData();
        //  6. possible time frame constraints 
    }

    return 0;

}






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


    fs_mount();
    printf("FS mounted");

}
