#ifndef VERSION_H
#define VERSION_H

// One version number for the whole system - every firmware and the ground
// software report it, and links check it on connect.
#define SPACENAV_FW_VERSION_MAJOR 0
#define SPACENAV_FW_VERSION_MINOR 2
#define SPACENAV_FW_VERSION ((SPACENAV_FW_VERSION_MAJOR << 8) | SPACENAV_FW_VERSION_MINOR)

#endif
