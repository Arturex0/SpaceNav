#include "sx127x.h"

#include "pico/stdlib.h"
#include "hardware/gpio.h"

#include <stddef.h>

// Register map (LoRa mode). Only what this driver actually touches.
#define REG_FIFO                 0x00
#define REG_OP_MODE              0x01
#define REG_FRF_MSB              0x06
#define REG_FRF_MID              0x07
#define REG_FRF_LSB              0x08
#define REG_PA_CONFIG            0x09
#define REG_OCP                  0x0B
#define REG_LNA                  0x0C
#define REG_FIFO_ADDR_PTR        0x0D
#define REG_FIFO_TX_BASE_ADDR    0x0E
#define REG_FIFO_RX_BASE_ADDR    0x0F
#define REG_FIFO_RX_CURRENT_ADDR 0x10
#define REG_IRQ_FLAGS_MASK       0x11
#define REG_IRQ_FLAGS            0x12
#define REG_RX_NB_BYTES          0x13
#define REG_PKT_SNR_VALUE        0x19
#define REG_PKT_RSSI_VALUE       0x1A
#define REG_RSSI_VALUE           0x1B
#define REG_HOP_CHANNEL          0x1C
#define REG_MODEM_CONFIG_1       0x1D
#define REG_MODEM_CONFIG_2       0x1E
#define REG_SYMB_TIMEOUT_LSB     0x1F
#define REG_PREAMBLE_MSB         0x20
#define REG_PREAMBLE_LSB         0x21
#define REG_PAYLOAD_LENGTH       0x22
#define REG_MAX_PAYLOAD_LENGTH   0x23
#define REG_HOP_PERIOD           0x24
#define REG_MODEM_CONFIG_3       0x26
#define REG_FREQ_ERROR_MSB       0x28
#define REG_FREQ_ERROR_MID       0x29
#define REG_FREQ_ERROR_LSB       0x2A
#define REG_IF_FREQ_1            0x2F  // errata 2.3
#define REG_IF_FREQ_2            0x30  // errata 2.3
#define REG_DETECT_OPTIMIZE      0x31
#define REG_HIGH_BW_OPTIMIZE_1   0x36  // errata 2.1
#define REG_DETECTION_THRESHOLD  0x37
#define REG_SYNC_WORD            0x39
#define REG_HIGH_BW_OPTIMIZE_2   0x3A  // errata 2.1
#define REG_DIO_MAPPING_1        0x40
#define REG_VERSION              0x42
#define REG_PA_DAC               0x4D

#define SPI_WRITE_BIT            0x80

#define OP_MODE_LONG_RANGE       0x80
// LowFrequencyModeOn. Its reset value is 1, and Semtech's own reference
// driver (LoRaMac-node) and RadioLib both leave it that way for every
// band - only the mode bits are ever touched - so this keeps it at 1
// too rather than inventing a rule of its own. It only selects which
// bank of internal test registers is visible.
#define OP_MODE_LF_ON            0x08
#define OP_MODE_MODE_MASK        0x07

#define PA_SELECT_BOOST          0x80
#define PA_DAC_NORMAL            0x04  // low 3 bits of RegPaDac: default PA
#define PA_DAC_HIGH_POWER        0x07  // low 3 bits of RegPaDac: +20dBm mode
#define PA_DAC_MASK              0x07  // upper bits are reserved - keep their reset value
#define OCP_ON                   0x20

#define LNA_GAIN_G1              0x20
#define LNA_BOOST_HF_ON          0x03

#define MODEM_CONFIG_3_LDO       0x08
#define MODEM_CONFIG_3_AGC_AUTO  0x04

#define MODEM_CONFIG_2_CRC_ON    0x04
#define MODEM_CONFIG_2_SYMB_MSB_MASK 0x03

#define HOP_CHANNEL_CRC_ON_PAYLOAD 0x40

#define DETECT_OPTIMIZE_SF7_12   0x03
#define DETECT_OPTIMIZE_AUTO_IF  0x80
#define DETECTION_THRESHOLD_SF7_12 0x0A

