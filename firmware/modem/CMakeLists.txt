# Ground USB radio modem firmware (Raspberry Pi Pico + RFM96W).
add_executable(spacenav_modem
    main.c
    commands.c
)
target_include_directories(spacenav_modem PRIVATE ${CMAKE_CURRENT_LIST_DIR})

# CDC only - no storage on this board, so SPACENAV_USB_MSC stays off.
target_compile_definitions(spacenav_modem PRIVATE
    SPACENAV_USB_PRODUCT="SpaceNav Modem"
    SPACENAV_USB_PID=0x4002
)

target_link_libraries(spacenav_modem
    spacenav_radio
    spacenav_link
    spacenav_radio_service
    spacenav_core
    spacenav_usb
    spacenav_event_log_null
    pico_stdlib
)

pico_enable_stdio_usb(spacenav_modem 0)
pico_enable_stdio_uart(spacenav_modem 0)

pico_add_extra_outputs(spacenav_modem)
