#ifndef SX127X_H
#define SX127X_H

#include <stdint.h>
#include <stdbool.h>
#include "hardware/spi.h"

// Hardware layer for the Semtech SX1276/77/78/79 (RFM95/96/98) in LoRa
// mode. Deliberately stateless beyond remembering the last config it
// applied: no ISRs, no callbacks, no printing, no retry policy. Every
// call is a short, bounded set of SPI transactions - the only blocking
// waits are the reset pulse in sx127x_reset() and the 1ms oscillator
// start-up when leaving sleep - so it's safe to call from a main loop
// that must never stall. Deciding *when* to transmit, what a timeout
// means, and how to recover all belongs to radio.c, not here.
//
// Interrupt status is polled (sx127x_get_irq_flags) rather than driven
// by a GPIO ISR. DIO0/DIO1 are still mapped and exposed through
// sx127x_dio_pending() as a cheap "something might have happened" hint
// that avoids an SPI read, but the IRQ flags register stays the single
// source of truth - a broken DIO trace just costs latency, not function.
//
// Not thread-safe: every function for a given device must be called from
// one core only.

#define SX127X_MAX_PAYLOAD 255

// Only the bandwidths that are actually useful for this application are
// supported. Anything narrower than 62.5kHz needs the TX/RX frequency
// shifting from errata 2.3 and is far more sensitive to crystal drift
// than an un-TCXO'd module tolerates - not worth the risk.
typedef enum {
    SX127X_BW_62_5_KHZ = 6,
    SX127X_BW_125_KHZ  = 7,
    SX127X_BW_250_KHZ  = 8,
    SX127X_BW_500_KHZ  = 9,
} sx127x_bw_t;

typedef struct {
    uint32_t    frequency_hz;      // 137..1020 MHz (module's matching network decides what's actually usable)
    uint8_t     spreading_factor;  // 7..12 (SF6 needs implicit header mode - not supported)
    sx127x_bw_t bandwidth;
    uint8_t     coding_rate_denom; // 5..8 -> 4/5..4/8
    uint16_t    preamble_len;      // 6..65535 symbols (the modem adds 4.25 on top)
    uint8_t     sync_word;
    int8_t      tx_power_dbm;      // 2..20 on PA_BOOST. Above 17 the datasheet limits the PA to 1% duty cycle.
    bool        crc_on;            // payload CRC-16 - should always be on
} sx127x_config_t;

typedef struct {
    spi_inst_t *spi;
    uint32_t    spi_baud;          // SX127x max is 10MHz
    uint        pin_miso;
    uint        pin_mosi;
    uint        pin_sck;
    uint        pin_cs;
    uint        pin_reset;
    uint        pin_dio0;
    uint        pin_dio1;
} sx127x_pins_t;

typedef struct {
    sx127x_pins_t   pins;
    sx127x_config_t config;        // last successfully applied config
    bool            configured;    // true once sx127x_configure() has fully succeeded
} sx127x_t;

typedef enum {
    SX127X_OK = 0,
    SX127X_ERR_BAD_PARAM,          // config/argument out of range - nothing was written
    SX127X_ERR_NOT_FOUND,          // version register didn't read 0x12 - chip absent, unpowered, or SPI miswired
    SX127X_ERR_MODE,               // chip refused to enter LoRa mode
    SX127X_ERR_VERIFY,             // a register didn't read back what was written
    SX127X_ERR_NOT_CONFIGURED,     // operation needs a successful sx127x_configure() first
} sx127x_status_t;

typedef enum {
    SX127X_MODE_SLEEP     = 0x00,
    SX127X_MODE_STANDBY   = 0x01,
    SX127X_MODE_FSTX      = 0x02,
    SX127X_MODE_TX        = 0x03,
    SX127X_MODE_FSRX      = 0x04,
    SX127X_MODE_RX_CONT   = 0x05,
    SX127X_MODE_RX_SINGLE = 0x06,
    SX127X_MODE_CAD       = 0x07,
} sx127x_mode_t;

// RegIrqFlags bits - write-1-to-clear.
#define SX127X_IRQ_CAD_DETECTED   0x01
#define SX127X_IRQ_FHSS_CHANGE    0x02
#define SX127X_IRQ_CAD_DONE       0x04
#define SX127X_IRQ_TX_DONE        0x08
#define SX127X_IRQ_VALID_HEADER   0x10
#define SX127X_IRQ_CRC_ERROR      0x20
#define SX127X_IRQ_RX_DONE        0x40
#define SX127X_IRQ_RX_TIMEOUT     0x80
#define SX127X_IRQ_ALL            0xFF

typedef struct {
    uint8_t length;
    int16_t rssi_dbm;              // packet RSSI, corrected per the datasheet incl. the SNR<0 case
    int8_t  snr_q4;                // packet SNR in 0.25dB steps (divide by 4 for dB)
    int32_t freq_error_hz;         // modem's estimate of the carrier offset, datasheet sign convention
    bool    crc_present;           // the packet's own header said it carries a payload CRC
} sx127x_rx_info_t;

// Sets up SPI + GPIO only - doesn't talk to the chip. Call once before
// anything else. The reset pin is left released (high-impedance) so the
// chip's own pull-up holds it out of reset.
void sx127x_hw_init(sx127x_t *dev, const sx127x_pins_t *pins);

