# Flight computer firmware (SpaceNav PCB).
add_executable(spacenav_flight
    main.c
    commands.c
    fc_config.c
    telemetry.c
    uplink.c
    mode_manager.c
    armed_alert.c
    sensor_reset.c
    pad_reference.c
    camera_control.c
    config_mode.c
)
target_include_directories(spacenav_flight PRIVATE ${CMAKE_CURRENT_LIST_DIR})

target_compile_definitions(spacenav_flight PRIVATE
    SPACENAV_USB_PRODUCT="SpaceNav Flight"
    SPACENAV_USB_PID=0x4001
)

target_link_libraries(spacenav_flight
    spacenav_board
    spacenav_radio
    spacenav_link
    spacenav_proto
    pico_rand
    hardware_flash
    spacenav_core
    spacenav_usb
    pico_stdlib
    pico_multicore
    pico_sync
    tinyusb_device
    tinyusb_board
    hardware_pwm
    hardware_clocks
)

# stdio is unused - cdc_printf is the console.
pico_enable_stdio_usb(spacenav_flight 0)
pico_enable_stdio_uart(spacenav_flight 0)

pico_add_extra_outputs(spacenav_flight)
