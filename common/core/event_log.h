#ifndef EVENT_LOG_H
#define EVENT_LOG_H

#include <stddef.h>

// Where shared modules (health.c, radio.c) record their tagged event
// lines ("FAULT,...", "RADIO,..."), without depending on any particular
// storage. Each firmware links exactly one implementation:
//  - boards/spacenav/event_log_flash.c appends to the NAND flight log
//    while a session is open, and drops the line otherwise.
//  - common/core/event_log_null.c drops everything (boards with no
//    persistent log, e.g. the ground modem).
//
// `line` is a complete line including its trailing '\n'. Must never
// block for long - it's called from the main loop.
void event_log_write(const char *line, size_t len);

#endif
