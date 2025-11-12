#include "pico_lora.h"


// registers
#define REG_FIFO                 0x00
#define REG_OP_MODE              0x01
#define REG_FRF_MSB              0x06
#define REG_FRF_MID              0x07
#define REG_FRF_LSB              0x08
#define REG_PA_CONFIG            0x09
#define IRQ_CAD_DETECTED_MASK    0x01
#define REG_OCP                  0x0b
#define REG_LNA                  0x0c
#define IRQ_CAD_DONE_MASK        0x04
#define REG_FIFO_ADDR_PTR        0x0d
#define REG_FIFO_TX_BASE_ADDR    0x0e
#define REG_FIFO_RX_BASE_ADDR    0x0f
#define REG_FIFO_RX_CURRENT_ADDR 0x10
#define REG_IRQ_FLAGS            0x12
#define REG_RX_NB_BYTES          0x13
#define REG_PKT_SNR_VALUE        0x19
#define REG_PKT_RSSI_VALUE       0x1a
#define REG_RSSI_VALUE           0x1b
#define REG_MODEM_CONFIG_1       0x1d
#define REG_MODEM_CONFIG_2       0x1e
#define REG_PREAMBLE_MSB         0x20
#define REG_PREAMBLE_LSB         0x21
#define REG_PAYLOAD_LENGTH       0x22
#define REG_MODEM_CONFIG_3       0x26
#define REG_FREQ_ERROR_MSB       0x28
#define REG_FREQ_ERROR_MID       0x29
#define REG_FREQ_ERROR_LSB       0x2a
#define REG_RSSI_WIDEBAND        0x2c
#define REG_DETECTION_OPTIMIZE   0x31
#define REG_INVERTIQ             0x33
#define REG_DETECTION_THRESHOLD  0x37
#define REG_SYNC_WORD            0x39
#define REG_INVERTIQ2            0x3b
#define REG_DIO_MAPPING_1        0x40
#define REG_VERSION              0x42
#define REG_PA_DAC               0x4d
#define MODE_CAD                 0x07

// modes
#define MODE_LONG_RANGE_MODE     0x80
#define MODE_SLEEP               0x00
#define MODE_STDBY               0x01
#define MODE_TX                  0x03
#define MODE_RX_CONTINUOUS       0x05
#define MODE_RX_SINGLE           0x06

// PA config
#define PA_BOOST                 0x80

// IRQ masks
#define IRQ_TX_DONE_MASK           0x08
#define IRQ_PAYLOAD_CRC_ERROR_MASK 0x20
#define IRQ_RX_DONE_MASK           0x40

#define RF_MID_BAND_THRESHOLD    525E6
#define RSSI_OFFSET_HF_PORT      157
#define RSSI_OFFSET_LF_PORT      164

#define MAX_PKT_LENGTH           255



LoRaClass* loraPtr; // Global pointer to the LoRaClass object


void LoRa_init(LoRaClass *lora) {

    lora->_spi = SPI_PORT;
    lora->_ss = LORA_DEFAULT_SS_PIN;
    lora->_reset = LORA_DEFAULT_RESET_PIN;
    lora->_dio0 = LORA_DEFAULT_DIO0_PIN;
    lora->_frequency = 0;
    lora->_packetIndex = 0;
    lora->_implicitHeaderMode = 0;
    lora->_onReceive = NULL;
    lora->_onCadDone = NULL;
    lora->_onTxDone = NULL;
    loraPtr = lora;
}

