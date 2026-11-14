#ifndef MSC_DEVICE_H
#define MSC_DEVICE_H

#include <stdbool.h>
#include <stdint.h>

// Whether the flight log may be exposed as a USB drive right now. Only
// enable it while nothing is writing to the log - the host reads the
// flash unsynchronized. Off by default; safe to call from core0 at any
// time (the MSC callbacks run on core1 and just read the flag).
void msc_device_set_enabled(bool enabled);

// The log's sessions changed (deleted, formatted): the host is told the
// medium changed so it re-reads the directory. Safe from core0.
void msc_device_media_changed(void);

// Flash sector reads served to the computer, reads refused because the
// flash stayed busy (the computer retries), and reads that failed.
void msc_device_stats(uint32_t *reads, uint32_t *busy, uint32_t *failed);

#endif
