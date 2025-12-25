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
// #include "buzzer.h"
// #include "buzzer_music.h"
// #include "notes.h"
#include "hardware/pwm.h"
#include "hardware/clocks.h"
#include <stdarg.h>


// Handle mode switching
// Init everything


void cdc_printf(const char *fmt, ...){
    char buf[256];
    char out[512];

    va_list args;
    va_start(args, fmt);
    int len = vsnprintf(buf, sizeof(buf), fmt, args);
    va_end(args);

    if (len <= 0) return;

    // Convert \n -> \r\n
    int j = 0;
    for (int i = 0; i < len && j < (int)sizeof(out) - 2; i++) {
        if (buf[i] == '\n') {
            out[j++] = '\r';
            out[j++] = '\n';
        } else {
            out[j++] = buf[i];
        }
    }
w
    tud_cdc_write(out, j);
    tud_cdc_write_flush();
}



void core1_task(){

    // GNSS INIT

    setup_gnss();

    while(true){
        read_gnss_data();
    }
    
}


void tud_task_core1(){

    tud_init(0);

    while (true) {
        tud_task();
    }
}



int main(){

    stdio_init_all();


    multicore_launch_core1(tud_task_core1);


    while (!tud_cdc_connected()) {
        sleep_ms(10);
    }




    init();




    // flash_erase(0);
    // flash_erase(64);


    log_init();
    

    sleep_ms(1000);

    

    // while (true)
    // {
    //     sleep_ms(1000);
    // }
    

    // Wait for the terminal to be ready 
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





    // multicore_launch_core1(core1_task);


    

    if(gpio_get(BUTTON_PIN) == 0){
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

        while(1){
            sleep_ms(1000);
        }



    }else{
        set_flight_mode(STANDBY_MODE);
        cdc_printf("Entered standby mode\n");

        log_start_new_session();

        // log_init();
    }


    // setup_lora();


    setup_gnss();



    while(true){
        //  1. Read sensors 
        read_gnss_data();
        read_sensor_data();
        //  2. Navigate - calculates rocket position 
        //  3. transmit - transmits the data
        // radioController();
        //  4. updates flght mode 
        // update_flight_mode();
        //  5. logs the data to the flash memmory
        char buffer[512];
        sensor_data_to_csv(&sensor_data, buffer);
        log_append((const uint8_t*)buffer, strlen(buffer));
        //  6. possible time frame constraints 

        sleep_ms(500);



        if(gpio_get(BUTTON_PIN) == 0){

            log_flush();
            while (true)
            {
                sleep_ms(1000);
            }
            

        }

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
    cdc_printf("Flash initalized");

    read_flash_id();


    uint8_t protection_reg = flash_read_register(W25N_STATUS_REG);
    cdc_printf("Protection Register: 0x%02X\n", protection_reg);

    // Read Protection Register
    uint8_t config_reg = flash_read_register(W25N_CONFIG_REG);
    cdc_printf("Configuration Register: 0x%02X\n", config_reg);
    // Read Configuration Register
    uint8_t status_reg = flash_read_register(W25N_STATUS_REG);
    cdc_printf("Status Register: 0x%02X\n", status_reg);



    // fs_format();
    // fs_mount();
    // printf("FS mounted");


    // imu_init();

    

}



