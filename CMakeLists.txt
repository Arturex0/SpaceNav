cmake_minimum_required(VERSION 3.19)

# Initialize the SDK
include(pico_sdk_import.cmake)

# Project name
project(SpaceNav)

# Initialize the Raspberry Pi Pico SDK
pico_sdk_init()


# Glob all .c files in the src directory
file(GLOB SRC_FILES src/*.c)

# Include directories for header files
include_directories(include)
include_directories(lib/littlefs)  # Add this line to include LittleFS headers
include_directories(lib/minmea)  # Add this line to include minmea headers
# include_directories(lib/pico_sx1276)
# include_directories(lib/pico-bno055/lib/BNO055_driver)


# Add LittleFS
add_library(littlefs STATIC
    lib/littlefs/lfs.c
    lib/littlefs/lfs_util.c
)

add_library(minmea STATIC
    lib/minmea/minmea.c
)

# add_library(pico_bno055
#     lib/pico-bno055/lib/BNO055_driver/bno055.c
#     lib/pico-bno055/lib/BNO055_driver/bno055_support.c
# )


target_compile_definitions(minmea PUBLIC timegm=mktime)


# Add executable for your project
add_executable(SpaceNav ${SRC_FILES})


# Enable USB or UART output if necessary
pico_enable_stdio_usb(SpaceNav 0)
pico_enable_stdio_uart(SpaceNav 0)
 
# Link LittleFS with your project
target_link_libraries(SpaceNav
    pico_stdlib       # Link standard Pico libraries
    hardware_gpio
    littlefs          # Link LittleFS
    minmea
    hardware_spi
    hardware_i2c
    hardware_pwm
    pico_multicore
    pico_sync
    tinyusb_device
    tinyusb_board

)



# Create the target binaries
pico_add_extra_outputs(SpaceNav)