#include "debug_mode.h"

static uint32_t active_flags = DEBUG_NONE;

void debug_mode_enable(debug_flag_t flag) {
    active_flags |= (uint32_t)flag;
}

void debug_mode_disable(debug_flag_t flag) {
    active_flags &= ~(uint32_t)flag;
}

void debug_mode_disable_all(void) {
    active_flags = DEBUG_NONE;
}

bool debug_mode_is_enabled(debug_flag_t flag) {
    return (active_flags & (uint32_t)flag) != 0;
}

void debug_mode_enable_config_defaults(void) {
    debug_mode_enable(DEBUG_GNSS_FORWARD);
}
