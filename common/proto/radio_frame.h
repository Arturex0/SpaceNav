#ifndef RADIO_FRAME_H
#define RADIO_FRAME_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "rl_msgs.h"

// Radio link frame layer (docs/protocols.md 1.2-1.3, 1.7):
//   rl_frame_header_t (12 B) | message payload | CRC-32 (4 B, little-endian)
// Pure functions - no radio, no state - shared by the flight computer,
// the modem and the host tests.

#define RADIO_FRAME_HEADER_SIZE  RL_FRAME_HEADER_MIN_SIZE
#define RADIO_FRAME_CRC_SIZE     4
#define RADIO_FRAME_OVERHEAD     (RADIO_FRAME_HEADER_SIZE + RADIO_FRAME_CRC_SIZE)
#define RADIO_FRAME_MAX_SIZE     255
#define RADIO_FRAME_MAX_PAYLOAD  (RADIO_FRAME_MAX_SIZE - RADIO_FRAME_OVERHEAD)

#define RADIO_FRAME_DIR_DOWN 0  // vehicle -> ground
#define RADIO_FRAME_DIR_UP   1  // ground -> vehicle

static inline uint8_t radio_frame_flags(uint8_t dir, uint8_t profile, uint8_t switch_countdown, uint8_t switch_target) {
    return (uint8_t)((dir & 0x1) | ((profile & 0x3) << 1) | ((switch_countdown & 0x3) << 3) | ((switch_target & 0x3) << 5));
}
static inline uint8_t radio_frame_flags_dir(uint8_t flags)       { return flags & 0x1; }
static inline uint8_t radio_frame_flags_profile(uint8_t flags)   { return (flags >> 1) & 0x3; }
static inline uint8_t radio_frame_flags_countdown(uint8_t flags) { return (flags >> 3) & 0x3; }
static inline uint8_t radio_frame_flags_target(uint8_t flags)    { return (flags >> 5) & 0x3; }

// Writes `hdr` at the front of `frame` and the CRC after the payload,
// which the caller has already encoded in place at frame + RADIO_FRAME_HEADER_SIZE.
// Returns the total frame length, or -1 if it doesn't fit `cap` /
// RADIO_FRAME_MAX_SIZE.
int radio_frame_seal(uint8_t *frame, size_t cap, const rl_frame_header_t *hdr, size_t payload_len);

typedef enum {
    RADIO_FRAME_OK = 0,
    RADIO_FRAME_TOO_SHORT,
    RADIO_FRAME_BAD_VERSION,
    RADIO_FRAME_BAD_CRC,
} radio_frame_status_t;

typedef struct {
    rl_frame_header_t hdr;
    const uint8_t    *payload;      // points into the caller's frame buffer
    size_t            payload_len;
} radio_frame_view_t;

// Validation steps 2-4 of docs/protocols.md 1.7 (length, version, CRC).
// Direction, vehicle and message checks are the caller's - they depend
// on who is receiving.
radio_frame_status_t radio_frame_parse(const uint8_t *frame, size_t len, radio_frame_view_t *out);

const char *radio_frame_status_name(radio_frame_status_t st);

#endif