// DIO0 -> TxDone (01), DIO1 -> RxTimeout (00).
#define DIO_MAPPING_TX           0x40
// DIO0 -> RxDone (00), DIO1 -> RxTimeout (00).
#define DIO_MAPPING_RX           0x00

#define FIFO_TX_BASE             0x00
#define FIFO_RX_BASE             0x00

#define CHIP_VERSION             0x12

#define XTAL_HZ                  32000000ULL
#define MID_BAND_THRESHOLD_HZ    525000000UL // below this the LF RF port / RSSI offset applies
#define RSSI_OFFSET_LF           (-164)
#define RSSI_OFFSET_HF           (-157)

#define FREQ_MIN_HZ              137000000UL
#define FREQ_MAX_HZ              1020000000UL

#define TX_POWER_MIN_DBM         2
#define TX_POWER_MAX_DBM         20
#define TX_POWER_NORMAL_MAX_DBM  17

#define SYMB_TIMEOUT_MIN         4
#define SYMB_TIMEOUT_MAX         1023

// The datasheet mandates LowDataRateOptimize once a symbol lasts longer
// than 16ms - TX and RX must agree on it or nothing decodes.
#define LDO_SYMBOL_THRESHOLD_US  16000

// ---------------------------------------------------------------------------
// SPI primitives

static inline void cs_select(const sx127x_t *dev)   { gpio_put(dev->pins.pin_cs, 0); }
static inline void cs_deselect(const sx127x_t *dev) { gpio_put(dev->pins.pin_cs, 1); }

static uint8_t read_reg(sx127x_t *dev, uint8_t address) {
    uint8_t tx[2] = { (uint8_t)(address & ~SPI_WRITE_BIT), 0x00 };
    uint8_t rx[2] = { 0, 0 };

    cs_select(dev);
    spi_write_read_blocking(dev->pins.spi, tx, rx, 2);
    cs_deselect(dev);

    return rx[1];
}

static void write_reg(sx127x_t *dev, uint8_t address, uint8_t value) {
    uint8_t tx[2] = { (uint8_t)(address | SPI_WRITE_BIT), value };

    cs_select(dev);
    spi_write_blocking(dev->pins.spi, tx, 2);
    cs_deselect(dev);
}

// Burst access - the address auto-increments for normal registers, and
// for REG_FIFO it's the FIFO pointer that advances instead, so a single
// transaction moves a whole packet.
static void write_burst(sx127x_t *dev, uint8_t address, const uint8_t *data, size_t len) {
    uint8_t addr = (uint8_t)(address | SPI_WRITE_BIT);

    cs_select(dev);
    spi_write_blocking(dev->pins.spi, &addr, 1);
    spi_write_blocking(dev->pins.spi, data, len);
    cs_deselect(dev);
}

static void read_burst(sx127x_t *dev, uint8_t address, uint8_t *data, size_t len) {
    uint8_t addr = (uint8_t)(address & ~SPI_WRITE_BIT);

    cs_select(dev);
    spi_write_blocking(dev->pins.spi, &addr, 1);
    spi_read_blocking(dev->pins.spi, 0x00, data, len);
    cs_deselect(dev);
}

// ---------------------------------------------------------------------------
// Pure helpers

uint32_t sx127x_bandwidth_hz(sx127x_bw_t bw) {
    switch (bw) {
        case SX127X_BW_62_5_KHZ: return 62500;
        case SX127X_BW_125_KHZ:  return 125000;
        case SX127X_BW_250_KHZ:  return 250000;
        case SX127X_BW_500_KHZ:  return 500000;
    }
    return 0;
}

bool sx127x_config_is_valid(const sx127x_config_t *cfg) {
    if (cfg == NULL) return false;
    if (cfg->frequency_hz < FREQ_MIN_HZ || cfg->frequency_hz > FREQ_MAX_HZ) return false;
    if (cfg->spreading_factor < 7 || cfg->spreading_factor > 12) return false;
    if (sx127x_bandwidth_hz(cfg->bandwidth) == 0) return false;
    if (cfg->coding_rate_denom < 5 || cfg->coding_rate_denom > 8) return false;
    if (cfg->preamble_len < 6) return false;
    if (cfg->tx_power_dbm < TX_POWER_MIN_DBM || cfg->tx_power_dbm > TX_POWER_MAX_DBM) return false;
    return true;
}

