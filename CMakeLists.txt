cmake_minimum_required(VERSION 3.13)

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


# Add LittleFS
add_library(littlefs STATIC
    lib/littlefs/lfs.c
    lib/littlefs/lfs_util.c
)


# Add executable for your project
add_executable(SpaceNav ${SRC_FILES})
 
# Link LittleFS with your project
target_link_libraries(SpaceNav
    pico_stdlib       # Link standard Pico libraries
    littlefs          # Link LittleFS
    hardware_spi
)

# Enable USB or UART output if necessary
pico_enable_stdio_usb(SpaceNav 1)
pico_enable_stdio_uart(SpaceNav 0)


# Create the target binaries
pico_add_extra_outputs(SpaceNav)