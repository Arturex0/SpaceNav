#ifndef MSC_DEVICE_H
#define MSC_DEVICE_H

#include <stdbool.h>

// Whether the flight log may be exposed as a USB drive right now. Only
// enable it while nothing is writing to the log - the host reads the
// flash unsynchronized. Off by default; safe to call from core0 at any
// time (the MSC callbacks run on core1 and just read the flag).
void msc_device_set_enabled(bool enabled);

// The log's sessions changed (deleted, formatted): the host is told the
// medium changed so it re-reads the directory. Safe from core0.
void msc_device_media_changed(void);

#endif
