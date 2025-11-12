#include "radio.h"
#include "utils.h"

// // include the library
#include  "pico_lora.h"


LoRaClass lora; 


typedef struct {
    float longitude;
    float latitude;
    float pressure;
    float temperature;
    float fix;
    float gps_altitude;
    float ax;
    float ay;
    float az;
    float numSatellites;
}LoRaSendData;


int setup_lora(){
    printf("[SX1276] Initializing ... ");
    LoRa_init(&lora);
    int state = LoRa_begin(&lora, 434E6);
    if (!state) {
        printf("failed, state: %d\n", state);
        return 1;
        
    }


    LoRa_setSpreadingFactor(&lora, 11);
    LoRa_setCodingRate4(&lora, 5);

    
    printf("success!\n");

    return 0;

}


void radioController(){


    if(LoRa_isTransmitting(&lora)){

        printf("CURRENTLY TRANSMITTING\n");
        sleep_ms(100);

    }else{

    LoRa_beginPacket(&lora, 0);
    printf("begin packet finished!\n");


    LoRaSendData LoRaData; 

    LoRaData.longitude = sensor_data.gps.lon;
    LoRaData.latitude = sensor_data.gps.lat;
    LoRaData.fix = sensor_data.gps.fix;
    LoRaData.gps_altitude = sensor_data.gps.alt;
    LoRaData.temperature = 21.37;
    LoRaData.numSatellites = sensor_data.gps.num_satellites;
    LoRaData.ax = sensor_data.accel.x;
    LoRaData.ay = sensor_data.accel.y;
    LoRaData.az = sensor_data.accel.z;




    const unsigned char* packet = (const unsigned char*)(&LoRaData);
    size_t dataSize = sizeof(LoRaSendData);

    // Write a start byte (0xAA)
    LoRa_write_byte(&lora, 0xAA);

    // Write the entire packet
    LoRa_write_buffer(&lora, packet, dataSize);

    // End the packet (async mode: true for non-blocking, false for blocking)
    LoRa_endPacket(&lora, true);

    printf("end packet finished\n");


    }

}


    
// // Transmit:


// //  Check if I am currently transmitting, is so return
// // Check for recieve flag
// // If recieve flag is set then read the data
// // Responnd with the ACK and sensr data



// }