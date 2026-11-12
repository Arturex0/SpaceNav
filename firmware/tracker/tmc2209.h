#ifndef TMC2209_H
#define TMC2209_H

#include <stdbool.h>
#include <stdint.h>

// TMC2209 stepper drivers over their one-wire UART (datasheet section 4).
// Several drivers share the bus, told apart by the address set on their
// MS1/MS2 pins (0-3). Reads block for ~1-2 ms, which only delays the main
// loop - stepping runs from timer interrupts and isn't affected.

#define TMC_REG_GCONF      0x00
#define TMC_REG_GSTAT      0x01
#define TMC_REG_IFCNT      0x02
#define TMC_REG_IOIN       0x06
#define TMC_REG_IHOLD_IRUN 0x10
#define TMC_REG_TPOWERDOWN 0x11
#define TMC_REG_TSTEP      0x12
#define TMC_REG_TPWMTHRS   0x13
#define TMC_REG_SG_RESULT  0x41
#define TMC_REG_MSCNT      0x6A
#define TMC_REG_CHOPCONF   0x6C
#define TMC_REG_DRV_STATUS 0x6F
#define TMC_REG_PWMCONF    0x70

#define TMC_VERSION        0x21     // IOIN bits 31..24

// DRV_STATUS bits.
#define TMC_DRV_OTPW  (1u << 0)     // over-temperature pre-warning
#define TMC_DRV_OT    (1u << 1)     // over-temperature shutdown
#define TMC_DRV_SHORT (0x3Cu)       // s2ga, s2gb, s2vsa, s2vsb

// GSTAT bits.
#define TMC_GSTAT_RESET  (1u << 0)  // the driver reset (e.g. motor power came on)
#define TMC_GSTAT_DRVERR (1u << 1)

// (Re)configures the bus on these pins. tx == rx is a true one-wire hookup.
void tmc_uart_init(unsigned tx_pin, unsigned rx_pin);

bool tmc_write(uint8_t addr, uint8_t reg, uint32_t value);
bool tmc_read(uint8_t addr, uint8_t reg, uint32_t *value);

// Whether the last read heard its own request (receive pin on the same wire).
bool tmc_heard_echo(void);

typedef struct {
    uint16_t run_ma, hold_ma;     // RMS motor current
    uint16_t microsteps;          // 1..256
    uint16_t rsense_mohm;
    uint32_t tpwmthrs;            // StealthChop below this TSTEP-equivalent speed; 0 = always
} tmc_settings_t;

// Writes the whole configuration and checks the driver counted every write.
bool tmc_configure(uint8_t addr, const tmc_settings_t *s);

// The microstep resolution field value (MRES) for a microstep count, or -1.
int tmc_mres(uint16_t microsteps);

#endif
