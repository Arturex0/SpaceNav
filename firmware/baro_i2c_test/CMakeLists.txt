# Bench test image: MS5611 in I2C mode on the SPI wiring (see main.c).
# Not a product firmware - flash spacenav_flight.uf2 back afterwards.
add_executable(spacenav_baro_i2c_test
    main.c
    ${CMAKE_SOURCE_DIR}/boards/spacenav/ms5611.c   # PROM CRC + compensation maths only
)
target_include_directories(spacenav_baro_i2c_test PRIVATE ${CMAKE_SOURCE_DIR}/boards/spacenav)

# Same USB identity as the flight computer, so the ground tools find it.
target_compile_definitions(spacenav_baro_i2c_test PRIVATE
    SPACENAV_USB_PRODUCT="SpaceNav Flight"
    SPACENAV_USB_PID=0x4001
)

target_link_libraries(spacenav_baro_i2c_test
    spacenav_link
    spacenav_core
    spacenav_usb
    spacenav_event_log_null
    pico_stdlib
    pico_bootrom
    hardware_gpio
    hardware_spi
)

pico_enable_stdio_usb(spacenav_baro_i2c_test 0)
pico_enable_stdio_uart(spacenav_baro_i2c_test 0)

pico_add_extra_outputs(spacenav_baro_i2c_test)
