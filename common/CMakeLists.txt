# Code shared by every firmware. These are INTERFACE libraries (the
# pico-sdk convention): their sources compile as part of each firmware
# that links them, with that firmware's own compile definitions - which is
# how one usb_descriptors.c / tusb_config.h serves three different USB
# identities (SPACENAV_USB_PRODUCT / SPACENAV_USB_PID / SPACENAV_USB_MSC).

# Health/fault tracking, CRC32, debug flags, the event log interface.
add_library(spacenav_core INTERFACE)
target_sources(spacenav_core INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/core/crc32.c
    ${CMAKE_CURRENT_LIST_DIR}/core/debug_mode.c
    ${CMAKE_CURRENT_LIST_DIR}/core/health.c
)
target_include_directories(spacenav_core INTERFACE ${CMAKE_CURRENT_LIST_DIR}/core)
target_link_libraries(spacenav_core INTERFACE
    spacenav_usb
    pico_stdlib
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
    pico_stdlib
    hardware_gpio
    hardware_spi
)
