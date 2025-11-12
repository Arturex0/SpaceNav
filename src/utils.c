#include "utils.h"

sensor_data_t sensor_data;


void read_sensor_data(){
    // Read sensor data

    // Read GPS
    get_gps_data();
    get_imu_data();

    printf("Reading GPS!\n");
    printf("Lat: %f\n", sensor_data.gps.lat);
    printf("Lon: %f\n", sensor_data.gps.lon);
    printf("Altitude: %f\n", sensor_data.gps.alt);
    printf("Fix: %d\n", sensor_data.gps.fix);
    printf("Satelites tracked: %d\n", sensor_data.gps.num_satellites);
    printf("Hours: %d\n", sensor_data.gps.hours);
    printf("Minutes: %d\n", sensor_data.gps.minutes);
    printf("Seconds: %d\n", sensor_data.gps.seconds);
    printf("Microseconds %d\n", sensor_data.gps.microseconds);


}


void sensor_data_to_csv(const sensor_data_t *data, char *csv_line) {
    snprintf(csv_line, 512, 
             "%.6f,%.6f,%.2f,%d,%d,%02d:%02d:%02d.%06d,%.10f,%.10f,%.10f,%.10f,%.10f,%.10f,%.10f,%.10f,%.10f,%.10f,%u,%u,%u\n",
             data->gps.lat,                                // Latitude
             data->gps.lon,                                // Longitude
             data->gps.alt,                                // Altitude
             data->gps.fix,                                // GPS fix status
             data->gps.num_satellites,                     // Number of satellites
             data->gps.hours,                              // Hours
             data->gps.minutes,                            // Minutes
             data->gps.seconds,                            // Seconds
             data->gps.microseconds,                       // Microseconds
             data->accel.x,                                // Accelerometer X
             data->accel.y,                                // Accelerometer Y
             data->accel.z,                                // Accelerometer Z
             data->mag.x,                                  // Magnetometer X
             data->mag.y,                                  // Magnetometer X 
             data->mag.z,                                  // Magnetometer X
             data->gyro.x,                                 // Gyroscope X
             data->gyro.y,                                 // Gyroscope Y
             data->gyro.z,                                 // Gyroscope Z
             data->imu_temperature,                        // IMU temperature
             data->accel_calibration_status,               // Accelerometer calibration status
             data->mag_calibration_status,                 // Magnetometer calibration status
             data->gyro_calibration_status);               // Gyroscope calibration status
}

