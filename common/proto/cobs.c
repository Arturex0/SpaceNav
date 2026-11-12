#include "cobs.h"

size_t cobs_encode(const uint8_t *in, size_t len, uint8_t *out, size_t cap) {
    if (cap == 0) return 0;

    size_t code_pos = 0;   // where the current block's code byte goes
    size_t o = 1;          // next output position
    uint8_t code = 1;      // 1 + bytes in the current block

    for (size_t i = 0; i < len; i++) {
        if (in[i] == 0) {
            out[code_pos] = code;
            code_pos = o++;
            code = 1;
        } else {
            if (o >= cap) return 0;
            out[o++] = in[i];
            code++;
        }

        if (code == 0xFF) {
            // A full 254-byte block. Only start a new one if more input
            // follows - otherwise the final code byte below closes it.
            out[code_pos] = code;
            if (i + 1 < len) {
                code_pos = o++;
                code = 1;
            } else {
                return o;
            }
        }

        if (code_pos >= cap || o > cap) return 0;
    }

    out[code_pos] = code;
    return o;
}

int cobs_decode(const uint8_t *in, size_t len, uint8_t *out, size_t cap) {
    size_t i = 0;
    size_t o = 0;

    while (i < len) {
        uint8_t code = in[i++];
        if (code == 0) return -1;

        for (uint8_t k = 1; k < code; k++) {
            if (i >= len || in[i] == 0) return -1;
            if (o >= cap) return -1;
            out[o++] = in[i++];
        }

        // An implicit zero follows every block except a full one (0xFF)
        // and the last block of the input.
        if (code != 0xFF && i < len) {
            if (o >= cap) return -1;
            out[o++] = 0;
        }
    }

    return (int)o;
}