// Exact for every supported combination: 2^SF * 1e6 / BW is always an
// integer for BW in {62.5, 125, 250, 500} kHz.
uint32_t sx127x_symbol_time_us(const sx127x_config_t *cfg) {
    uint32_t bw_hz = sx127x_bandwidth_hz(cfg->bandwidth);
    if (bw_hz == 0) return 0;
    return (uint32_t)(((uint64_t)1000000 << cfg->spreading_factor) / bw_hz);
}

static bool ldo_required(const sx127x_config_t *cfg) {
    return sx127x_symbol_time_us(cfg) > LDO_SYMBOL_THRESHOLD_US;
}

// Semtech SX1276 datasheet, section 4.1.1.7 (explicit header, IH = 0):
//   Tpreamble = (Npreamble + 4.25) * Tsym
//   Npayload  = 8 + max(ceil((8PL - 4SF + 28 + 16CRC) / (4(SF - 2DE))) * (CR + 4), 0)
uint32_t sx127x_time_on_air_us(const sx127x_config_t *cfg, uint8_t payload_len) {
    uint32_t tsym = sx127x_symbol_time_us(cfg);
    if (tsym == 0) return 0;

    int32_t sf  = cfg->spreading_factor;
    int32_t de  = ldo_required(cfg) ? 1 : 0;
    int32_t crc = cfg->crc_on ? 1 : 0;
    int32_t cr  = (int32_t)cfg->coding_rate_denom - 4;

    int32_t numerator   = 8 * (int32_t)payload_len - 4 * sf + 28 + 16 * crc;
    int32_t denominator = 4 * (sf - 2 * de);

    uint64_t payload_symbols = 8;
    if (numerator > 0) {
        payload_symbols += (uint64_t)((numerator + denominator - 1) / denominator) * (uint64_t)(cr + 4);
    }

    // 4.25 symbols = 17/4 - tsym is always a multiple of 4us, so exact.
    uint64_t preamble_us = ((uint64_t)cfg->preamble_len * 4 + 17) * tsym / 4;
    uint64_t total_us = preamble_us + payload_symbols * tsym;

    return total_us > UINT32_MAX ? UINT32_MAX : (uint32_t)total_us;
}

// RegPaConfig / RegPaDac / RegOcp for a given output power on PA_BOOST
// (RFM9x modules only route PA_BOOST to the antenna - RFO is unconnected).
static void pa_register_values(int8_t dbm, uint8_t *pa_config, uint8_t *pa_dac, uint8_t *ocp) {
    if (dbm > TX_POWER_NORMAL_MAX_DBM) {
        // High-power mode: Pout = 5 + OutputPower. Datasheet limits it to
        // 1% duty cycle - fine for bursts, not for continuous telemetry.
        *pa_config = (uint8_t)(PA_SELECT_BOOST | (uint8_t)(dbm - 5));
        *pa_dac    = PA_DAC_HIGH_POWER;
        *ocp       = (uint8_t)(OCP_ON | 17);   // (17 * 10) - 30 = 140mA
    } else {
        // Normal mode: Pout = 2 + OutputPower.
        *pa_config = (uint8_t)(PA_SELECT_BOOST | (uint8_t)(dbm - 2));
        *pa_dac    = PA_DAC_NORMAL;
        *ocp       = (uint8_t)(OCP_ON | 11);   // 45 + (11 * 5) = 100mA
    }
}

static uint8_t modem_config_1_value(const sx127x_config_t *cfg) {
    // Bw[7:4], CodingRate[3:1] (1 = 4/5 ... 4 = 4/8), ImplicitHeaderModeOn[0] = 0
    return (uint8_t)(((uint8_t)cfg->bandwidth << 4) | ((uint8_t)(cfg->coding_rate_denom - 4) << 1));
}

