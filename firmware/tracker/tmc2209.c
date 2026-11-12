#include "tmc2209.h"
#include "tracker_board.h"

#include <math.h>

#include "hardware/gpio.h"
#include "hardware/pio.h"
#include "pico/time.h"

#include "tmc_uart.pio.h"

#define READ_TIMEOUT_US   4000
#define SEND_TIMEOUT_US   3000
#define BUS_GAP_US        1000     // idle time before each datagram: a driver needs a moment after replying
#define READ_ATTEMPTS     3

static PIO pio = pio0;
static uint sm_tx, sm_rx;
static uint off_tx, off_rx;
static bool loaded = false;
static unsigned cur_tx = 255, cur_rx = 255;
static bool echo_heard = false;
static uint64_t bus_idle_since;

static void wait_bus_gap(void) {
    uint64_t ready = bus_idle_since + BUS_GAP_US;
    uint64_t now = time_us_64();
    if (now < ready) {
        busy_wait_us((uint32_t)(ready - now));
    }
}

static uint8_t crc8(const uint8_t *data, int len) {
    uint8_t crc = 0;
    for (int i = 0; i < len; i++) {
        uint8_t b = data[i];
        for (int j = 0; j < 8; j++) {
            if ((crc >> 7) ^ (b & 0x01)) {
                crc = (uint8_t)((crc << 1) ^ 0x07);
            } else {
                crc = (uint8_t)(crc << 1);
            }
            b >>= 1;
        }
    }
    return crc;
}

void tmc_uart_init(unsigned tx_pin, unsigned rx_pin) {
    if (!loaded) {
        off_tx = pio_add_program(pio, &tmc_uart_tx_program);
        off_rx = pio_add_program(pio, &tmc_uart_rx_program);
        sm_tx = pio_claim_unused_sm(pio, true);
        sm_rx = pio_claim_unused_sm(pio, true);
        loaded = true;
    } else {
        pio_sm_set_enabled(pio, sm_tx, false);
        pio_sm_set_enabled(pio, sm_rx, false);
        if (cur_tx != tx_pin && cur_tx != rx_pin && cur_tx < 30) {
            gpio_init(cur_tx);           // give the old pins back
        }
        if (cur_rx != tx_pin && cur_rx != rx_pin && cur_rx < 30) {
            gpio_init(cur_rx);
        }
    }
    cur_tx = tx_pin;
    cur_rx = rx_pin;
    gpio_pull_up(tx_pin);
    gpio_pull_up(rx_pin);
    tmc_uart_rx_program_init(pio, sm_rx, off_rx, rx_pin, TRK_UART_BAUD);
    tmc_uart_tx_program_init(pio, sm_tx, off_tx, tx_pin, TRK_UART_BAUD);
    if (rx_pin == tx_pin) {
        // One wire: the rx program shares the pin; the tx program owns its direction.
        gpio_set_function(tx_pin, pio == pio0 ? GPIO_FUNC_PIO0 : GPIO_FUNC_PIO1);
    }
}

static void drive_tx(bool drive) {
    pio_sm_set_pindirs_with_mask(pio, sm_tx, drive ? (1u << cur_tx) : 0, 1u << cur_tx);
}

static void drain_rx(void) {
    while (!pio_sm_is_rx_fifo_empty(pio, sm_rx)) {
        (void)pio_sm_get(pio, sm_rx);
    }
}

// Sends bytes and waits until the last stop bit is on the wire.
static bool send(const uint8_t *data, int len) {
    wait_bus_gap();
    drive_tx(true);
    pio->fdebug = 1u << (PIO_FDEBUG_TXSTALL_LSB + sm_tx);
    for (int i = 0; i < len; i++) {
        pio_sm_put_blocking(pio, sm_tx, data[i]);
    }
    absolute_time_t deadline = make_timeout_time_us(SEND_TIMEOUT_US);
    // TXSTALL: the program wanted another byte and found none - all sent.
    while (!(pio->fdebug & (1u << (PIO_FDEBUG_TXSTALL_LSB + sm_tx)))) {
        if (time_reached(deadline)) {
            return false;
        }
    }
    busy_wait_us(10);            // the stop bit itself
    return true;
}

bool tmc_write(uint8_t addr, uint8_t reg, uint32_t value) {
    uint8_t f[8] = { 0x05, addr, (uint8_t)(reg | 0x80),
                     (uint8_t)(value >> 24), (uint8_t)(value >> 16), (uint8_t)(value >> 8), (uint8_t)value, 0 };
    f[7] = crc8(f, 7);
    drain_rx();
    bool ok = send(f, 8);
    busy_wait_us(100);           // let any echo arrive, then forget it
    drain_rx();
    bus_idle_since = time_us_64();
    return ok;
}

