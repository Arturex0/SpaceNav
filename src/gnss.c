#include "gnss.h"
#include "utils.h"
#include "led.h"

#define INDENT_SPACES "  "


char buffer[BUFFER_SIZE];
int buffer_index = 0;


gps_data_t gps_data_core;
gps_data_t protected_gps_data;  // For mutex-protected access

mutex_t gps_mutex;



bool gga_read_flag = false;



void setup_gnss() {
    mutex_init(&gps_mutex); 

    uart_init(GNSS_PORT, GNSS_BAUD_RATE);
    gpio_set_function(GNSS_TX_PIN, GPIO_FUNC_UART);
    gpio_set_function(GNSS_RX_PIN, GPIO_FUNC_UART);
    uart_set_format(GNSS_PORT, 8, 1, UART_PARITY_NONE);
}


void read_gnss_data(){

    int i = 0;
    while(i < BUFFER_SIZE -1){
        if (uart_is_readable(GNSS_PORT)) {
            buffer[i] = uart_getc(GNSS_PORT);
            i++;
        } else {
            sleep_us(10);
        }
    }


    buffer[BUFFER_SIZE-1] = '\n';

    char *sentence = strtok(buffer, "\n");
    while (sentence != NULL) {
        process_sentence(sentence);
        sentence = strtok(NULL, "\n");
    }


    if(gga_read_flag){
        // Push the data to protected struct
        mutex_enter_blocking(&gps_mutex);  // Lock the mutex for safe reading

        protected_gps_data = gps_data_core;


        mutex_exit(&gps_mutex);

        gga_read_flag = false;

        led_flash_color(0, 0, 255, 10);  // Flash blue on successful GGA read

    }

        
}


void process_sentence(const char *sentance){

    switch (minmea_sentence_id(sentance, false)) {
        case MINMEA_SENTENCE_GGA: {

            struct minmea_sentence_gga frame;
                if (minmea_parse_gga(&frame, sentance)) {
                    // printf(INDENT_SPACES "$xxGGA: fix quality: %d\n", frame.fix_quality);



                    gps_data_core.lat = minmea_tocoord(&frame.latitude);
                    gps_data_core.lon = minmea_tocoord(&frame.longitude);
                    gps_data_core.alt = minmea_tofloat(&frame.altitude);
                    gps_data_core.fix = frame.fix_quality;
                    gps_data_core.num_satellites  = frame.satellites_tracked;
                    gps_data_core.hours = frame.time.hours;
                    gps_data_core.minutes = frame.time.minutes;
                    gps_data_core.seconds = frame.time.seconds;
                    gps_data_core.microseconds = frame.time.microseconds;


                    gga_read_flag = true;
                    


                }
                else {
                    // printf(INDENT_SPACES "$xxGGA sentence is not parsed\n");
                }
            
        } break;

        case MINMEA_INVALID: {
                // printf(INDENT_SPACES "$xxxxx sentence is not valid\n");
            } break;

            default: {
                // printf(INDENT_SPACES "$xxxxx sentence is not parsed\n");
            } break;
    }

}




void get_gps_data(){

    mutex_enter_blocking(&gps_mutex);  // Lock the mutex for safe reading

    sensor_data.gps = protected_gps_data;


    mutex_exit(&gps_mutex);

}