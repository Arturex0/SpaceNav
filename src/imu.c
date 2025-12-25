#include "pico/stdlib.h"
#include "imu.h"
#include "utils.h"
#include "main.h"

#include <stdio.h>
#include <stdint.h>

bno055_t bno;
bno055_accel_double_t raw_accel_data;
bno055_mag_double_t raw_mag_data;
bno055_gyro_double_t raw_gyro_data;


void i2c_scan(i2c_inst_t *i2c)
{
    cdc_printf("Scanning I2C bus...\r\n");

    for (uint8_t addr = 0x08; addr <= 0x77; addr++) {
        uint8_t dummy;
        int ret = i2c_read_blocking(
            i2c,
            addr,
            &dummy,
            1,
            false
        );

        if (ret == 1) {
            cdc_printf("I2C device found at 0x%02X\r\n", addr);
        }
    }

    printf("Scan done\r\n");
}

#define BNO055_CHIP_ID    0xA0

bool bno055_is_alive(i2c_inst_t *i2c, uint8_t addr)
{
    uint8_t reg = BNO055_CHIP_ID_REG;
    uint8_t id  = 0;

    // Write register address
    int ret = i2c_write_blocking(i2c, addr, &reg, 1, true);
    if (ret != 1) {
        return false;
    }

    // Read chip ID
    ret = i2c_read_blocking(i2c, addr, &id, 1, false);
    if (ret != 1) {
        return false;
    }

    return (id == BNO055_CHIP_ID);
}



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

    cdc_printf("Checking BNO055...\n");

    uint8_t imu_addr = 0;

    if (bno055_is_alive(i2c_default, BNO055_I2C_ADDR1)) {
        imu_addr = BNO055_I2C_ADDR1;
        cdc_printf("BNO055 found at 0x%02X\n", imu_addr);
    }
    else if (bno055_is_alive(i2c_default, BNO055_I2C_ADDR2)) {
        imu_addr = BNO055_I2C_ADDR2;
        printf("BNO055 found at 0x%02X\n", imu_addr);
    }
    else {
        cdc_printf("BNO055 not responding!\n");
        return -1;
    }


   
    int8_t res = bno055_pico_init(&bno, i2c_default, BNO055_I2C_ADDR1);
    if (res) {
        res = bno055_pico_init(&bno, i2c_default, BNO055_I2C_ADDR2);
    }
    if (res) {
        cdc_printf("BNO055 inilization failed!\n");
    }
    sleep_ms(100);

    res = bno055_set_power_mode(BNO055_POWER_MODE_NORMAL);
    if (res) {
        cdc_printf("BNO055 power mode set failed!\n");
    }
    sleep_ms(100);

    res = bno055_set_operation_mode(BNO055_OPERATION_MODE_NDOF);
    if (res) {
        printf("BNO055 operation mode set failed!\n");
    }
    sleep_ms(100);

    cdc_printf("BNO055 initialized succefuly\n");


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