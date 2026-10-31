#include "pico/stdlib.h"
#include "imu.h"
#include "cdc_device.h"
#include "log.h"
#include "health.h"

#include <stdio.h>
#include <stdint.h>

bno055_t bno;
bno055_accel_double_t raw_accel_data;
bno055_mag_double_t raw_mag_data;
bno055_gyro_double_t raw_gyro_data;

mutex_t imu_mutex;
static imu_data_t imu_data_core;
static imu_data_t protected_imu_data;


void i2c_scan(i2c_inst_t *i2c)
{
    cdc_printf("Scanning I2C bus...\r\n");
    int found = 0;

    for (uint8_t addr = 0x08; addr <= 0x77; addr++) {
        uint8_t rx;
        // 1-byte read: device must ACK its address to return >= 0
        int ret = i2c_read_timeout_us(i2c, addr, &rx, 1, false, 5000);

        if (ret >= 0) {
            cdc_printf("Device at 0x%02X (read 0x%02X)\r\n", addr, rx);
            found++;
        }
    }

    cdc_printf("Scan done, %d device(s) found\r\n", found);
}


#define BNO055_CHIP_ID    0xA0

// Rocket sensor profile (AMG mode). The accel tops out at +/-16 g; readings
// clip above that, so a separate high-g accelerometer is needed for boost.
#define IMU_ACCEL_RANGE   BNO055_ACCEL_RANGE_16G
#define IMU_ACCEL_BW      BNO055_ACCEL_BW_500HZ
#define IMU_GYRO_RANGE    BNO055_GYRO_RANGE_2000DPS
#define IMU_GYRO_BW       BNO055_GYRO_BW_230HZ
#define IMU_MAG_ODR       BNO055_MAG_DATA_OUTRATE_30HZ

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

    mutex_init(&imu_mutex);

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

    // i2c_scan(i2c_default);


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
        health_report_fault(FAULT_IMU_0);
        return -1;
    }

    // Every step below must succeed for the IMU to be considered healthy -
    // a chip that answers the initial ID probe but then refuses to accept
    // configuration is just as unusable as one that was never there.
    bool init_failed = false;


    // stupic code should just use imu_addr
    int8_t res = bno055_pico_init(&bno, i2c_default, imu_addr);
    
    if (res) {
        cdc_printf("BNO055 inilization failed!\n");
        init_failed = true;
    }
    sleep_ms(100);

    res = bno055_set_power_mode(BNO055_POWER_MODE_NORMAL);
    if (res) {
        cdc_printf("BNO055 power mode set failed!\n");
        init_failed = true;
    }
    sleep_ms(100);

    // Rocket profile: AMG (unfused) so the gyro/accel/mag are not driven by
    // the closed fusion filter, which assumes the accel mostly sees gravity
    // and would be corrupted by boost/clipping. Sensor ranges and bandwidths
    // are only user-configurable in non-fusion modes, and are written from
    // CONFIG mode.
    res = bno055_set_operation_mode(BNO055_OPERATION_MODE_CONFIG);
    if (res) {
        cdc_printf("BNO055 config mode set failed!\n");
        init_failed = true;
    }
    sleep_ms(25);   // any mode -> CONFIGMODE takes 19 ms

    res = bno055_set_accel_range(IMU_ACCEL_RANGE);
    res |= bno055_set_accel_bw(IMU_ACCEL_BW);
    res |= bno055_set_accel_power_mode(BNO055_ACCEL_NORMAL);
    if (res) {
        cdc_printf("BNO055 accel config failed!\n");
        init_failed = true;
    }

    res = bno055_set_gyro_range(IMU_GYRO_RANGE);
    res |= bno055_set_gyro_bw(IMU_GYRO_BW);
    res |= bno055_set_gyro_power_mode(BNO055_GYRO_POWER_MODE_NORMAL);
    if (res) {
        cdc_printf("BNO055 gyro config failed!\n");
        init_failed = true;
    }

    res = bno055_set_mag_data_output_rate(IMU_MAG_ODR);
    res |= bno055_set_mag_operation_mode(BNO055_MAG_OPERATION_MODE_REGULAR);
    res |= bno055_set_mag_power_mode(BNO055_MAG_POWER_MODE_NORMAL);
    if (res) {
        cdc_printf("BNO055 mag config failed!\n");
        init_failed = true;
    }

    res = bno055_set_operation_mode(BNO055_OPERATION_MODE_AMG);
    if (res) {
        cdc_printf("BNO055 operation mode set failed!\n");
        init_failed = true;
    }
    sleep_ms(25);   // CONFIGMODE -> any mode takes 7 ms

    if (init_failed) {
        health_report_fault(FAULT_IMU_0);
        return -1;
    }

    health_clear_fault(FAULT_IMU_0);
    cdc_printf("BNO055 initialized succefuly\n");


    return 0;

}



void imu_sample(){

    bno055_get_accel_calib_stat(&imu_data_core.accel_calibration_status);
    bno055_get_mag_calib_stat(&imu_data_core.mag_calibration_status);
    bno055_get_gyro_calib_stat(&imu_data_core.gyro_calibration_status);

    bno055_convert_double_accel_xyz_msq(&imu_data_core.accel);
    bno055_convert_double_mag_xyz_uT(&imu_data_core.mag);
    bno055_convert_double_gyro_xyz_rps(&imu_data_core.gyro);
    bno055_convert_double_temp_celsius(&imu_data_core.temperature);

    imu_data_core.timestamp_us = time_us_64();
    imu_data_core.valid = true; // probably should check if the data is acually valid 

    mutex_enter_blocking(&imu_mutex);
    protected_imu_data = imu_data_core;
    mutex_exit(&imu_mutex);

    cdc_printf("imudata: %llu, %.4f, %.4f, %.4f\n", (unsigned long long)imu_data_core.timestamp_us, imu_data_core.accel.x, imu_data_core.accel.y, imu_data_core.accel.z);

    if (log_is_active()) {
        char line[160];
        int len = snprintf(line, sizeof(line),
            "IMU,%llu,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.4f,%.2f,%u,%u,%u\n",
            (unsigned long long)imu_data_core.timestamp_us,
            imu_data_core.accel.x, imu_data_core.accel.y, imu_data_core.accel.z,
            imu_data_core.mag.x, imu_data_core.mag.y, imu_data_core.mag.z,
            imu_data_core.gyro.x, imu_data_core.gyro.y, imu_data_core.gyro.z,
            imu_data_core.temperature,
            imu_data_core.accel_calibration_status,
            imu_data_core.mag_calibration_status,
            imu_data_core.gyro_calibration_status);
        if (len > 0) {
            log_append((const uint8_t *)line, (size_t)len);
        }
    }
}


void get_imu_data(imu_data_t *out){
    mutex_enter_blocking(&imu_mutex);
    *out = protected_imu_data;
    mutex_exit(&imu_mutex);
}