// Begin function to initialize LoRa with frequency
int LoRa_begin(LoRaClass* lora, long frequency) {
    gpio_init(lora->_ss);
    gpio_set_dir(lora->_ss, GPIO_OUT);
    gpio_put(lora->_ss, 1);

    if (lora->_reset != -1) {
        gpio_init(lora->_reset);
        gpio_set_dir(lora->_reset, GPIO_OUT);
        gpio_put(lora->_reset, 0);
        sleep_ms(10);
        gpio_put(lora->_reset, 1);
        sleep_ms(10);
    }

    // Start SPI
    spi_init(SPI_PORT, 1000000);
    gpio_set_function(PIN_MISO, GPIO_FUNC_SPI);
    gpio_set_function(PIN_SCK, GPIO_FUNC_SPI);
    gpio_set_function(PIN_MOSI, GPIO_FUNC_SPI);

    // bi_decl(bi_3pins_with_func(PIN_MISO, PIN_MOSI, PIN_SCK, GPIO_FUNC_SPI));

    gpio_init(PIN_CS);
    gpio_set_dir(PIN_CS, GPIO_OUT);
    gpio_put(PIN_CS, 1);

    // bi_decl(bi_1pin_with_name(PIN_CS, "SPI CS"));

    // Check version
    uint8_t version = LoRa_readRegister(lora, REG_VERSION);
    if (version != 0x12) {
        printf("VERSION iN Check: 0x%x\n", version);
        return 0;
    }

    // Put in sleep mode
    LoRa_sleep(lora);

    // Set frequency
    LoRa_setFrequency(lora, frequency);
    
    // Set base addresses
    LoRa_writeRegister(lora, REG_FIFO_TX_BASE_ADDR, 0);
    LoRa_writeRegister(lora, REG_FIFO_RX_BASE_ADDR, 0);

    // Set LNA boost
    LoRa_writeRegister(lora, REG_LNA, LoRa_readRegister(lora, REG_LNA) | 0x03);

    // Set auto AGC
    LoRa_writeRegister(lora, REG_MODEM_CONFIG_3, 0x04);

    // Set output power to 17 dBm
    LoRa_setTxPower(lora, 17, PA_OUTPUT_PA_BOOST_PIN);

    // Put in standby mode
    LoRa_idle(lora);

    return 1;
}

// End function to stop LoRa communication
void LoRa_end(LoRaClass* lora) {
    LoRa_sleep(lora);
    spi_deinit(SPI_PORT);
}



// ---------------------------------------------------------------------------



int LoRa_beginPacket(LoRaClass* lora, int implicitHeader){
  if (LoRa_isTransmitting(lora)) {
    return 0;
  }

  // put in standby mode
  LoRa_idle(lora);

  if (implicitHeader) {
    LoRa_implicitHeaderMode(lora);
  } else {
    LoRa_explicitHeaderMode(lora);
  }

  // reset FIFO address and paload length
  LoRa_writeRegister(lora, REG_FIFO_ADDR_PTR, 0);
  LoRa_writeRegister(lora, REG_PAYLOAD_LENGTH, 0);

  return 1;
}


int LoRa_endPacket(LoRaClass *lora, bool async) {
    if (async && lora->_onTxDone) {
        LoRa_writeRegister(lora, REG_DIO_MAPPING_1, 0x40); // DIO0 => TXDONE
    }

    // put in TX mode
    LoRa_writeRegister(lora, REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_TX);


    if (!async) {
        // wait for TX done
        while ((LoRa_readRegister(lora, REG_IRQ_FLAGS) & IRQ_TX_DONE_MASK) == 0) {
            printf("IRQ Flags: 0x%02X\n", LoRa_readRegister(lora, REG_IRQ_FLAGS));
            sleep_ms(1);
        }
        // clear IRQ's
        LoRa_writeRegister(lora, REG_IRQ_FLAGS, IRQ_TX_DONE_MASK);
    }

    return 1;
}




bool LoRa_isTransmitting(LoRaClass *lora) {
    if ((LoRa_readRegister(lora, REG_OP_MODE) & MODE_TX) == MODE_TX) {
        return true;
    }

    if (LoRa_readRegister(lora, REG_IRQ_FLAGS) & IRQ_TX_DONE_MASK) {
        // clear IRQ's
        LoRa_writeRegister(lora, REG_IRQ_FLAGS, IRQ_TX_DONE_MASK);
    }

    return false;
}