// SymbTimeout MSBs left at 0 - only sx127x_receive_single() sets them.
static uint8_t modem_config_2_value(const sx127x_config_t *cfg) {
    return (uint8_t)((cfg->spreading_factor << 4) | (cfg->crc_on ? MODEM_CONFIG_2_CRC_ON : 0));
}

static uint8_t modem_config_3_value(const sx127x_config_t *cfg) {
    return (uint8_t)(MODEM_CONFIG_3_AGC_AUTO | (ldo_required(cfg) ? MODEM_CONFIG_3_LDO : 0));
}

// ---------------------------------------------------------------------------
// Register image - the single source of truth for "what a configured chip
// looks like". sx127x_configure() writes it, sx127x_verify_config() reads
// it back, so the two can never drift apart.
//
// `mask` selects which bits this driver owns: a full-byte mask is a plain
// write, anything narrower is read-modify-write so reserved bits keep
// their reset values. `verify` is off for registers that aren't
// guaranteed to read back what was written - the errata-only ones and
// the AGC-owned LNA gain.

typedef struct {
    uint8_t reg;
    uint8_t value;
    uint8_t mask;
    bool    verify;
} reg_entry_t;

#define MAX_REG_ENTRIES 32

static int build_register_image(const sx127x_config_t *cfg, reg_entry_t *out) {
    int n = 0;

    uint64_t frf = (((uint64_t)cfg->frequency_hz << 19) + (XTAL_HZ / 2)) / XTAL_HZ;
    uint8_t pa_config, pa_dac, ocp;
    pa_register_values(cfg->tx_power_dbm, &pa_config, &pa_dac, &ocp);
    bool hf = cfg->frequency_hz >= MID_BAND_THRESHOLD_HZ;

    out[n++] = (reg_entry_t){ REG_FRF_MSB,             (uint8_t)(frf >> 16), 0xFF, true };
    out[n++] = (reg_entry_t){ REG_FRF_MID,             (uint8_t)(frf >> 8),  0xFF, true };
    out[n++] = (reg_entry_t){ REG_FRF_LSB,             (uint8_t)(frf >> 0),  0xFF, true };
    out[n++] = (reg_entry_t){ REG_PA_CONFIG,           pa_config,            0xFF, true };
    out[n++] = (reg_entry_t){ REG_PA_DAC,              pa_dac,               PA_DAC_MASK, true };
    out[n++] = (reg_entry_t){ REG_OCP,                 ocp,                  0xFF, true };
    // Not verified: the LNA gain bits are owned by the AGC once AgcAutoOn
    // is set, so the register isn't guaranteed to hold what was written.
    out[n++] = (reg_entry_t){ REG_LNA,                 (uint8_t)(LNA_GAIN_G1 | (hf ? LNA_BOOST_HF_ON : 0)), 0xFF, false };
    out[n++] = (reg_entry_t){ REG_MODEM_CONFIG_1,      modem_config_1_value(cfg), 0xFF, true };
    out[n++] = (reg_entry_t){ REG_MODEM_CONFIG_2,      modem_config_2_value(cfg), (uint8_t)~MODEM_CONFIG_2_SYMB_MSB_MASK, true };
    out[n++] = (reg_entry_t){ REG_MODEM_CONFIG_3,      modem_config_3_value(cfg), 0xFF, true };
    out[n++] = (reg_entry_t){ REG_PREAMBLE_MSB,        (uint8_t)(cfg->preamble_len >> 8), 0xFF, true };
    out[n++] = (reg_entry_t){ REG_PREAMBLE_LSB,        (uint8_t)(cfg->preamble_len >> 0), 0xFF, true };
    out[n++] = (reg_entry_t){ REG_SYNC_WORD,           cfg->sync_word,       0xFF, true };
    out[n++] = (reg_entry_t){ REG_MAX_PAYLOAD_LENGTH,  0xFF,                 0xFF, true };
    out[n++] = (reg_entry_t){ REG_HOP_PERIOD,          0x00,                 0xFF, true };  // no FHSS
    out[n++] = (reg_entry_t){ REG_FIFO_TX_BASE_ADDR,   FIFO_TX_BASE,         0xFF, true };
    out[n++] = (reg_entry_t){ REG_FIFO_RX_BASE_ADDR,   FIFO_RX_BASE,         0xFF, true };
    out[n++] = (reg_entry_t){ REG_IRQ_FLAGS_MASK,      0x00,                 0xFF, true };  // all IRQs unmasked
    out[n++] = (reg_entry_t){ REG_DETECTION_THRESHOLD, DETECTION_THRESHOLD_SF7_12, 0xFF, true };

    // Errata 2.3 ("Receiver spurious reception of a LoRa signal"): below
    // 500kHz, automatic IF off and a fixed IF. 62.5/125/250kHz all use the
    // same values and need no frequency shift. At 500kHz automatic IF
    // stays on and the IF registers are ignored. Bit 7 of RegDetectOptimize
    // is only documented in the errata, so like the other errata registers
    // it's written but not part of the readback check.
    if (cfg->bandwidth == SX127X_BW_500_KHZ) {
        out[n++] = (reg_entry_t){ REG_DETECT_OPTIMIZE, DETECT_OPTIMIZE_AUTO_IF | DETECT_OPTIMIZE_SF7_12, 0x87, false };
    } else {
        out[n++] = (reg_entry_t){ REG_DETECT_OPTIMIZE, DETECT_OPTIMIZE_SF7_12, 0x87, false };
        out[n++] = (reg_entry_t){ REG_IF_FREQ_2,       0x00, 0xFF, false };
        out[n++] = (reg_entry_t){ REG_IF_FREQ_1,       0x40, 0xFF, false };
    }

    // Errata 2.1 ("Sensitivity optimization with a 500kHz bandwidth").
    if (cfg->bandwidth == SX127X_BW_500_KHZ) {
        out[n++] = (reg_entry_t){ REG_HIGH_BW_OPTIMIZE_1, 0x02, 0xFF, false };
        out[n++] = (reg_entry_t){ REG_HIGH_BW_OPTIMIZE_2, hf ? 0x64 : 0x7F, 0xFF, false };
    } else {
        out[n++] = (reg_entry_t){ REG_HIGH_BW_OPTIMIZE_1, 0x03, 0xFF, false };
    }

    return n;
}

