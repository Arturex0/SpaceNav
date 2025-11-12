#ifndef LORA_H
#define LORA_H

#include "pico/stdlib.h"
#include <stdio.h>
#include "hardware/gpio.h"
#include "hardware/spi.h"
#include "string.h"
#include <stdbool.h>


#define PIN_MISO 16
#define PIN_CS   17
#define PIN_SCK  18
#define PIN_MOSI 19

#define SPI_PORT spi0
#define READ_BIT 0x80

#define LORA_DEFAULT_SPI           spi0
#define LORA_DEFAULT_SPI_FREQUENCY 8E6
#define LORA_DEFAULT_SS_PIN        17
#define LORA_DEFAULT_RESET_PIN     20
#define LORA_DEFAULT_DIO0_PIN      6

#define PA_OUTPUT_RFO_PIN          0
#define PA_OUTPUT_PA_BOOST_PIN     1

// Forward declaration for LoRaClass
typedef struct LoRaClass LoRaClass;

// Structure equivalent to LoRaClass in C++
struct LoRaClass {
    spi_inst_t *_spi;
    int _ss;
    int _reset;
    int _dio0;
    long _frequency;
    int _packetIndex;
    int _implicitHeaderMode;
    void (*_onReceive)(int);
    void (*_onCadDone)(bool);
    void (*_onTxDone)();
};

// Function prototypes for LoRa class methods

void LoRa_init(LoRaClass *lora);  // Equivalent to the constructor

int LoRa_begin(LoRaClass *lora, long frequency);
void LoRa_end(LoRaClass *lora);

int LoRa_beginPacket(LoRaClass *lora, int implicitHeader);
int LoRa_endPacket(LoRaClass *lora, bool async);

int LoRa_parsePacket(LoRaClass *lora, int size);
int LoRa_packetRssi(LoRaClass *lora);
float LoRa_packetSnr(LoRaClass *lora);
long LoRa_packetFrequencyError(LoRaClass *lora);

int LoRa_rssi(LoRaClass *lora);

size_t LoRa_write_byte(LoRaClass *lora, uint8_t byte);
size_t LoRa_write_buffer(LoRaClass *lora, const uint8_t *buffer, size_t size);

int LoRa_available(LoRaClass *lora);
int LoRa_read(LoRaClass *lora);
int LoRa_peek(LoRaClass *lora);
void LoRa_flush(LoRaClass *lora);

void LoRa_onCadDone(LoRaClass *lora, void (*callback)(bool));
void LoRa_onReceive(LoRaClass *lora, void (*callback)(int));
void LoRa_onTxDone(LoRaClass *lora, void (*callback)());

void LoRa_receive(LoRaClass *lora, int size);
void LoRa_channelActivityDetection(LoRaClass *lora);

void LoRa_idle(LoRaClass *lora);
void LoRa_sleep(LoRaClass *lora);

void LoRa_setTxPower(LoRaClass *lora, int level, int outputPin);
void LoRa_setFrequency(LoRaClass *lora, long frequency);
void LoRa_setSpreadingFactor(LoRaClass *lora, int sf);
void LoRa_setSignalBandwidth(LoRaClass *lora, long sbw);
void LoRa_setCodingRate4(LoRaClass *lora, int denominator);
void LoRa_setPreambleLength(LoRaClass *lora, long length);
void LoRa_setSyncWord(LoRaClass *lora, int sw);
void LoRa_enableCrc(LoRaClass *lora);
void LoRa_disableCrc(LoRaClass *lora);
void LoRa_enableInvertIQ(LoRaClass *lora);
void LoRa_disableInvertIQ(LoRaClass *lora);

void LoRa_setOCP(LoRaClass *lora, uint8_t mA); // Over Current Protection control
void LoRa_setGain(LoRaClass *lora, uint8_t gain); // Set LNA gain

uint8_t LoRa_random(LoRaClass *lora);

void LoRa_setPins(LoRaClass *lora, int ss, int reset, int dio0);
void LoRa_setSPI(LoRaClass *lora, spi_inst_t *spi);
void LoRa_setSPIFrequency(LoRaClass *lora, uint32_t frequency);

void LoRa_dumpRegisters(LoRaClass *lora);

// Private functions (internal usage)
void LoRa_explicitHeaderMode(LoRaClass *lora);
void LoRa_implicitHeaderMode(LoRaClass *lora);

void LoRa_handleDio0Rise(LoRaClass *lora);
bool LoRa_isTransmitting(LoRaClass *lora);

int LoRa_getSpreadingFactor(LoRaClass *lora);
long LoRa_getSignalBandwidth(LoRaClass *lora);
void LoRa_setLdoFlag(LoRaClass *lora);

uint8_t LoRa_readRegister(LoRaClass *lora, uint8_t address);
void LoRa_writeRegister(LoRaClass *lora, uint8_t address, uint8_t value);
uint8_t LoRa_singleTransfer(LoRaClass *lora, uint8_t address, uint8_t value);

void LoRa_onDio0Rise(uint gpio, uint32_t events);

// Global instance declaration (equivalent to 'extern LoRaClass LoRa;' in C++)
extern LoRaClass LoRa;





int test_setup();
uint8_t test_version();
#endif // LORA_H
