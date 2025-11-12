#ifndef RADIO_H
#define RADIO_H


#define LORA_SPI_PORT spi0
#define LORA_MISO     16
#define LORA_MOSI     19
#define LORA_SCK      18

#define LORA_NSS 17
#define LORA_RST 20
#define LORA_DIO0 6
#define LORA_DIO1 7


// Function definitions
int setup_lora();
void radioController();

#endif