int LoRa_parsePacket(LoRaClass *lora, int size) {
    int packetLength = 0;

    // Read IRQ flags
    int irqFlags = LoRa_readRegister(lora, REG_IRQ_FLAGS);

    if (size > 0) {
        // Switch to implicit header mode
        LoRa_implicitHeaderMode(lora);
        // Set the payload length
        LoRa_writeRegister(lora, REG_PAYLOAD_LENGTH, size & 0xff);
    } else {
        // Switch to explicit header mode
        LoRa_explicitHeaderMode(lora);
    }

    // Clear IRQs
    LoRa_writeRegister(lora, REG_IRQ_FLAGS, irqFlags);

    if ((irqFlags & IRQ_RX_DONE_MASK) && (irqFlags & IRQ_PAYLOAD_CRC_ERROR_MASK) == 0) {
        // Packet received and no CRC error
        lora->_packetIndex = 0;

        // Read the packet length
        if (lora->_implicitHeaderMode) {
            packetLength = LoRa_readRegister(lora, REG_PAYLOAD_LENGTH);
        } else {
            packetLength = LoRa_readRegister(lora, REG_RX_NB_BYTES);
        }

        // Set FIFO address to current RX address
        LoRa_writeRegister(lora, REG_FIFO_ADDR_PTR, LoRa_readRegister(lora, REG_FIFO_RX_CURRENT_ADDR));

        // Set the module in standby mode
        LoRa_idle(lora);
    } else if (LoRa_readRegister(lora, REG_OP_MODE) != (MODE_LONG_RANGE_MODE | MODE_RX_SINGLE)) {
        // If not currently in RX mode

        // Reset FIFO address
        LoRa_writeRegister(lora, REG_FIFO_ADDR_PTR, 0);

        // Switch to single RX mode
        LoRa_writeRegister(lora, REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_RX_SINGLE);
    }

    return packetLength;
}



int LoRa_packetRssi(LoRaClass *lora) {
  return (LoRa_readRegister(lora, REG_PKT_RSSI_VALUE) - (lora->_frequency < RF_MID_BAND_THRESHOLD ? RSSI_OFFSET_LF_PORT : RSSI_OFFSET_HF_PORT));
}

float LoRa_packetSnr(LoRaClass *lora) {
  return ((int8_t)LoRa_readRegister(lora, REG_PKT_SNR_VALUE)) * 0.25;
}


long LoRa_packetFrequencyError(LoRaClass *lora) {
    int32_t freqError = 0;

    // Read frequency error MSB and apply mask
    freqError = (int32_t)(LoRa_readRegister(lora, REG_FREQ_ERROR_MSB) & 0x111);
    freqError <<= 8L;

    // Read frequency error MID
    freqError += (int32_t)(LoRa_readRegister(lora, REG_FREQ_ERROR_MID));
    freqError <<= 8L;

    // Read frequency error LSB
    freqError += (int32_t)(LoRa_readRegister(lora, REG_FREQ_ERROR_LSB));

    // Check if the sign bit is set
    if (LoRa_readRegister(lora, REG_FREQ_ERROR_MSB) & 0x1000) {
        freqError -= 524288; // Adjust for the sign bit (2^19)
    }

    // Calculate frequency error
    const float fXtal = 32E6; // Crystal oscillator frequency (32 MHz)
    const float fError = ((float)freqError * (1L << 24)) / fXtal * (LoRa_getSignalBandwidth(lora) / 500000.0f);

    // Return the frequency error as a long
    return (long)fError;
}


int LoRa_rssi(LoRaClass *lora) {
  return (LoRa_readRegister(lora, REG_RSSI_VALUE) - (lora->_frequency < RF_MID_BAND_THRESHOLD ? RSSI_OFFSET_LF_PORT : RSSI_OFFSET_HF_PORT));
}


