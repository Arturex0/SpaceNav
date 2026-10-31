#include "event_log.h"
#include "log.h"

#include <stdint.h>

// Only records while a session is open: an event during early boot (e.g.
// a fault found before log_start_new_session() has run) still reaches
// cdc/LED/buzzer through its own module - it just won't have a permanent
// flash record of exactly when it happened.
void event_log_write(const char *line, size_t len) {
    if (!log_is_active()) {
        return;
    }
    log_append((const uint8_t *)line, len);
}
