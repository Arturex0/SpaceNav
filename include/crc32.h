#ifndef CRC32_H
#define CRC32_H

#include <stdint.h>
#include <stddef.h>

// Compute CRC32 (IEEE 802.3) using slicing-by-8
uint32_t crc32_slicing8(uint32_t crc, const uint8_t *buf, size_t len);

#endif