#ifndef DL_FRAMING_H
#define DL_FRAMING_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include "dl_msgs.h"
#include "cobs.h"

// Device link framing (docs/protocols.md 2.2-2.3):
//   COBS(dl_header_t (4 B) | payload | CRC-32 (4 B, little-endian)) 0x00
// Pure byte-stream code - no USB - shared by the firmware and host tests.

#define DL_HEADER_SIZE       DL_HEADER_MIN_SIZE
#define DL_CRC_SIZE          4
#define DL_MAX_MESSAGE       512                                  // decoded: header + payload + CRC
#define DL_MAX_PAYLOAD       (DL_MAX_MESSAGE - DL_HEADER_SIZE - DL_CRC_SIZE)
#define DL_MAX_ENCODED       (COBS_MAX_ENCODED(DL_MAX_MESSAGE) + 1) // + the 0x00 delimiter

// Encodes one message, delimiter included, into `out`. Returns the number
// of bytes written, or 0 if the payload is too long or `cap` too small.
// Not reentrant (uses a static scratch buffer) - call from one core only.
size_t dl_frame_encode(const dl_header_t *hdr, const uint8_t *payload, size_t payload_len,
                       uint8_t *out, size_t cap);

typedef struct {
    dl_header_t hdr;
    size_t      payload_len;
    uint8_t     payload[DL_MAX_PAYLOAD];
} dl_message_t;

typedef struct {
    uint8_t  encoded[DL_MAX_ENCODED];
    size_t   encoded_len;
    bool     overflow;              // current frame grew past DL_MAX_ENCODED - drop it at the delimiter
    uint8_t  decoded[DL_MAX_MESSAGE];
    uint32_t frames_ok;
    uint32_t frames_too_long;
    uint32_t frames_bad_cobs;
    uint32_t frames_too_short;
    uint32_t frames_bad_crc;
} dl_deframer_t;

void dl_deframer_init(dl_deframer_t *d);

// Feeds one received byte. Returns true when it completed a valid
// message, which is then in *out. Malformed frames are counted and
// dropped; the stream resynchronises at the next 0x00.
bool dl_deframer_push(dl_deframer_t *d, uint8_t byte, dl_message_t *out);

#endif
