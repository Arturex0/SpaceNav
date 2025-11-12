#ifndef UTILS_H
#define UTILS_H

#include "imu.h"
#include "gnss.h"


typedef struct {

    gps_data_t gps;
    bno055_accel_double_t accel;
    bno055_mag_double_t mag;           
    bno055_gyro_double_t gyro;

    double imu_temperature;             // IMU temperature
    uint8_t calibrationStatus;          // General calibration status
    uint8_t accel_calibration_status;   // Accelerometer calibration status
    uint8_t mag_calibration_status;     // Magnetometer calibration status
    uint8_t gyro_calibration_status;    // Gyroscope calibration stat  


} sensor_data_t;


extern sensor_data_t sensor_data;


// Function definitions

void read_sensor_data();
void sensor_data_to_csv(const sensor_data_t *data, char *csv_line);

#endif