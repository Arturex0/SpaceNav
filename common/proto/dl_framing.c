#include "dl_framing.h"
#include "crc32.h"
#include "wire.h"

#include <string.h>

size_t dl_frame_encode(const dl_header_t *hdr, const uint8_t *payload, size_t payload_len,
                       uint8_t *out, size_t cap) {
    if (payload_len > DL_MAX_PAYLOAD) {
        return 0;
    }

    // Static: 512 B is too much for the RP2040's 2 KB main stack. The
    // encoder is only ever called from one core, so it needn't be reentrant.
    static uint8_t raw[DL_MAX_MESSAGE];
    if (dl_header_encode(hdr, raw, DL_HEADER_SIZE) != DL_HEADER_SIZE) {
        return 0;
    }
    if (payload_len > 0) {
        memcpy(raw + DL_HEADER_SIZE, payload, payload_len);
    }
    size_t body = DL_HEADER_SIZE + payload_len;
    wire_put_u32(raw + body, crc32_ieee(raw, body));

    size_t n = cobs_encode(raw, body + DL_CRC_SIZE, out, cap);
    if (n == 0 || n + 1 > cap) {
        return 0;
    }
    out[n] = 0x00;
    return n + 1;
}

void dl_deframer_init(dl_deframer_t *d) {
    memset(d, 0, sizeof(*d));
}

bool dl_deframer_push(dl_deframer_t *d, uint8_t byte, dl_message_t *out) {
    if (byte != 0x00) {
        if (d->encoded_len < sizeof(d->encoded)) {
            d->encoded[d->encoded_len++] = byte;
        } else {
            d->overflow = true;
        }
        return false;
    }

    // Delimiter: whatever was collected is one frame.
    size_t len = d->encoded_len;
    bool overflow = d->overflow;
    d->encoded_len = 0;
    d->overflow = false;

    if (len == 0 && !overflow) {
        return false; // back-to-back delimiters (e.g. the host's flush byte)
    }
    if (overflow) {
        d->frames_too_long++;
        return false;
    }

    int n = cobs_decode(d->encoded, len, d->decoded, sizeof(d->decoded));
    if (n < 0) {
        d->frames_bad_cobs++;
        return false;
    }
    if ((size_t)n < DL_HEADER_SIZE + DL_CRC_SIZE) {
        d->frames_too_short++;
        return false;
    }

    size_t body = (size_t)n - DL_CRC_SIZE;
    if (crc32_ieee(d->decoded, body) != wire_get_u32(d->decoded + body)) {
        d->frames_bad_crc++;
        return false;
    }

    if (!dl_header_decode(&out->hdr, d->decoded, DL_HEADER_SIZE)) {
        d->frames_too_short++; // unreachable given the length check above
        return false;
    }
    out->payload_len = body - DL_HEADER_SIZE;
    memcpy(out->payload, d->decoded + DL_HEADER_SIZE, out->payload_len);
    d->frames_ok++;
    return true;
}
