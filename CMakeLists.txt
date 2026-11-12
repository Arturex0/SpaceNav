cmake_minimum_required(VERSION 3.19)

# Initialize the SDK
include(pico_sdk_import.cmake)

# Project name
project(SpaceNav)

# Initialize the Raspberry Pi Pico SDK
pico_sdk_init()

# Three firmware images share one codebase:
#   firmware/flight    -> spacenav_flight.uf2    flight computer (SpaceNav PCB)
#   firmware/modem     -> spacenav_modem.uf2     ground USB radio modem (Pico + RFM96W)
#   firmware/handheld  -> spacenav_handheld.uf2  handheld recovery receiver (SpaceNav PCB)
#
# common/          board-independent code every firmware shares (core, usb, radio)
# boards/spacenav/ drivers for the SpaceNav PCB (flight + handheld)
# lib/             third-party submodules

# Third-party libraries - plain static libraries with no board dependencies.
add_library(littlefs STATIC
    lib/littlefs/lfs.c
    lib/littlefs/lfs_util.c
)
target_include_directories(littlefs PUBLIC lib/littlefs)

add_library(minmea STATIC
    lib/minmea/minmea.c
)
target_include_directories(minmea PUBLIC lib/minmea)
target_compile_definitions(minmea PUBLIC timegm=mktime)

add_subdirectory(common)
add_subdirectory(boards/spacenav)

add_subdirectory(firmware/flight)
add_subdirectory(firmware/modem)
add_subdirectory(firmware/handheld)
add_subdirectory(firmware/tracker)
add_subdirectory(firmware/baro_i2c_test)   # bench test image, see its main.c
