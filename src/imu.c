#include "pico/stdlib.h"
#include "imu.h"
#include "utils.h"

#include <stdio.h>
#include <stdint.h>

bno055_t bno;
bno055_accel_double_t raw_accel_data;
bno055_mag_double_t raw_mag_data;
bno055_gyro_double_t raw_gyro_data;


int imu_init() {
    
    stdio_init_all();
    sleep_ms(2000);

    const uint sda_pin = 4;
    const uint scl_pin = 5;

    gpio_init(sda_pin);
    gpio_init(scl_pin);
    gpio_set_function(sda_pin, GPIO_FUNC_I2C);
    gpio_set_function(scl_pin, GPIO_FUNC_I2C);
    gpio_pull_up(sda_pin);
    gpio_pull_up(scl_pin);
    i2c_init(i2c_default, 400 * 1000);

   
    int8_t res = bno055_pico_init(&bno, i2c_default, BNO055_I2C_ADDR1);
    if (res) {
        res = bno055_pico_init(&bno, i2c_default, BNO055_I2C_ADDR2);
    }
    if (res) {
        printf("BNO055 inilization failed!\n");
    }
    sleep_ms(100);

    res = bno055_set_power_mode(BNO055_POWER_MODE_NORMAL);
    if (res) {
        printf("BNO055 power mode set failed!\n");
    }
    sleep_ms(100);

    res = bno055_set_operation_mode(BNO055_OPERATION_MODE_NDOF);
    if (res) {
        printf("BNO055 operation mode set failed!\n");
    }
    sleep_ms(100);

    printf("BNO055 initialized succefuly\n");


    //TODO: Set config for 50 other things 


    return 0;

}



void get_imu_data(){

        bno055_get_accel_calib_stat(&sensor_data.accel_calibration_status);
        printf("Accel Calibration Status: %u\n",sensor_data.accel_calibration_status);

        bno055_get_mag_calib_stat(&sensor_data.mag_calibration_status);
        printf("Mag Calibration Status: %u\n", sensor_data.mag_calibration_status);

        bno055_get_gyro_calib_stat(&sensor_data.gyro_calibration_status);
        printf("Gyro Calibration Status: %u\n", sensor_data.gyro_calibration_status);

        bno055_convert_double_accel_xyz_msq(&sensor_data.accel);
        printf("x: %3.2f,   y: %3.2f,   z: %3.2f\n", sensor_data.accel.x, sensor_data.accel.y, sensor_data.accel.z);

        bno055_convert_double_mag_xyz_uT(&sensor_data.mag);
        printf("x: %3.2f,   y: %3.2f,   z: %3.2f\n", sensor_data.mag.x, sensor_data.mag.y, sensor_data.mag.z);

        bno055_convert_double_gyro_xyz_rps(&sensor_data.gyro);
        printf("x: %3.2f,   y: %3.2f,   z: %3.2f\n", sensor_data.gyro.x, sensor_data.gyro.y, sensor_data.gyro.z);

        bno055_convert_double_temp_celsius(&sensor_data.imu_temperature);
        printf("Temperature: %3.2f\n", sensor_data.imu_temperature);


}