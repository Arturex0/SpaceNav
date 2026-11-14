# Code shared by every firmware. These are INTERFACE libraries (the
# pico-sdk convention): their sources compile as part of each firmware
# that links them, with that firmware's own compile definitions - which is
# how one usb_descriptors.c / tusb_config.h serves three different USB
# identities (SPACENAV_USB_PRODUCT / SPACENAV_USB_PID / SPACENAV_USB_MSC).

# Health/fault tracking, CRC32, debug flags, the event log interface.
add_library(spacenav_core INTERFACE)
target_sources(spacenav_core INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/core/crash_report.c
    ${CMAKE_CURRENT_LIST_DIR}/core/crc32.c
    ${CMAKE_CURRENT_LIST_DIR}/core/debug_mode.c
    ${CMAKE_CURRENT_LIST_DIR}/core/health.c
    ${CMAKE_CURRENT_LIST_DIR}/core/sha256.c
)
target_include_directories(spacenav_core INTERFACE ${CMAKE_CURRENT_LIST_DIR}/core)
target_link_libraries(spacenav_core INTERFACE
    spacenav_usb
    pico_stdlib
    hardware_watchdog
)

# event_log_write() that drops everything - for boards with no persistent
# log. Boards that have one provide their own implementation instead.
add_library(spacenav_event_log_null INTERFACE)
target_sources(spacenav_event_log_null INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/core/event_log_null.c
)
target_link_libraries(spacenav_event_log_null INTERFACE spacenav_core)

# USB device stack on core1: CDC console (cdc_printf), command-line queue,
# descriptors. Each firmware implements usb_command_handle_line().
add_library(spacenav_usb INTERFACE)
target_sources(spacenav_usb INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/usb/cdc_device.c
    ${CMAKE_CURRENT_LIST_DIR}/usb/usb_command.c
    ${CMAKE_CURRENT_LIST_DIR}/usb/usb_descriptors.c
    ${CMAKE_CURRENT_LIST_DIR}/usb/usb_device.c
)
target_include_directories(spacenav_usb INTERFACE ${CMAKE_CURRENT_LIST_DIR}/usb)
target_link_libraries(spacenav_usb INTERFACE
    tinyusb_device
    pico_stdlib
    pico_multicore
    pico_util          # queue_t, used for the cross-core cdc/command queues
    pico_unique_id     # per-board USB serial number
    pico_flash         # core1 lockout so core0 can write flash (flash_safe_execute)
)

# SX127x driver + link layer + bench-test harness. Identical on every
# firmware, so the flight computer and its receivers can't disagree on
# modem settings.
add_library(spacenav_radio INTERFACE)
target_sources(spacenav_radio INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/radio/sx127x.c
    ${CMAKE_CURRENT_LIST_DIR}/radio/radio.c
    ${CMAKE_CURRENT_LIST_DIR}/radio/radio_test.c
)
target_include_directories(spacenav_radio INTERFACE ${CMAKE_CURRENT_LIST_DIR}/radio)
target_link_libraries(spacenav_radio INTERFACE
    spacenav_core
    spacenav_usb
    spacenav_proto     # radio_test.c sends/decodes protocol TEST frames
    pico_stdlib
    hardware_gpio
    hardware_spi
)

# Protocol codecs (docs/protocols.md). generated/ is written by
# tools/protogen from schema/ - never edit those files by hand.
add_library(spacenav_proto INTERFACE)
target_sources(spacenav_proto INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/proto/generated/rl_msgs.c
    ${CMAKE_CURRENT_LIST_DIR}/proto/generated/dl_msgs.c
    ${CMAKE_CURRENT_LIST_DIR}/proto/generated/lg_msgs.c
    ${CMAKE_CURRENT_LIST_DIR}/proto/radio_frame.c
    ${CMAKE_CURRENT_LIST_DIR}/proto/cobs.c
    ${CMAKE_CURRENT_LIST_DIR}/proto/dl_framing.c
    ${CMAKE_CURRENT_LIST_DIR}/proto/command_auth.c
)
target_include_directories(spacenav_proto INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/proto
    ${CMAKE_CURRENT_LIST_DIR}/proto/generated
)
target_link_libraries(spacenav_proto INTERFACE spacenav_core)

# Device link (binary USB protocol on CDC 1). device_link.c is used by
# every firmware; radio_service.c only by the ground devices.
add_library(spacenav_link INTERFACE)
target_sources(spacenav_link INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/link/device_link.c
)
target_include_directories(spacenav_link INTERFACE ${CMAKE_CURRENT_LIST_DIR}/link)
target_link_libraries(spacenav_link INTERFACE
    spacenav_proto
    spacenav_usb
    spacenav_core
    pico_stdlib
    pico_unique_id
    pico_bootrom       # reset_usb_boot() for ENTER_BOOTLOADER
    hardware_watchdog  # watchdog_reboot() for REBOOT
)

add_library(spacenav_radio_service INTERFACE)
target_sources(spacenav_radio_service INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/link/radio_service.c
)
target_link_libraries(spacenav_radio_service INTERFACE
    spacenav_link
    spacenav_radio
)
