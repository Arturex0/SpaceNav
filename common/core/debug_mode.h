#ifndef DEBUG_MODE_H
#define DEBUG_MODE_H

#include <stdint.h>
#include <stdbool.h>

// Bitmask of independently-toggleable debug/config-mode features, same
// convention as health.h's fault_flag_t - add a bit here per new debug
// item rather than giving each one its own standalone flag/setter
// scattered across subsystems. Each subsystem checks the bit it cares
// about directly with debug_mode_is_enabled(); this module only tracks
// state, it has no idea what GNSS_FORWARD actually does.
typedef enum {
    DEBUG_NONE         = 0,
    DEBUG_GNSS_FORWARD = 1u << 0, // raw NMEA sentences forwarded to USB CDC
} debug_flag_t;

void debug_mode_enable(debug_flag_t flag);
void debug_mode_disable(debug_flag_t flag);
void debug_mode_disable_all(void);
bool debug_mode_is_enabled(debug_flag_t flag);

// Turns on whichever debug items should be active by default while in
// CONFIG_MODE. Called once on entering it (see mode_manager.c) - this is
// the one place to edit when a new debug item should also default on.
void debug_mode_enable_config_defaults(void);

#endif
