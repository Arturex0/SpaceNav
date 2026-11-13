#ifndef LOG_H
#define LOG_H

// The flight log: binary records (schema/log.toml) written to the NAND
// flash as a circular log of sessions (log_store.h). This is the firmware
// side: sessions, flight phases, health faults, the console's LOG commands.
//
// Writing a record from a sensor:
//     lg_baro_t r = { .pressure = pa, .temperature = c100, .altitude = cm };
//     LOG_RECORD(BARO, baro, &r, time_us);
// Records go into a 32 kB RAM buffer and reach the flash from log_task(),
// so writing one never waits for the flash.
//
// Faults (health.h):
//   FAULT_LOG_NOT_RECORDING (critical): from STANDBY onwards, no session is
//     being written (flash not formatted, no space, writes failing or
//     stalled, records dropped). Blocks arming. Never raised in CONFIG mode,
//     where logging is off on purpose.
//   FAULT_LOG_SPACE_FULL (critical) / FAULT_LOG_SPACE_LOW (advisory): less
//     than one / two flight reserves (LOG_FLIGHT_RESERVE_BLOCKS) free, after
//     counting sessions that would be recycled.

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "lg_msgs.h"

// Space a flight needs: 512 blocks = 64 MB, ~30 min at 37 kB/s.
#define LOG_FLIGHT_RESERVE_BLOCKS 512u

typedef enum {
    LOG_PHASE_IDLE = 0,   // CONFIG mode, or a board that doesn't log: no session expected
    LOG_PHASE_GROUND,     // STANDBY: a session is expected; old bench sessions are recycled
    LOG_PHASE_ARMED,      // the session becomes a (kept) flight
    LOG_PHASE_FLIGHT,     // ascent / descent: data only, no metadata writes
    LOG_PHASE_LANDED,     // recovery
} log_phase_t;

typedef struct {
    uint16_t fw_version;
    uint32_t boot_count;
    uint8_t  vehicle_id;
    uint8_t  device_type;   // 1 flight computer, 2 handheld
    char     callsign[10];
} log_identity_t;

// Mounts the log (reads metadata, scans the flash: ~0.5 s). Reports what it
// found on the console. Call once the flash passed its ID check.
void log_init(void);

// Starts a new session (STANDBY). Recycles old bench sessions first if
// space or session slots are short. Its first record identifies the board.
void log_start_new_session(const log_identity_t *id);

// From the main loop, every pass: writes buffered records to the flash and
// once a second re-checks the log's faults.
void log_task(void);

void log_set_phase(log_phase_t phase);

// The mounted log is usable (formatted and read).
bool log_is_ready(void);
// A session is open: records are being accepted.
bool log_is_active(void);

// Queues one record (payload already encoded). Never blocks; false if it
// was dropped (no session, or the RAM buffer is full).
bool log_write(uint8_t type, const void *payload, size_t len, uint64_t time_us);
// One line of text (events: FAULT, RADIO, EVENT, RESET); a trailing newline
// is dropped.
bool log_text(const char *line, size_t len);

#define LOG_RECORD(NAME, name, msgp, time_us) do {                         \
        uint8_t _buf[LG_##NAME##_MAX_SIZE];                                 \
        int _n = lg_##name##_encode((msgp), _buf, sizeof _buf);             \
        if (_n > 0) log_write(LG_MSG_##NAME, _buf, (size_t)_n, (time_us));  \
    } while (0)

// GPS time became known: dates the session and writes a TIME record.
void log_tag_session_utc(uint32_t gps_unix_time, uint64_t gps_reading_time_us);

// Writes everything buffered and closes the session (power-down, reboot).
int log_flush(void);

// Free space as a percentage (recyclable sessions count as free on the
// ground), 255 if the log isn't usable. For STATUS frames.
uint8_t log_free_pct(void);

// --- console (LOG commands)
void log_print_status(void);
void log_print_list(void);
void log_cmd_delete(uint32_t id);
void log_cmd_delete_unkept(void);
void log_cmd_keep(uint32_t id, bool keep);
// LOG FORMAT asks, LOG FORMAT CONFIRM (within 15 s) erases the whole chip.
void log_cmd_format(bool confirm);
void log_cmd_bustest(void);

#endif
