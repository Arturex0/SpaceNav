#ifndef IMU_H
#define IMU_H


#include "bno055.h"


typedef struct bno055_t bno055_t;


// Double accel xyz
// Double mag xyz
// Double gyro xyz
// Double temp 

typedef struct bno055_accel_double_t bno055_accel_double_t;
typedef struct bno055_mag_double_t bno055_mag_double_t; 
typedef struct bno055_gyro_double_t bno055_gyro_double_t;


int imu_init();
void get_imu_data();


#endif