static void write_entry(sx127x_t *dev, const reg_entry_t *e) {
    if (e->mask == 0xFF) {
        write_reg(dev, e->reg, e->value);
    } else {
        uint8_t current = read_reg(dev, e->reg);
        write_reg(dev, e->reg, (uint8_t)((current & ~e->mask) | (e->value & e->mask)));
    }
}

static bool entry_matches(sx127x_t *dev, const reg_entry_t *e) {
    return ((read_reg(dev, e->reg) ^ e->value) & e->mask) == 0;
}

// ---------------------------------------------------------------------------
// Public API

void sx127x_hw_init(sx127x_t *dev, const sx127x_pins_t *pins) {
    dev->pins = *pins;
    dev->configured = false;

    spi_init(pins->spi, pins->spi_baud);
    spi_set_format(pins->spi, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST);
    gpio_set_function(pins->pin_miso, GPIO_FUNC_SPI);
    gpio_set_function(pins->pin_mosi, GPIO_FUNC_SPI);
    gpio_set_function(pins->pin_sck,  GPIO_FUNC_SPI);

    gpio_init(pins->pin_cs);
    gpio_put(pins->pin_cs, 1);
    gpio_set_dir(pins->pin_cs, GPIO_OUT);

    // Released = input. The pull-up only reinforces the chip's own; it
    // never fights the chip pulling NRESET low during its power-on reset.
    gpio_init(pins->pin_reset);
    gpio_set_dir(pins->pin_reset, GPIO_IN);
    gpio_pull_up(pins->pin_reset);

    // Pull-downs so an unconnected DIO reads "nothing pending" rather
    // than floating - polling the IRQ register still covers it.
    gpio_init(pins->pin_dio0);
    gpio_set_dir(pins->pin_dio0, GPIO_IN);
    gpio_pull_down(pins->pin_dio0);

    gpio_init(pins->pin_dio1);
    gpio_set_dir(pins->pin_dio1, GPIO_IN);
    gpio_pull_down(pins->pin_dio1);
}

