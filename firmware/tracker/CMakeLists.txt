# Antenna tracker motion controller firmware (Raspberry Pi Pico + 2x TMC2209).
add_executable(spacenav_tracker
    main.c
    commands.c
    tracker.c
    stepper.c
    motion_plan.c
    tmc2209.c
)
target_include_directories(spacenav_tracker PRIVATE ${CMAKE_CURRENT_LIST_DIR})
pico_generate_pio_header(spacenav_tracker ${CMAKE_CURRENT_LIST_DIR}/tmc_uart.pio)

target_compile_definitions(spacenav_tracker PRIVATE
    SPACENAV_USB_PRODUCT="SpaceNav Tracker"
    SPACENAV_USB_PID=0x4004
)

target_link_libraries(spacenav_tracker
    spacenav_link
    spacenav_proto
    spacenav_core
    spacenav_usb
    spacenav_event_log_null
    pico_stdlib
    pico_flash
    hardware_pio
    hardware_timer
    hardware_flash
)

pico_enable_stdio_usb(spacenav_tracker 0)
pico_enable_stdio_uart(spacenav_tracker 0)

pico_add_extra_outputs(spacenav_tracker)