size_t LoRa_write_byte(LoRaClass *lora, uint8_t byte) {
    return LoRa_write_buffer(lora, &byte, sizeof(byte));
}

// Write a buffer of bytes to the LoRa module
size_t LoRa_write_buffer(LoRaClass *lora, const uint8_t *buffer, size_t size) {
    int currentLength = LoRa_readRegister(lora, REG_PAYLOAD_LENGTH);

    // Check if the size exceeds the maximum packet length
    if ((currentLength + size) > MAX_PKT_LENGTH) {
        size = MAX_PKT_LENGTH - currentLength;
    }

    // Write each byte to the FIFO register
    for (size_t i = 0; i < size; i++) {
        LoRa_writeRegister(lora, REG_FIFO, buffer[i]);
    }

    // Update the payload length in the register
    LoRa_writeRegister(lora, REG_PAYLOAD_LENGTH, currentLength + size);

    return size;
}



// Check how many bytes are available to read from the LoRa module
int LoRa_available(LoRaClass *lora) {
    return (LoRa_readRegister(lora, REG_RX_NB_BYTES) - lora->_packetIndex);
}



int LoRa_read(LoRaClass *lora) {
  if (!LoRa_available(lora)) {
    return -1;
  }

  lora->_packetIndex++;

  return LoRa_readRegister(lora, REG_FIFO);
}



int LoRa_peek(LoRaClass *lora) {
    if (!LoRa_available(lora)) {
        return -1;  // No data available to read
    }

    // Store the current FIFO address
    int currentAddress = LoRa_readRegister(lora, REG_FIFO_ADDR_PTR);

    // Read a byte from the FIFO
    uint8_t b = LoRa_readRegister(lora, REG_FIFO);

    // Restore the FIFO address
    LoRa_writeRegister(lora, REG_FIFO_ADDR_PTR, currentAddress);

    return b;
}

// Flush function does nothing (empty implementation)
void LoRa_flush(LoRaClass *lora) {
    // No action required for this flush implementation
}


void LoRa_onReceive(LoRaClass *lora, void (*callback)(int)) {
    lora->_onReceive = callback;

    if (callback) {
        // Enable the GPIO interrupt for DIO0 pin on rising edge, with the callback to handle it
        gpio_set_irq_enabled_with_callback(lora->_dio0, GPIO_IRQ_EDGE_RISE, true, LoRa_onDio0Rise);
    } else {
        // Disable the GPIO interrupt if no callback is provided
        gpio_set_irq_enabled(lora->_dio0, GPIO_IRQ_EDGE_RISE, false);
    }
}



void LoRa_onCadDone(LoRaClass *lora, void (*callback)(bool)) {
    lora->_onCadDone = callback;

    if (callback) {
        // Enable the GPIO interrupt for DIO0 pin on rising edge, with the callback to handle it
        gpio_set_irq_enabled_with_callback(lora->_dio0, GPIO_IRQ_EDGE_RISE, true, LoRa_onDio0Rise);
    } else {
        // Disable the GPIO interrupt if no callback is provided
        gpio_set_irq_enabled(lora->_dio0, GPIO_IRQ_EDGE_RISE, false);
    }
}


void LoRa_onTxDone(LoRaClass *lora, void (*callback)()) {
    lora->_onTxDone = callback;

    if (callback) {
        // Enable the GPIO interrupt for DIO0 pin on rising edge, with the callback to handle it
        gpio_set_irq_enabled_with_callback(lora->_dio0, GPIO_IRQ_EDGE_RISE, true, LoRa_onDio0Rise);
    } else {
        // Disable the GPIO interrupt if no callback is provided
        gpio_set_irq_enabled(lora->_dio0, GPIO_IRQ_EDGE_RISE, false);
    }
}