void sx127x_reset_assert(sx127x_t *dev) {
    dev->configured = false;
    // Output level set before direction so the pin never glitches high.
    gpio_put(dev->pins.pin_reset, 0);
    gpio_set_dir(dev->pins.pin_reset, GPIO_OUT);
}

void sx127x_reset_release(sx127x_t *dev) {
    gpio_set_dir(dev->pins.pin_reset, GPIO_IN);
}

void sx127x_reset(sx127x_t *dev) {
    sx127x_reset_assert(dev);
    sleep_us(SX127X_RESET_PULSE_US);
    sx127x_reset_release(dev);
    sleep_us(SX127X_RESET_SETTLE_US);
}

sx127x_status_t sx127x_probe(sx127x_t *dev, uint8_t *version_out) {
    uint8_t version = read_reg(dev, REG_VERSION);
    if (version_out) *version_out = version;
    return version == CHIP_VERSION ? SX127X_OK : SX127X_ERR_NOT_FOUND;
}

sx127x_status_t sx127x_configure(sx127x_t *dev, const sx127x_config_t *cfg) {
    if (!sx127x_config_is_valid(cfg)) {
        return SX127X_ERR_BAD_PARAM;
    }

    dev->configured = false;

    // LongRangeMode can only change while in sleep. First drop to sleep
    // in whichever modem is currently active (keeping bit 7 as it is, so
    // the write isn't ignored for trying to change it outside sleep),
    // then flip to LoRa.
    uint8_t current = read_reg(dev, REG_OP_MODE);
    write_reg(dev, REG_OP_MODE, (uint8_t)((current & OP_MODE_LONG_RANGE) | OP_MODE_LF_ON | SX127X_MODE_SLEEP));
    write_reg(dev, REG_OP_MODE, (uint8_t)(OP_MODE_LONG_RANGE | OP_MODE_LF_ON | SX127X_MODE_SLEEP));

    if (read_reg(dev, REG_OP_MODE) != (OP_MODE_LONG_RANGE | OP_MODE_LF_ON | SX127X_MODE_SLEEP)) {
        return SX127X_ERR_MODE;
    }

    reg_entry_t image[MAX_REG_ENTRIES];
    int n = build_register_image(cfg, image);

    for (int i = 0; i < n; i++) {
        write_entry(dev, &image[i]);
    }

    write_reg(dev, REG_DIO_MAPPING_1, DIO_MAPPING_RX);
    write_reg(dev, REG_IRQ_FLAGS, SX127X_IRQ_ALL);

    for (int i = 0; i < n; i++) {
        if (image[i].verify && !entry_matches(dev, &image[i])) {
            return SX127X_ERR_VERIFY; // chip stays in sleep
        }
    }

    dev->config = *cfg;
    dev->configured = true;

    sx127x_set_mode(dev, SX127X_MODE_STANDBY);
    return SX127X_OK;
}

sx127x_status_t sx127x_verify_config(sx127x_t *dev) {
    if (!dev->configured) {
        return SX127X_ERR_NOT_CONFIGURED;
    }

    if (!sx127x_is_lora_mode(dev)) {
        return SX127X_ERR_MODE;
    }

    reg_entry_t image[MAX_REG_ENTRIES];
    int n = build_register_image(&dev->config, image);

    for (int i = 0; i < n; i++) {
        if (image[i].verify && !entry_matches(dev, &image[i])) {
            return SX127X_ERR_VERIFY;
        }
    }

    return SX127X_OK;
}