static bool read_once(uint8_t addr, uint8_t reg, uint32_t *value) {
    uint8_t req[4] = { 0x05, addr, reg, 0 };
    req[3] = crc8(req, 3);
    drain_rx();
    if (!send(req, 4)) {
        bus_idle_since = time_us_64();
        return false;
    }
    // TX stays driven high while the driver answers: with the 1 kOhm resistor
    // in the TX line (the standard hookup) the driver overrides it. Letting
    // go would leave the idle wire to the pull-ups, which the drivers'
    // internal pull-downs drag toward the logic threshold - false start bits.

    uint8_t raw[16];
    int n = 0;
    bool ok = false;
    absolute_time_t deadline = make_timeout_time_us(READ_TIMEOUT_US);
    while (!time_reached(deadline) && n < (int)sizeof(raw)) {
        if (pio_sm_is_rx_fifo_empty(pio, sm_rx)) {
            continue;
        }
        raw[n++] = (uint8_t)(pio_sm_get(pio, sm_rx) >> 24);
        // A reply is 0x05 0xFF reg data[4] crc. One-wire hookups hear our
        // own 4-byte request first, so look for the reply at the end of
        // whatever has arrived.
        if (n >= 8) {
            const uint8_t *r = raw + n - 8;
            if (r[0] == 0x05 && r[1] == 0xFF && r[2] == reg && crc8(r, 7) == r[7]) {
                *value = ((uint32_t)r[3] << 24) | ((uint32_t)r[4] << 16) | ((uint32_t)r[5] << 8) | r[6];
                ok = true;
                break;
            }
        }
    }
    echo_heard = n >= 4 && raw[0] == req[0] && raw[1] == req[1] && raw[2] == req[2] && raw[3] == req[3];
    drive_tx(true);
    busy_wait_us(50);
    drain_rx();
    bus_idle_since = time_us_64();
    return ok;
}

bool tmc_read(uint8_t addr, uint8_t reg, uint32_t *value) {
    for (int i = 0; i < READ_ATTEMPTS; i++) {
        if (read_once(addr, reg, value)) {
            return true;
        }
    }
    return false;
}

bool tmc_heard_echo(void) {
    return echo_heard;
}

int tmc_mres(uint16_t microsteps) {
    for (int m = 0; m <= 8; m++) {
        if ((256u >> m) == microsteps) {
            return m;
        }
    }
    return -1;
}

// Current scale (CS, 0..31) for an RMS current, per the datasheet:
// I_rms = (CS+1)/32 * Vfs/(Rsense+0.02) / sqrt(2).
static int current_scale(float amps, float rsense, float vfs) {
    float cs = 32.0f * 1.41421356f * amps * (rsense + 0.02f) / vfs - 1.0f;
    int v = (int)lroundf(cs);
    return v < 0 ? 0 : (v > 31 ? 31 : v);
}

bool tmc_configure(uint8_t addr, const tmc_settings_t *s) {
    int mres = tmc_mres(s->microsteps);
    if (mres < 0) {
        return false;
    }
    float rs = s->rsense_mohm / 1000.0f;
    // vsense=1 halves the full-scale voltage, for better resolution at low currents.
    int vsense = 0;
    int irun = current_scale(s->run_ma / 1000.0f, rs, 0.325f);
    if (irun < 16) {
        vsense = 1;
        irun = current_scale(s->run_ma / 1000.0f, rs, 0.180f);
    }
    int ihold = current_scale(s->hold_ma / 1000.0f, rs, vsense ? 0.180f : 0.325f);
    if (ihold > irun) ihold = irun;

    uint32_t before = 0, after = 0;
    bool counted = tmc_read(addr, TMC_REG_IFCNT, &before);

    // UART controls the driver (pdn_disable), microsteps from MRES
    // (mstep_reg_select), filtered step input, internal current reference,
    // StealthChop allowed (en_spreadcycle = 0).
    uint32_t gconf = (1u << 6) | (1u << 7) | (1u << 8);
    // toff 3, hstrt 4, hend 1, tbl 2 (36 clocks), vsense, mres, intpol (interpolate to 256).
    uint32_t chop = 3u | (4u << 4) | (1u << 7) | (2u << 15) | ((uint32_t)vsense << 17)
                  | ((uint32_t)mres << 24) | (1u << 28);
    uint32_t ihr = (uint32_t)ihold | ((uint32_t)irun << 8) | (6u << 16);

    int writes = 0;
    bool ok = true;
    ok &= tmc_write(addr, TMC_REG_GCONF, gconf); writes++;
    ok &= tmc_write(addr, TMC_REG_GSTAT, 0x7); writes++;          // clear the flags
    ok &= tmc_write(addr, TMC_REG_CHOPCONF, chop); writes++;
    ok &= tmc_write(addr, TMC_REG_IHOLD_IRUN, ihr); writes++;
    ok &= tmc_write(addr, TMC_REG_TPOWERDOWN, 20); writes++;      // ~0.4 s to hold current
    ok &= tmc_write(addr, TMC_REG_TPWMTHRS, s->tpwmthrs & 0xFFFFF); writes++;
    if (!ok) {
        return false;
    }
    if (counted && tmc_read(addr, TMC_REG_IFCNT, &after)) {
        return ((after - before) & 0xFF) == (uint32_t)writes;
    }
    return false;
}