// Function to receive data
void LoRa_receive(LoRaClass *lora, int size) 
{
    // Map DIO0 to RXDONE
    LoRa_writeRegister(lora, REG_DIO_MAPPING_1, 0x00);

    if (size > 0) {
        LoRa_implicitHeaderMode(lora); // Call with the lora object
        LoRa_writeRegister(lora, REG_PAYLOAD_LENGTH, size & 0xff);
    } else {
        LoRa_explicitHeaderMode(lora); // Call with the lora object
    }

    // Set the device to continuous receive mode
    LoRa_writeRegister(lora, REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_RX_CONTINUOUS);
}

// Function for channel activity detection
void LoRa_channelActivityDetection(LoRaClass *lora) 
{
    // Map DIO0 to CADDONE
    LoRa_writeRegister(lora, REG_DIO_MAPPING_1, 0x80);
    
    // Set the device to CAD mode
    LoRa_writeRegister(lora, REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_CAD);
}


// Idle function to put LoRa in standby mode
void LoRa_idle(LoRaClass* lora) {
    LoRa_writeRegister(lora, REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_STDBY);
}


// Sleep function to put LoRa in sleep mode
void LoRa_sleep(LoRaClass* lora) {
    LoRa_writeRegister(lora, REG_OP_MODE, MODE_LONG_RANGE_MODE | MODE_SLEEP);
}




void LoRa_setTxPower(LoRaClass *lora, int level, int outputPin) 
{
    if (PA_OUTPUT_RFO_PIN == outputPin) {
        // RFO
        if (level < 0) {
            level = 0;
        } else if (level > 14) {
            level = 14;
        }

        LoRa_writeRegister(lora, REG_PA_CONFIG, 0x70 | level);
    } else {
        // PA BOOST
        if (level > 17) {
            if (level > 20) {
                level = 20;
            }

            // Subtract 3 from level, so 18 - 20 maps to 15 - 17
            level -= 3;

            // High Power +20 dBm Operation
            LoRa_writeRegister(lora, REG_PA_DAC, 0x87);
            LoRa_setOCP(lora, 140);
        } else {
            if (level < 2) {
                level = 2;
            }
            // Default value PA_HF/LF or +17dBm
            LoRa_writeRegister(lora, REG_PA_DAC, 0x84);
            LoRa_setOCP(lora, 100);
        }

        LoRa_writeRegister(lora, REG_PA_CONFIG, PA_BOOST | (level - 2));
    }
}



void LoRa_setFrequency(LoRaClass *lora, long frequency) 
{
    lora->_frequency = frequency;

    uint64_t frf = ((uint64_t)frequency << 19) / 32000000;

    LoRa_writeRegister(lora, REG_FRF_MSB, (uint8_t)(frf >> 16));
    LoRa_writeRegister(lora, REG_FRF_MID, (uint8_t)(frf >> 8));
    LoRa_writeRegister(lora, REG_FRF_LSB, (uint8_t)(frf >> 0));
}



int LoRa_getSpreadingFactor(LoRaClass *lora) 
{
    return LoRa_readRegister(lora, REG_MODEM_CONFIG_2) >> 4;
}


void LoRa_setSpreadingFactor(LoRaClass *lora, int sf) 
{
    if (sf < 6) {
        sf = 6;
    } else if (sf > 12) {
        sf = 12;
    }

    if (sf == 6) {
        LoRa_writeRegister(lora, REG_DETECTION_OPTIMIZE, 0xc5);
        LoRa_writeRegister(lora, REG_DETECTION_THRESHOLD, 0x0c);
    } else {
        LoRa_writeRegister(lora, REG_DETECTION_OPTIMIZE, 0xc3);
        LoRa_writeRegister(lora, REG_DETECTION_THRESHOLD, 0x0a);
    }

    LoRa_writeRegister(lora, REG_MODEM_CONFIG_2, (LoRa_readRegister(lora, REG_MODEM_CONFIG_2) & 0x0f) | ((sf << 4) & 0xf0));
    LoRa_setLdoFlag(lora);
}





