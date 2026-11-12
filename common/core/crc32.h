#ifndef CRC32_H
#define CRC32_H

#include <stdint.h>
#include <stddef.h>

// The NAND flight log's CRC (page OOB and metadata). NOTE: for inputs of
// 8 bytes or more this is *not* standard CRC-32 - the slicing step indexes
// the tables for the first word in reverse order. Its output is part of
// the on-flash log format (and tests/crc32_slicing.py mirrors it), so it
// must not change; use crc32_ieee() for anything new.
uint32_t crc32_slicing8(uint32_t crc, const uint8_t *buf, size_t len);

// Standard CRC-32 (IEEE 802.3, reflected, init/xorout 0xFFFFFFFF) - the
// same value as Python's zlib.crc32(). Used by the radio and device link
// protocols.
uint32_t crc32_ieee(const uint8_t *buf, size_t len);

#endif