sx127x_status_t sx127x_set_tx_power(sx127x_t *dev, int8_t dbm) {
    if (!dev->configured) {
        return SX127X_ERR_NOT_CONFIGURED;
    }
    if (dbm < TX_POWER_MIN_DBM || dbm > TX_POWER_MAX_DBM) {
        return SX127X_ERR_BAD_PARAM;
    }

    sx127x_mode_t mode = sx127x_get_mode(dev);
    if (mode != SX127X_MODE_SLEEP && mode != SX127X_MODE_STANDBY) {
        return SX127X_ERR_MODE;
    }

    uint8_t pa_config, pa_dac, ocp;
    pa_register_values(dbm, &pa_config, &pa_dac, &ocp);

    reg_entry_t entries[3] = {
        { REG_PA_CONFIG, pa_config, 0xFF,        true },
        { REG_PA_DAC,    pa_dac,    PA_DAC_MASK, true },
        { REG_OCP,       ocp,       0xFF,        true },
    };

    for (int i = 0; i < 3; i++) {
        write_entry(dev, &entries[i]);
    }
    for (int i = 0; i < 3; i++) {
        if (!entry_matches(dev, &entries[i])) {
            dev->configured = false; // PA state is now unknown
            return SX127X_ERR_VERIFY;
        }
    }

    dev->config.tx_power_dbm = dbm;
    return SX127X_OK;
}

void sx127x_set_mode(sx127x_t *dev, sx127x_mode_t mode) {
    write_reg(dev, REG_OP_MODE, (uint8_t)(OP_MODE_LONG_RANGE | OP_MODE_LF_ON | ((uint8_t)mode & OP_MODE_MODE_MASK)));
}

sx127x_mode_t sx127x_get_mode(sx127x_t *dev) {
    return (sx127x_mode_t)(read_reg(dev, REG_OP_MODE) & OP_MODE_MODE_MASK);
}

bool sx127x_is_lora_mode(sx127x_t *dev) {
    return (read_reg(dev, REG_OP_MODE) & OP_MODE_LONG_RANGE) != 0;
}

// The FIFO isn't accessible in sleep and the oscillator needs time to
// start, so coming out of sleep waits 1ms in standby first (same as
// Semtech's reference driver).
static void enter_standby(sx127x_t *dev) {
    if (sx127x_get_mode(dev) == SX127X_MODE_SLEEP) {
        sx127x_set_mode(dev, SX127X_MODE_STANDBY);
        sleep_us(1000);
    } else {
        sx127x_set_mode(dev, SX127X_MODE_STANDBY);
    }
}

sx127x_status_t sx127x_transmit_start(sx127x_t *dev, const uint8_t *data, uint8_t len) {
    if (!dev->configured) {
        return SX127X_ERR_NOT_CONFIGURED;
    }
    if (data == NULL || len == 0) {
        return SX127X_ERR_BAD_PARAM;
    }

    enter_standby(dev);

    write_reg(dev, REG_DIO_MAPPING_1, DIO_MAPPING_TX);
    write_reg(dev, REG_IRQ_FLAGS, SX127X_IRQ_ALL);
    write_reg(dev, REG_FIFO_ADDR_PTR, FIFO_TX_BASE);
    write_burst(dev, REG_FIFO, data, len);
    write_reg(dev, REG_PAYLOAD_LENGTH, len);

    sx127x_set_mode(dev, SX127X_MODE_TX);
    return SX127X_OK;
}

static void prepare_receive(sx127x_t *dev) {
    enter_standby(dev);
    write_reg(dev, REG_DIO_MAPPING_1, DIO_MAPPING_RX);
    write_reg(dev, REG_IRQ_FLAGS, SX127X_IRQ_ALL);
    write_reg(dev, REG_FIFO_ADDR_PTR, FIFO_RX_BASE);
}

sx127x_status_t sx127x_receive_continuous(sx127x_t *dev) {
    if (!dev->configured) {
        return SX127X_ERR_NOT_CONFIGURED;
    }

    prepare_receive(dev);
    sx127x_set_mode(dev, SX127X_MODE_RX_CONT);
    return SX127X_OK;
}

