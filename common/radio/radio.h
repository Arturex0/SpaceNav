#ifndef RADIO_H
#define RADIO_H

#include <stdint.h>
#include <stdbool.h>
#include "sx127x.h"

// Link layer on top of sx127x.c: owns the radio's state machine, timeouts,
// self-healing and health reporting. Knows nothing about packet contents -
// it moves opaque byte buffers. Packet design and scheduling (what to send
// when, per flight mode) sit on top of this.
//
// Everything here is core0-only and non-blocking except radio_init() and
// radio_reinit(), which run the full bring-up sequence (~10ms, plus one
// short self-test transmission in radio_init()).
//
// Fault policy: FAULT_RADIO_0 is set when the radio can't be brought up
// (or back up) at all, and cleared again as soon as it works - a
// successful (re)configuration or a completed transmission. Transient
// problems (a TX timeout, a register mismatch) trigger an automatic
// non-blocking hardware reset + reconfigure first and only become a fault
// if that recovery fails. Recovery keeps retrying in the background
// forever, in every flight mode - the radio never affects flight
// decisions, so resetting it is always safe.

typedef enum {
    RADIO_PROFILE_FLIGHT,   // SF9 / 250kHz - fast telemetry, ~144ms for 44 bytes
    RADIO_PROFILE_BEACON,   // SF11 / 125kHz - long-range low-rate recovery beacon
    RADIO_PROFILE_COUNT,
} radio_profile_t;

typedef enum {
    RADIO_STATE_FAULT,      // not operational; a recovery attempt is scheduled
    RADIO_STATE_RECOVERING, // non-blocking reset + reconfigure in progress
    RADIO_STATE_IDLE,       // standby, ready
    RADIO_STATE_SLEEP,      // sleep, ready (FIFO contents lost, config kept)
    RADIO_STATE_LISTEN,     // continuous RX, ready
    RADIO_STATE_TX,         // transmission in progress
    RADIO_STATE_RX_WINDOW,  // single RX window open
} radio_state_t;

// What the radio returns to whenever it isn't transmitting or inside an
// RX window.
typedef enum {
    RADIO_REST_STANDBY,
    RADIO_REST_LISTEN,
    RADIO_REST_SLEEP,
} radio_rest_t;

typedef struct {
    uint8_t  data[SX127X_MAX_PAYLOAD];
    uint8_t  len;
    int16_t  rssi_dbm;
    int8_t   snr_q4;          // 0.25dB steps
    int32_t  freq_error_hz;
    uint64_t rx_time_us;      // time_us_64() when the packet was pulled from the radio
    uint8_t  profile;         // radio_profile_t it was received on
    bool     crc_ok;          // false only for packets queued by radio_set_forward_bad()
} radio_packet_t;

typedef struct {
    uint32_t tx_started;
    uint32_t tx_done;
    uint32_t tx_timeouts;
    uint32_t rx_packets;          // valid packets queued
    uint32_t rx_crc_errors;       // received, failed the payload CRC
    uint32_t rx_no_crc;           // received, but the packet's header said it carried no CRC - rejected
    uint32_t rx_dropped;          // valid, but the RX queue was full
    uint32_t rx_window_timeouts;  // RX window closed with nothing received
    uint32_t config_mismatches;   // watchdog found the chip not as configured
    uint32_t recoveries_started;
    uint32_t recoveries_ok;
    uint32_t recovery_failures;
    uint32_t last_tx_airtime_us;  // calculated time on air of the last transmission
    uint32_t last_tx_measured_us; // start -> TxDone as observed (includes up to ~1ms polling latency)
    int16_t  last_rssi_dbm;
    int8_t   last_snr_q4;
    int32_t  last_freq_error_hz;
    // Longest time between two radio_task() calls - how late the radio
    // can be serviced (e.g. to go back to listening after a transmission).
    uint32_t max_task_gap_us;
} radio_stats_t;

// Boot-time bring-up (POST): hardware reset, chip probe, full configure +
// readback, and a short low-power (2dBm) self-test transmission that
// proves the PA and TxDone path work. Reports/clears FAULT_RADIO_0.
// Returns true if the radio is operational. On failure the radio still
// keeps retrying in the background from radio_task().
//
// `pins` is the board's wiring (each board header provides one). Only
// used on the first call - the radio is bound to those pins from then on.
bool radio_init(const sx127x_pins_t *pins);

// Blocking full re-bring-up (no self-test) - for operator-requested
// resets (sensor_reset.c). Abandons anything in progress. False without
// doing anything if radio_init() has never run.
bool radio_reinit(void);

// Drives the state machine. Call every main loop iteration - never blocks
// (a recovery's reconfigure step is ~1ms of SPI traffic, nothing more).
void radio_task(void);

// True when the radio can accept radio_send()/radio_open_rx_window()
// right now (IDLE, SLEEP or LISTEN).
bool radio_is_ready(void);

// Starts transmitting `len` (1..255) bytes immediately. Returns false
// without doing anything if the radio isn't ready. If the radio was
// listening, any packet it was in the middle of receiving is abandoned.
bool radio_send(const uint8_t *data, uint8_t len);

// Opens a single RX window (for listen-after-talk). The window is
// rounded up to whole symbols and clamped to the modem's 4..1023 symbol
// range, so the effective length depends on the profile. A packet whose
// preamble starts inside the window is received in full. Returns the
// effective window in ms, or 0 if the radio isn't ready.
uint32_t radio_open_rx_window(uint32_t timeout_ms);

// Pops the oldest received packet. False if none waiting.
bool radio_receive(radio_packet_t *out);

// Diagnostics: also queue packets that failed the LoRa payload CRC (or
// whose header claimed no CRC), with crc_ok = false. Off by default - no
// consumer should ever act on their contents. Still counted as before.
void radio_set_forward_bad(bool enabled);

// True while a packet is being received in LISTEN (valid header seen, not
// yet complete) - lets a caller hold off a transmission that would cut it
// off. One SPI read; false in every other state.
bool radio_rx_in_progress(void);

// Zeroes the counters in radio_get_stats().
void radio_reset_stats(void);

// Applied immediately if the radio is resting, otherwise as soon as the
// current transmission / RX window finishes.
void radio_set_rest_mode(radio_rest_t rest);
radio_rest_t radio_get_rest_mode(void);

// Reconfigures the modem. Only while ready - returns false otherwise, or
// if the chip didn't accept the config (a recovery is then started).
bool radio_set_profile(radio_profile_t profile);
radio_profile_t radio_get_profile(void);
const char *radio_profile_name(radio_profile_t profile);
bool radio_profile_from_name(const char *name, radio_profile_t *out);

// 2..20 dBm. Above 17dBm the SX127x PA is rated for 1% duty cycle only.
// Kept across profile changes. Only while ready.
bool radio_set_tx_power(int8_t dbm);
int8_t radio_get_tx_power(void);

// Forces the chip to sleep immediately, abandoning anything in progress,
// and keeps it there (rest mode becomes SLEEP). For power-down.
void radio_shutdown(void);

radio_state_t radio_get_state(void);
const char *radio_state_name(radio_state_t state);
const radio_stats_t *radio_get_stats(void);

// Time on air for a `len`-byte packet under the current profile.
uint32_t radio_time_on_air_us(uint8_t len);

// Dumps state, active config and counters over cdc.
void radio_print_status(void);

#endif
