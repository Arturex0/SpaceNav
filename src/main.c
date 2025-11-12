#include "pico/stdlib.h"
#include <stdio.h>
#include "pico/sync.h"
#include "pico/multicore.h"
#include "lfs_config.h"
#include "flash_driver.h"
#include "utils.h"
#include "radio.h"
#include "mode_manager.h"
#include "gnss.h"
#include "main.h"
#include "pico_lora.h"
#include "imu.h"
#include "led.h"
#include "crc32.h"
#include "log.h"
#include "bsp/board.h"
#include "tusb.h"
// Handle mode switching
// Init everything



void core1_task(){

    // GNSS INIT

    setup_gnss();

    while(true){
        read_gnss_data();
    }
    
}



int main(){

    stdio_init_all();
    sleep_ms(1000);

    // TODO: detect pc conection and enter MSC mode

    init();
    log_init();

    tusb_init();

    while (1) {
        tud_task(); // handle USB
    }

    // flash_erase(0);
    // flash_erase(64);


    // uint8_t buffer1[2112];

    // int result = flash_read(0, 0, buffer1, 2112);
    // if (result != 0) {
    //     printf("Error reading flash: %d\n", result);
    // } else {
    //     printf("Flash Data (first 2112 bytes):\n");
    //     print_hex_data(buffer1, 2112);
    // }


    // log_init();
    // log_start_new_session();

    // log_append((const uint8_t *)"Hello, World!\n", 14);
    // log_append((const uint8_t *)"Logging data to NAND flash.\n", 28);
    // log_append((const uint8_t *)"This is a test of the logging system.\n", 37);

    // log_flush();



    
    // uint8_t buffer2[2112];



    // int result1 = flash_read(64, 0, buffer2, 2112);
    // if (result1 != 0) {
    //     printf("Error reading flash: %d\n", result1);
    // } else {
    //     printf("Flash Data (first 2112 bytes):\n");
    //     print_hex_data(buffer2, 2112);
    // }

    // // flash_read_first_20_pages(64);



    // // char buffer[64];
    // // memset(buffer, 'A', 64);  // Fill the buffer with 'A'


    // // flash_write(0, 2048, buffer, 64);




    // uint8_t buffer3[2112];



    // int result2 = flash_read(65, 0, buffer3, 2112);
    // if (result2 != 0) {
    //     printf("Error reading flash: %d\n", result2);
    // } else {
    //     printf("Flash Data (first 2112 bytes):\n");
    //     print_hex_data(buffer3, 2112);
    // }


    // uint8_t buffer4[2112];



    // int result3 = flash_read(66, 0, buffer4, 2112);
    // if (result3 != 0) {
    //     printf("Error reading flash: %d\n", result3);
    // } else {
    //     printf("Flash Data (first 2112 bytes):\n");
    //     print_hex_data(buffer4, 2112);
    // }


    //  uint8_t buffer5[2112];



    // int result4 = flash_read(67, 0, buffer5, 2112);
    // if (result4 != 0) {
    //     printf("Error reading flash: %d\n", result4);
    // } else {
    //     printf("Flash Data (first 2112 bytes):\n");
    //     print_hex_data(buffer5, 2112);
    // }





    multicore_launch_core1(core1_task);

    while(true){
        sleep_ms(1000);
    }

    sleep_ms(5000);


    

    if(gpio_get(BUTTON_PIN) == 0){
        set_flight_mode(CONFIG_MODE);
        printf("Entered config mode\n");

        lfs_ls("/");
        file_read();
        file_read_buff();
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
        while(1);



    }else{
        set_flight_mode(STANDBY_MODE);
        printf("Entered standby mode\n");

        log_init();
    }


    setup_lora();



    while(true){
        //  1. Read sensors 
        read_sensor_data();
        //  2. Navigate - calculates rocket position 
        //  3. transmit - transmits the data
        radioController();
        //  4. updates flght mode 
        // update_flight_mode();
        //  5. logs the data to the flash memmory
        // log_sensor_data();
        //  6. possible time frame constraints 

        // sleep_ms(50);

    }

    return 0;

}



void init (){

    
    gpio_init(BUTTON_PIN);
    gpio_set_dir(BUTTON_PIN, GPIO_IN);
    gpio_pull_up(BUTTON_PIN);


    led_init();

    led_off();

    

    //     led_fade_to(255, 0, 0, 1000, 50);   // Red
    //     sleep_ms(1000);
    //     led_fade_to(255, 255, 0, 1000, 50); // Yellow
    //     sleep_ms(1000);
    //     led_fade_to(0, 255, 0, 1000, 50);   // Greens
    //     sleep_ms(1000);
    //     led_fade_to(0, 255, 255, 1000, 50); // Cyan
    //     sleep_ms(1000);
    //     led_fade_to(0, 0, 255, 1000, 50);   // Blue
    //     sleep_ms(1000);
    //     led_fade_to(255, 0, 255, 1000, 50); // Magenta
    //     sleep_ms(1000);
    //     led_fade_to(255, 255, 255, 1000, 50); // White
    //     sleep_ms(1000);
    //     led_fade_to(0, 0, 0, 1000, 50);     // Fade to black
    //     sleep_ms(1000);

    // }
    



    


    // FLASH INI


   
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



    // fs_format();
    // fs_mount();
    // printf("FS mounted");


    imu_init();

    

}
