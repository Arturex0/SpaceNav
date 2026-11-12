#ifndef FC_CONFIG_H
#define FC_CONFIG_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "command_auth.h"

// Flight computer settings that must survive a power cycle, stored in the
// last 4 KB sector of the RP2040's own QSPI flash (not the NAND log).
//
// Two copies: `active` is what the firmware runs with, loaded at boot.
// `staged` is what SET_CONFIG / console CONFIG commands edit and what
// fc_config_save() writes. Saved changes take effect at the next boot -
// e.g. a new vehicle id can't cut an in-progress radio session off.

#define FC_CALLSIGN_LEN 10

typedef struct {
    uint8_t  vehicle_id;                 // 1..254
    uint8_t  boot_count;                 // incremented and saved every boot
    char     callsign[FC_CALLSIGN_LEN];  // NUL-padded ASCII
    bool     key_set;
    uint8_t  auth_key[CMD_AUTH_KEY_LEN];
    uint16_t beacon_interval_s;          // recovery beacon period, 1..3600
    int8_t   tx_power_dbm;               // 2..20
    uint8_t  flight_rate_hz;             // FLIGHT frames per second, 1..6
    uint16_t config_status_interval_s;   // STATUS period in CONFIG mode, 0 = off
} fc_config_t;

// Loads the saved config (defaults if none / corrupt), then increments the
// boot counter and saves it. Call once at boot, after usb_device_start()
// has had time to bring core1 up (flash writes need it parked).
void fc_config_init(void);

const fc_config_t *fc_config_active(void);
fc_config_t       *fc_config_staged(void);

// Writes `staged` to flash. False if the write or its readback failed.
bool fc_config_save(void);

// Radio GET_CONFIG / SET_CONFIG by RL_CONFIG_KEY_* (callsign and key are
// deliberately not reachable this way). get: returns the value length
// (<= 8) written to `out`, or -1 for an unknown key. set: validates and
// stages; false for an unknown key or an out-of-range value.
int  fc_config_get_key(uint16_t key, uint8_t out[8]);
bool fc_config_set_key(uint16_t key, const uint8_t *value, size_t len);

#endif
