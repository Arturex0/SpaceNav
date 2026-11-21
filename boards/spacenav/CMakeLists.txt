# Drivers for the SpaceNav PCB - used by both the flight and handheld
# firmware. INTERFACE for the same reason as common/: sources compile with
# the linking firmware's own definitions.
add_library(spacenav_board INTERFACE)
target_sources(spacenav_board INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/baro.c
    ${CMAKE_CURRENT_LIST_DIR}/battery.c
    ${CMAKE_CURRENT_LIST_DIR}/bno055.c
    ${CMAKE_CURRENT_LIST_DIR}/bno055_support.c
    ${CMAKE_CURRENT_LIST_DIR}/buzzer.c
    ${CMAKE_CURRENT_LIST_DIR}/buzzer_chimes.c
    ${CMAKE_CURRENT_LIST_DIR}/camera.c
    ${CMAKE_CURRENT_LIST_DIR}/event_log_flash.c
    ${CMAKE_CURRENT_LIST_DIR}/flash_driver.c
    ${CMAKE_CURRENT_LIST_DIR}/gnss.c
    ${CMAKE_CURRENT_LIST_DIR}/imu.c
    ${CMAKE_CURRENT_LIST_DIR}/led.c
    ${CMAKE_CURRENT_LIST_DIR}/log.c
    ${CMAKE_CURRENT_LIST_DIR}/log_store.c
    ${CMAKE_CURRENT_LIST_DIR}/ms5611.c
    ${CMAKE_CURRENT_LIST_DIR}/msc_device.c
    ${CMAKE_CURRENT_LIST_DIR}/spacenav_board.c
    ${CMAKE_CURRENT_LIST_DIR}/status_indicator.c
)
target_include_directories(spacenav_board INTERFACE ${CMAKE_CURRENT_LIST_DIR})

# The board's NAND flight log is exposed as a USB drive (msc_device.c).
target_compile_definitions(spacenav_board INTERFACE SPACENAV_USB_MSC=1)

target_link_libraries(spacenav_board INTERFACE
    spacenav_core
    spacenav_usb
    spacenav_radio     # sx127x_pins_t for SPACENAV_RADIO_PINS
    spacenav_proto     # lg_msgs: flight log records
    minmea
    pico_stdlib
    pico_sync
    hardware_adc
    hardware_gpio
    hardware_spi
    hardware_dma
    hardware_i2c
    hardware_pwm
    hardware_clocks
)