long LoRa_getSignalBandwidth(LoRaClass *lora) 
{
    uint8_t bw = (LoRa_readRegister(lora, REG_MODEM_CONFIG_1) >> 4);

    switch (bw) {
    case 0: return 7800;    // 7.8 kHz
    case 1: return 10400;   // 10.4 kHz
    case 2: return 15600;   // 15.6 kHz
    case 3: return 20800;   // 20.8 kHz
    case 4: return 31250;   // 31.25 kHz
    case 5: return 41700;   // 41.7 kHz
    case 6: return 62500;   // 62.5 kHz
    case 7: return 125000;  // 125 kHz
    case 8: return 250000;  // 250 kHz
    case 9: return 500000;  // 500 kHz
    }

    return -1;
}


void LoRa_setSignalBandwidth(LoRaClass *lora, long sbw) 
{
    int bw;

    if (sbw <= 7800) {
        bw = 0;     // 7.8 kHz
    } else if (sbw <= 10400) {
        bw = 1;     // 10.4 kHz
    } else if (sbw <= 15600) {
        bw = 2;     // 15.6 kHz
    } else if (sbw <= 20800) {
        bw = 3;     // 20.8 kHz
    } else if (sbw <= 31250) {
        bw = 4;     // 31.25 kHz
    } else if (sbw <= 41700) {
        bw = 5;     // 41.7 kHz
    } else if (sbw <= 62500) {
        bw = 6;     // 62.5 kHz
    } else if (sbw <= 125000) {
        bw = 7;     // 125 kHz
    } else if (sbw <= 250000) {
        bw = 8;     // 250 kHz
    } else {
        bw = 9;     // 500 kHz
    }

    LoRa_writeRegister(lora, REG_MODEM_CONFIG_1, (LoRa_readRegister(lora, REG_MODEM_CONFIG_1) & 0x0f) | (bw << 4));
    LoRa_setLdoFlag(lora);
}



void LoRa_setLdoFlag(LoRaClass *lora) 
{
    long symbolDuration = 1000 / (LoRa_getSignalBandwidth(lora) / (1L << LoRa_getSpreadingFactor(lora)));

    bool ldoOn = symbolDuration > 16;

    uint8_t config3 = LoRa_readRegister(lora, REG_MODEM_CONFIG_3);

    config3 = ldoOn ? config3 | (1 << 3) : config3 & ~(1 << 3);

    LoRa_writeRegister(lora, REG_MODEM_CONFIG_3, config3);
}


void LoRa_setCodingRate4(LoRaClass *lora, int denominator) 
{
    if (denominator < 5) {
        denominator = 5;
    } else if (denominator > 8) {
        denominator = 8;
    }

    int cr = denominator - 4;

    LoRa_writeRegister(lora, REG_MODEM_CONFIG_1, (LoRa_readRegister(lora, REG_MODEM_CONFIG_1) & 0xf1) | (cr << 1));
}


void LoRa_setPreambleLength(LoRaClass *lora, long length) 
{
    LoRa_writeRegister(lora, REG_PREAMBLE_MSB, (uint8_t)(length >> 8));
    LoRa_writeRegister(lora, REG_PREAMBLE_LSB, (uint8_t)(length >> 0));
}

void LoRa_setSyncWord(LoRaClass *lora, int sw) 
{ 
    LoRa_writeRegister(lora, REG_SYNC_WORD, sw); 
}


void LoRa_enableCrc(LoRaClass *lora) 
{
    LoRa_writeRegister(lora, REG_MODEM_CONFIG_2, LoRa_readRegister(lora, REG_MODEM_CONFIG_2) | 0x04);
}

void LoRa_disableCrc(LoRaClass *lora) 
{
    LoRa_writeRegister(lora, REG_MODEM_CONFIG_2, LoRa_readRegister(lora, REG_MODEM_CONFIG_2) & 0xfb);
}

