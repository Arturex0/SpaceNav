# Handheld recovery receiver firmware (SpaceNav PCB).
add_executable(spacenav_handheld
    main.c
    commands.c
)
target_include_directories(spacenav_handheld PRIVATE ${CMAKE_CURRENT_LIST_DIR})

target_compile_definitions(spacenav_handheld PRIVATE
    SPACENAV_USB_PRODUCT="SpaceNav Handheld"
    SPACENAV_USB_PID=0x4003
)

target_link_libraries(spacenav_handheld
    spacenav_board
    spacenav_radio
    spacenav_link
    spacenav_radio_service
    spacenav_core
    spacenav_usb
    pico_stdlib
)

pico_enable_stdio_usb(spacenav_handheld 0)
pico_enable_stdio_uart(spacenav_handheld 0)

pico_add_extra_outputs(spacenav_handheld)
