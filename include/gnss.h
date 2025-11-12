#ifndef GPS_H
#define GPS_H


#include "pico/stdlib.h"
#include "pico/sync.h"
#include <stdio.h>
#include <string.h>
#include "minmea.h"



#define GNSS_BAUD_RATE 9600
#define GNSS_PORT      uart0

#define GNSS_TX_PIN   13
#define GNSS_RX_PIN   12
#define GNSS_RST_PIN  11


#define BUFFER_SIZE 512


// Define global struct to hold GPS data
typedef struct {
    float lat;
    float lon;
    float alt;
    int fix;
    int num_satellites;
    int hours;
    int minutes;
    int seconds;
    int microseconds;
    

} gps_data_t;



extern mutex_t gps_mutex;





// Function definitions 


void setup_gnss();
void read_gnss_data();
void process_sentence(const char *sentance);
void get_gps_data();


#endif