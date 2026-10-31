#ifndef IMU_H
#define IMU_H


#include "pico/sync.h"
#include <stdint.h>
#include <stdbool.h>
#include "bno055.h"


typedef struct bno055_t bno055_t;


// Double accel xyz
// Double mag xyz
// Double gyro xyz
// Double temp

typedef struct bno055_accel_double_t bno055_accel_double_t;
typedef struct bno055_mag_double_t bno055_mag_double_t;
typedef struct bno055_gyro_double_t bno055_gyro_double_t;


typedef struct {
    bno055_accel_double_t accel;
    bno055_mag_double_t mag;
    bno055_gyro_double_t gyro;
    double temperature;
    uint8_t accel_calibration_status;
    uint8_t mag_calibration_status;
    uint8_t gyro_calibration_status;
    uint64_t timestamp_us;  // time_us_64() at the moment this reading was taken
    bool valid;             // true once a full read cycle has completed
} imu_data_t;


extern mutex_t imu_mutex;


int imu_init();
void imu_sample();
void get_imu_data(imu_data_t *out);


#endif
