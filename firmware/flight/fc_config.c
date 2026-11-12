#include "fc_config.h"
#include "crc32.h"
#include "cdc_device.h"
#include "rl_msgs.h"
#include "wire.h"

#include "pico/stdlib.h"
#include "pico/flash.h"
#include "hardware/flash.h"

#include <string.h>

// Last sector of the QSPI flash. Assumes the board's flash is at least
// PICO_FLASH_SIZE_BYTES (2 MB for the "pico" board config this builds with).
#define FC_CONFIG_FLASH_OFFSET (PICO_FLASH_SIZE_BYTES - FLASH_SECTOR_SIZE)
#define FC_CONFIG_MAGIC        0x53434647u   // "SCFG"
// Bump whenever fc_config_t changes layout - an older record is then
// ignored (defaults load) instead of being misread.
#define FC_CONFIG_VERSION      1
#define FC_CONFIG_WRITE_TIMEOUT_MS 200

typedef struct {
    uint32_t    magic;
    uint16_t    version;
    uint16_t    length;
    fc_config_t cfg;
    uint32_t    crc;      // crc32_ieee over everything before it
} fc_config_record_t;

_Static_assert(sizeof(fc_config_record_t) <= FLASH_PAGE_SIZE, "config record must fit one flash page");

static fc_config_t active;
static fc_config_t staged;

static void set_defaults(fc_config_t *c) {
    memset(c, 0, sizeof(*c));
    c->vehicle_id = 1;
    memcpy(c->callsign, "NOCALL", 6);
    c->key_set = false;
    c->beacon_interval_s = 5;
    c->tx_power_dbm = 17;
    c->flight_rate_hz = 4;
    c->config_status_interval_s = 5;
}

static bool valid(const fc_config_t *c) {
    return c->vehicle_id >= 1 && c->vehicle_id <= 254 &&
           c->beacon_interval_s >= 1 && c->beacon_interval_s <= 3600 &&
           c->tx_power_dbm >= 2 && c->tx_power_dbm <= 20 &&
           c->flight_rate_hz >= 1 && c->flight_rate_hz <= 6 &&
           c->config_status_interval_s <= 3600;
}

static bool load(fc_config_t *out) {
    const fc_config_record_t *rec = (const fc_config_record_t *)(XIP_BASE + FC_CONFIG_FLASH_OFFSET);
    // Copy out of XIP first - never compute over memory that could change.
    fc_config_record_t r;
    memcpy(&r, rec, sizeof(r));

    if (r.magic != FC_CONFIG_MAGIC || r.version != FC_CONFIG_VERSION || r.length != sizeof(fc_config_t)) {
        return false;
    }
    if (crc32_ieee((const uint8_t *)&r, offsetof(fc_config_record_t, crc)) != r.crc) {
        return false;
    }
    if (!valid(&r.cfg)) {
        return false;
    }
    *out = r.cfg;
    return true;
}

// Runs with core1 parked and interrupts off (flash_safe_execute).
static void write_page(void *param) {
    flash_range_erase(FC_CONFIG_FLASH_OFFSET, FLASH_SECTOR_SIZE);
    flash_range_program(FC_CONFIG_FLASH_OFFSET, (const uint8_t *)param, FLASH_PAGE_SIZE);
}

static bool store(const fc_config_t *c) {
    static uint8_t page[FLASH_PAGE_SIZE];
    memset(page, 0xFF, sizeof(page));

    fc_config_record_t r;
    memset(&r, 0, sizeof(r));
    r.magic = FC_CONFIG_MAGIC;
    r.version = FC_CONFIG_VERSION;
    r.length = sizeof(fc_config_t);
    r.cfg = *c;
    r.crc = crc32_ieee((const uint8_t *)&r, offsetof(fc_config_record_t, crc));
    memcpy(page, &r, sizeof(r));

    int rc = flash_safe_execute(write_page, page, FC_CONFIG_WRITE_TIMEOUT_MS);
    if (rc != PICO_OK) {
        cdc_printf("Config save failed (flash_safe_execute %d)\n", rc);
        return false;
    }

    // Byte-exact readback of what was programmed (comparing structs would
    // also compare their padding, which isn't guaranteed to be copied).
    if (memcmp((const void *)(XIP_BASE + FC_CONFIG_FLASH_OFFSET), page, sizeof(fc_config_record_t)) != 0) {
        cdc_printf("Config save failed - readback mismatch\n");
        return false;
    }
    return true;
}

void fc_config_init(void) {
    if (!load(&active)) {
        cdc_printf("No saved config - using defaults\n");
        set_defaults(&active);
    }
    active.boot_count++;
    staged = active;
    store(&active);
}

const fc_config_t *fc_config_active(void) {
    return &active;
}

fc_config_t *fc_config_staged(void) {
    return &staged;
}

bool fc_config_save(void) {
    if (!valid(&staged)) {
        return false;
    }
    // The boot counter belongs to the running session, not the edit.
    staged.boot_count = active.boot_count;
    return store(&staged);
}

int fc_config_get_key(uint16_t key, uint8_t out[8]) {
    switch (key) {
        case RL_CONFIG_KEY_VEHICLE_ID:
            out[0] = staged.vehicle_id;
            return 1;
        case RL_CONFIG_KEY_BEACON_INTERVAL_S:
            wire_put_u16(out, staged.beacon_interval_s);
            return 2;
        case RL_CONFIG_KEY_TX_POWER_DBM:
            out[0] = (uint8_t)staged.tx_power_dbm;
            return 1;
        case RL_CONFIG_KEY_FLIGHT_RATE_HZ:
            out[0] = staged.flight_rate_hz;
            return 1;
        case RL_CONFIG_KEY_CONFIG_STATUS_INTERVAL_S:
            wire_put_u16(out, staged.config_status_interval_s);
            return 2;
    }
    return -1;
}

bool fc_config_set_key(uint16_t key, const uint8_t *value, size_t len) {
    fc_config_t c = staged;

    switch (key) {
        case RL_CONFIG_KEY_VEHICLE_ID:
            if (len != 1) return false;
            c.vehicle_id = value[0];
            break;
        case RL_CONFIG_KEY_BEACON_INTERVAL_S:
            if (len != 2) return false;
            c.beacon_interval_s = wire_get_u16(value);
            break;
        case RL_CONFIG_KEY_TX_POWER_DBM:
            if (len != 1) return false;
            c.tx_power_dbm = (int8_t)value[0];
            break;
        case RL_CONFIG_KEY_FLIGHT_RATE_HZ:
            if (len != 1) return false;
            c.flight_rate_hz = value[0];
            break;
        case RL_CONFIG_KEY_CONFIG_STATUS_INTERVAL_S:
            if (len != 2) return false;
            c.config_status_interval_s = wire_get_u16(value);
            break;
        default:
            return false;
    }

    if (!valid(&c)) {
        return false;
    }
    staged = c;
    return true;
}