// Blocking hardware reset (~6ms): NRESET low for 1ms, then released, then
// the datasheet's 5ms before the chip may be accessed. Clears `configured`.
void sx127x_reset(sx127x_t *dev);

// Non-blocking halves of sx127x_reset() for callers that can't afford to
// stall - hold assert for >= SX127X_RESET_PULSE_US, and wait
// >= SX127X_RESET_SETTLE_US after release before talking to the chip.
#define SX127X_RESET_PULSE_US   1000
#define SX127X_RESET_SETTLE_US  6000
void sx127x_reset_assert(sx127x_t *dev);
void sx127x_reset_release(sx127x_t *dev);

// Reads the silicon version register. SX1276/77/78/79 all report 0x12.
// SX127X_OK if it matches, SX127X_ERR_NOT_FOUND otherwise. `version_out`
// (optional) receives the raw value either way.
sx127x_status_t sx127x_probe(sx127x_t *dev, uint8_t *version_out);

// Validates `cfg`, switches the chip to LoRa mode (from sleep, the only
// state that allows it), writes the complete modem/PA/frequency config
// including the SX1276 errata 2.1/2.3 register fixes, reads every written
// register back, and leaves the chip in standby. On any failure the chip
// is left in sleep and `configured` is false.
sx127x_status_t sx127x_configure(sx127x_t *dev, const sx127x_config_t *cfg);

// Range checks only - no SPI traffic. Same rules sx127x_configure applies.
bool sx127x_config_is_valid(const sx127x_config_t *cfg);

// Re-reads the config registers and the LoRa-mode bit and compares them
// against the last applied config. Catches a chip that was silently reset
// (brown-out/ESD drops it back to FSK defaults) or a corrupted SPI bus.
// Safe in any mode. Note it does not check the current operating mode -
// the caller knows which mode it expects, use sx127x_get_mode() for that.
sx127x_status_t sx127x_verify_config(sx127x_t *dev);

// Changes only the PA setting, leaving everything else as configured.
// Chip must be in sleep or standby. Updates the stored config on success.
sx127x_status_t sx127x_set_tx_power(sx127x_t *dev, int8_t dbm);

void          sx127x_set_mode(sx127x_t *dev, sx127x_mode_t mode);
sx127x_mode_t sx127x_get_mode(sx127x_t *dev);
bool          sx127x_is_lora_mode(sx127x_t *dev);

// Loads `len` bytes into the FIFO and starts a transmission. Returns
// immediately - completion is SX127X_IRQ_TX_DONE, after which the chip
// drops back to standby on its own. 1..255 bytes.
sx127x_status_t sx127x_transmit_start(sx127x_t *dev, const uint8_t *data, uint8_t len);

// Continuous RX: stays receiving after each packet until told otherwise.
// Each packet raises SX127X_IRQ_RX_DONE (plus CRC_ERROR if it failed).
sx127x_status_t sx127x_receive_continuous(sx127x_t *dev);

// Single RX: listens for a preamble for `timeout_symbols` (4..1023),
// raising SX127X_IRQ_RX_TIMEOUT if none arrives. A preamble found inside
// the window is received to completion even if that runs past it. Either
// way the chip returns to standby on its own afterwards.
sx127x_status_t sx127x_receive_single(sx127x_t *dev, uint16_t timeout_symbols);

uint8_t sx127x_get_irq_flags(sx127x_t *dev);
void    sx127x_clear_irq_flags(sx127x_t *dev, uint8_t flags);

// Cheap pre-check (GPIO reads, no SPI): true if DIO0 or DIO1 is high,
// i.e. one of the IRQs mapped to them (TxDone/RxDone/RxTimeout) is
// probably pending. Never treat false as "nothing happened" - always fall
// back to polling sx127x_get_irq_flags() periodically.
bool sx127x_dio_pending(sx127x_t *dev);

// Copies the most recently received packet out of the FIFO, plus its
// signal metadata. Call after RX_DONE without CRC_ERROR. Returns the
// packet length, truncated to `max_len` if the buffer is smaller.
uint8_t sx127x_read_packet(sx127x_t *dev, uint8_t *buf, uint8_t max_len, sx127x_rx_info_t *info);

// Instantaneous channel RSSI in dBm (only meaningful while in RX).
int16_t sx127x_current_rssi(sx127x_t *dev);

// Exact time on air (datasheet section 4.1.1.7) for an explicit-header
// packet with `payload_len` bytes under `cfg`. Pure calculation.
uint32_t sx127x_time_on_air_us(const sx127x_config_t *cfg, uint8_t payload_len);

// Duration of one LoRa symbol in microseconds under `cfg` (exact for every
// supported SF/BW combination). Pure calculation.
uint32_t sx127x_symbol_time_us(const sx127x_config_t *cfg);

// Bandwidth in Hz for a supported sx127x_bw_t, 0 if unsupported.
uint32_t sx127x_bandwidth_hz(sx127x_bw_t bw);

// Raw register access, for diagnostics only.
uint8_t sx127x_read_register(sx127x_t *dev, uint8_t address);

#endif
