#include "radio_frame.h"
#include "crc32.h"
#include "wire.h"

int radio_frame_seal(uint8_t *frame, size_t cap, const rl_frame_header_t *hdr, size_t payload_len) {
    size_t total = RADIO_FRAME_OVERHEAD + payload_len;
    if (payload_len > RADIO_FRAME_MAX_PAYLOAD || total > cap) {
        return -1;
    }

    if (rl_frame_header_encode(hdr, frame, RADIO_FRAME_HEADER_SIZE) != RADIO_FRAME_HEADER_SIZE) {
        return -1;
    }

    size_t body = RADIO_FRAME_HEADER_SIZE + payload_len;
    wire_put_u32(frame + body, crc32_ieee(frame, body));
    return (int)total;
}

radio_frame_status_t radio_frame_parse(const uint8_t *frame, size_t len, radio_frame_view_t *out) {
    if (len < RADIO_FRAME_OVERHEAD || len > RADIO_FRAME_MAX_SIZE) {
        return RADIO_FRAME_TOO_SHORT;
    }

    // Version before CRC: a frame from a different major version may use
    // a different integrity scheme, so its CRC failing says nothing useful.
    if (frame[0] != RL_PROTO_MAJOR) {
        return RADIO_FRAME_BAD_VERSION;
    }

    size_t body = len - RADIO_FRAME_CRC_SIZE;
    if (crc32_ieee(frame, body) != wire_get_u32(frame + body)) {
        return RADIO_FRAME_BAD_CRC;
    }

    if (!rl_frame_header_decode(&out->hdr, frame, RADIO_FRAME_HEADER_SIZE)) {
        return RADIO_FRAME_TOO_SHORT; // unreachable given the length check above
    }
    out->payload = frame + RADIO_FRAME_HEADER_SIZE;
    out->payload_len = body - RADIO_FRAME_HEADER_SIZE;
    return RADIO_FRAME_OK;
}

const char *radio_frame_status_name(radio_frame_status_t st) {
    switch (st) {
        case RADIO_FRAME_OK:          return "OK";
        case RADIO_FRAME_TOO_SHORT:   return "TOO_SHORT";
        case RADIO_FRAME_BAD_VERSION: return "BAD_VERSION";
        case RADIO_FRAME_BAD_CRC:     return "BAD_CRC";
    }
    return "UNKNOWN";
}
