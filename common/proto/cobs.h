#ifndef COBS_H
#define COBS_H

#include <stdint.h>
#include <stddef.h>

// Consistent Overhead Byte Stuffing: the encoded output never contains
// 0x00, so 0x00 can delimit frames on a byte stream. The delimiter itself
// is not part of these functions' input or output.

// Worst-case encoded size for `n` input bytes.
#define COBS_MAX_ENCODED(n) ((n) + ((n) / 254) + 1)

// Returns the encoded length, or 0 if `cap` is too small.
size_t cobs_encode(const uint8_t *in, size_t len, uint8_t *out, size_t cap);

// Returns the decoded length, or -1 if the input is malformed (contains
// 0x00, or a code byte runs past the end) or doesn't fit `cap`.
int cobs_decode(const uint8_t *in, size_t len, uint8_t *out, size_t cap);

#endif