void LoRa_enableInvertIQ(LoRaClass *lora) 
{
    LoRa_writeRegister(lora, REG_INVERTIQ,  0x66);
    LoRa_writeRegister(lora, REG_INVERTIQ2, 0x19);
}

void LoRa_disableInvertIQ(LoRaClass *lora) 
{
    LoRa_writeRegister(lora, REG_INVERTIQ,  0x27);
    LoRa_writeRegister(lora, REG_INVERTIQ2, 0x1d);
}

void LoRa_setOCP(LoRaClass *lora, uint8_t mA) 
{
    uint8_t ocpTrim = 27;

    if (mA <= 120) {
        ocpTrim = (mA - 45) / 5;
    } else if (mA <= 240) {
        ocpTrim = (mA + 30) / 10;
    }

    LoRa_writeRegister(lora, REG_OCP, 0x20 | (0x1F & ocpTrim));
}





void LoRa_setGain(LoRaClass *lora, uint8_t gain) 
{
    // check allowed range
    if (gain > 6) {
        gain = 6;
    }

    // set to standby
    LoRa_idle(lora);

    // set gain
    if (gain == 0) {
        // if gain = 0, enable AGC
        LoRa_writeRegister(lora, REG_MODEM_CONFIG_3, 0x04);
    } else {
        // disable AGC
        LoRa_writeRegister(lora, REG_MODEM_CONFIG_3, 0x00);

        // clear Gain and set LNA boost
        LoRa_writeRegister(lora, REG_LNA, 0x03);

        // set gain
        LoRa_writeRegister(lora, REG_LNA, LoRa_readRegister(lora, REG_LNA) | (gain << 5));
    }
}

uint8_t LoRa_random(LoRaClass *lora) 
{ 
    return LoRa_readRegister(lora, REG_RSSI_WIDEBAND); 
}

void LoRa_setPins(LoRaClass *lora, int ss, int reset, int dio0) 
{
    lora->_ss = ss;
    lora->_reset = reset;
    lora->_dio0 = dio0;
}



void LoRa_setSPI(LoRaClass *lora, spi_inst_t *spi) 
{ 
    lora->_spi = spi; 
}

void LoRa_setSPIFrequency(LoRaClass *lora, uint32_t frequency)
{
    spi_set_baudrate(SPI_PORT, frequency);
}

void LoRa_dumpRegisters(LoRaClass *lora) 
{
    for (int i = 0; i < 128; i++) {
        printf("0x%x: 0x%x\n", i, LoRa_readRegister(lora, i));
    }
}

void LoRa_explicitHeaderMode(LoRaClass *lora) 
{
    lora->_implicitHeaderMode = 0;
    LoRa_writeRegister(lora, REG_MODEM_CONFIG_1, LoRa_readRegister(lora, REG_MODEM_CONFIG_1) & 0xfe);
}

void LoRa_implicitHeaderMode(LoRaClass *lora) 
{
    lora->_implicitHeaderMode = 1;
    LoRa_writeRegister(lora, REG_MODEM_CONFIG_1, LoRa_readRegister(lora, REG_MODEM_CONFIG_1) | 0x01);
}







