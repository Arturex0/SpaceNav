#ifndef GPS_H
#define GPS_H


#include "pico/stdlib.h"
#include "pico/sync.h"
#include <stdio.h>
#include <string.h>
#include <stdbool.h>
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
    uint32_t unix_time;     // epoch seconds from RMC date+time; 0 until first valid RMC
    uint64_t timestamp_us;  // time_us_64() at the moment this reading was committed
    bool valid;             // true once committed from a fix_quality > 0 GGA

} gps_data_t;



extern mutex_t gps_mutex;





// Function definitions


void setup_gnss();
void gnss_task();
void process_sentence(const char *sentance);
void get_gps_data(gps_data_t *out);

// POST-only liveness check: blocks up to timeout_ms waiting for *any*
// byte to arrive over the GNSS UART - not a fix, not even a valid NMEA
// sentence, just evidence the module is actually transmitting something.
// A GGA/RMC sentence reporting "no fix" still counts as alive; the only
// thing this is meant to catch is a module that's dead, unpowered, or
// wired wrong and produces nothing at all. Call once, after setup_gnss().
bool gnss_check_alive_ms(uint32_t timeout_ms);


#endif
