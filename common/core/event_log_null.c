#include "event_log.h"

// For boards with no persistent log - cdc output is the only record.
void event_log_write(const char *line, size_t len) {
    (void)line;
    (void)len;
}