void LoRa_handleDio0Rise(LoRaClass *lora) 
{
    int irqFlags = LoRa_readRegister(lora, REG_IRQ_FLAGS);

    // clear IRQs
    LoRa_writeRegister(lora, REG_IRQ_FLAGS, irqFlags);
    LoRa_writeRegister(lora, REG_IRQ_FLAGS, irqFlags);

    if ((irqFlags & IRQ_CAD_DONE_MASK) != 0) {
        if (lora->_onCadDone) {
            lora->_onCadDone((irqFlags & IRQ_CAD_DETECTED_MASK) != 0);
        }
    } else if ((irqFlags & IRQ_PAYLOAD_CRC_ERROR_MASK) == 0) {
        if ((irqFlags & IRQ_RX_DONE_MASK) != 0) {
            // received a packet
            lora->_packetIndex = 0;

            // read packet length
            int packetLength = lora->_implicitHeaderMode ? 
                               LoRa_readRegister(lora, REG_PAYLOAD_LENGTH) : 
                               LoRa_readRegister(lora, REG_RX_NB_BYTES);

            // set FIFO address to current RX address
            LoRa_writeRegister(lora, REG_FIFO_ADDR_PTR, LoRa_readRegister(lora, REG_FIFO_RX_CURRENT_ADDR));

            if (lora->_onReceive) {
                lora->_onReceive(packetLength);
            }
        } else if ((irqFlags & IRQ_TX_DONE_MASK) != 0) {
            if (lora->_onTxDone) {
                lora->_onTxDone();
            }
        }
    }
}




uint8_t LoRa_readRegister(LoRaClass *lora, uint8_t address) 
{
    return LoRa_singleTransfer(lora, address & 0x7f, 0x00);
}

void LoRa_writeRegister(LoRaClass *lora, uint8_t address, uint8_t value) 
{
    LoRa_singleTransfer(lora, address | 0x80, value);
}

uint8_t LoRa_singleTransfer(LoRaClass *lora, uint8_t address, uint8_t value) 
{
    uint8_t response;

    gpio_put(lora->_ss, 0);

    spi_write_blocking(SPI_PORT, &address, 1);
    spi_write_read_blocking(SPI_PORT, &value, &response, 1);

    // printf("")

    gpio_put(lora->_ss, 1);

    return response;
}

void LoRa_onDio0Rise(uint gpio, uint32_t events) 
{
    printf("DIO0 Interrupt Triggered\n");
    gpio_acknowledge_irq(gpio, events);
    LoRa_handleDio0Rise(loraPtr);
}















#define TEST_SPI_PORT spi0
#define TEST_CS_PIN 17
#define TEST_MOSI_PIN 19
#define TEST_MISO_PIN 16
#define TEST_SCK_PIN 18



// Function to manually read the LoRa version register
uint8_t test_version() {


    uint8_t address = 0x42 & 0x7F;


    // uint8_t test_data[] = {0x11, 031, 0x12, 0x91};

    uint8_t version = 0;
    // uint8_t address = TEST_REG_VERSION;

    // Begin SPI transaction (pull CS low)
    gpio_put(TEST_CS_PIN, 0);

    // Send the address with the read bit (MSB is 0)    
    spi_write_blocking(TEST_SPI_PORT, &address, 1);

    // sleep_ms(100);

    // Read the register value (this is the version number)
    spi_read_blocking(TEST_SPI_PORT, 0, &version, 1);


    // End SPI transaction (pull CS high)
    gpio_put(TEST_CS_PIN, 1);
    printf("testing version: %d\n", version);

    return version;


}

int test_setup() {


    // Initialize SPI, GPIO, etc.
    spi_init(TEST_SPI_PORT, 12500);  // 1 MHz SPI clock

    spi_set_format(TEST_SPI_PORT, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST); // Mode 0



    gpio_set_function(TEST_MISO_PIN, GPIO_FUNC_SPI); 
    gpio_set_function(TEST_MOSI_PIN, GPIO_FUNC_SPI);  
    gpio_set_function(TEST_SCK_PIN, GPIO_FUNC_SPI); 



    gpio_init(TEST_CS_PIN);
    gpio_set_dir(TEST_CS_PIN, GPIO_OUT);
    gpio_put(TEST_CS_PIN, 1);  // Deselect flash initially


    // bi_decl(bi_3pins_with_func(16, 19, 18, GPIO_FUNC_SPI));



    // Sleep for some time to allow the LoRa module to initialize
    sleep_ms(100);
    printf("Done setup!");


    return 0;
}
 