sx127x_status_t sx127x_receive_single(sx127x_t *dev, uint16_t timeout_symbols) {
    if (!dev->configured) {
        return SX127X_ERR_NOT_CONFIGURED;
    }
    if (timeout_symbols < SYMB_TIMEOUT_MIN || timeout_symbols > SYMB_TIMEOUT_MAX) {
        return SX127X_ERR_BAD_PARAM;
    }

    prepare_receive(dev);

    // The two MSBs of the 10-bit timeout share RegModemConfig2 with SF and
    // CRC - rebuilt from the stored config rather than read-modify-write,
    // so a corrupted register can't be propagated.
    write_reg(dev, REG_MODEM_CONFIG_2, (uint8_t)(modem_config_2_value(&dev->config) | ((timeout_symbols >> 8) & MODEM_CONFIG_2_SYMB_MSB_MASK)));
    write_reg(dev, REG_SYMB_TIMEOUT_LSB, (uint8_t)(timeout_symbols & 0xFF));

    sx127x_set_mode(dev, SX127X_MODE_RX_SINGLE);
    return SX127X_OK;
}

uint8_t sx127x_get_irq_flags(sx127x_t *dev) {
    return read_reg(dev, REG_IRQ_FLAGS);
}

void sx127x_clear_irq_flags(sx127x_t *dev, uint8_t flags) {
    write_reg(dev, REG_IRQ_FLAGS, flags);
}

bool sx127x_dio_pending(sx127x_t *dev) {
    return gpio_get(dev->pins.pin_dio0) || gpio_get(dev->pins.pin_dio1);
}

static int16_t rssi_offset(const sx127x_t *dev) {
    return dev->config.frequency_hz < MID_BAND_THRESHOLD_HZ ? RSSI_OFFSET_LF : RSSI_OFFSET_HF;
}

uint8_t sx127x_read_packet(sx127x_t *dev, uint8_t *buf, uint8_t max_len, sx127x_rx_info_t *info) {
    uint8_t length  = read_reg(dev, REG_RX_NB_BYTES);
    uint8_t address = read_reg(dev, REG_FIFO_RX_CURRENT_ADDR);
    uint8_t count   = length < max_len ? length : max_len;

    if (count > 0) {
        write_reg(dev, REG_FIFO_ADDR_PTR, address);
        read_burst(dev, REG_FIFO, buf, count);
    }

    if (info) {
        int8_t  snr_q4   = (int8_t)read_reg(dev, REG_PKT_SNR_VALUE);
        int16_t pkt_rssi = read_reg(dev, REG_PKT_RSSI_VALUE);

        // Datasheet 5.5.5: above the noise floor the 16/15 correction
        // applies; below it (SNR < 0) the SNR itself is added instead.
        int16_t rssi;
        if (snr_q4 < 0) {
            rssi = (int16_t)(rssi_offset(dev) + pkt_rssi + snr_q4 / 4);
        } else {
            rssi = (int16_t)(rssi_offset(dev) + (pkt_rssi * 16) / 15);
        }

        // 20-bit two's complement, then datasheet 4.1.5:
        //   Ferr = FreqError * 2^24 / Fxtal * BW / 500kHz
        int32_t raw = ((int32_t)(read_reg(dev, REG_FREQ_ERROR_MSB) & 0x0F) << 16)
                    | ((int32_t)read_reg(dev, REG_FREQ_ERROR_MID) << 8)
                    |  (int32_t)read_reg(dev, REG_FREQ_ERROR_LSB);
        if (raw & 0x80000) {
            raw -= 0x100000;
        }
        int64_t ferr = ((int64_t)raw * (1LL << 24) * (int64_t)sx127x_bandwidth_hz(dev->config.bandwidth))
                     / ((int64_t)XTAL_HZ * 500000LL);

        info->length        = length;
        info->rssi_dbm      = rssi;
        info->snr_q4        = snr_q4;
        info->freq_error_hz = (int32_t)ferr;
        info->crc_present   = (read_reg(dev, REG_HOP_CHANNEL) & HOP_CHANNEL_CRC_ON_PAYLOAD) != 0;
    }

    return count;
}

int16_t sx127x_current_rssi(sx127x_t *dev) {
    return (int16_t)(rssi_offset(dev) + read_reg(dev, REG_RSSI_VALUE));
}

uint8_t sx127x_read_register(sx127x_t *dev, uint8_t address) {
    return read_reg(dev, address);
}
