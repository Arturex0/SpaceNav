# SpaceNav Project

**SpaceNav** is an advanced flight computer designed to provide real-time GPS tracking and data logging for space applications. It integrates multiple sensors and communication modules to ensure accurate data collection and efficient transmission from space environments.

## Features

- **Inertial Mesurement Unit (IMU)**
- **512MB NAND Flash Memmory** for data logging
- **Barometric Pressure Sensor** for altitude tracking
- **LoRa RM96 Radio** for long range communication
- **Skytraq GPS Module** for precise location tracking
- **Buzzer** for audatory alerts
- **RGB LED** for status indication
- **Programable Button** for user interaction

## How To build:

1. **Install CMake and GCC Toolchain**:

```bash
sudo apt install cmake gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-newlib
```

2. **Clone the Pico SDK**:

```bash
git clone https://github.com/raspberrypi/pico-sdk.git
```

3. **Initalize Submodules**:

```bash
cd pico-sdk
git submodule update --init
```

4. **Set PICO_SDK_PATH enviroment variable**:

```bash
echo 'export PICO_SDK_PATH=$(pwd)' >> ~/.bashrc
```

```bash
echo 'export PICO_SDK_PATH=$(pwd)' >> ~/.zshrc
```

5. **Apply the changes to the enviroment**:

```bash
source ~/.bashrc
```

```bash
source ~/.zshrc
```

6. **Run CMake and Build from the `buid/` directory**:

```bash
cmake..
make
```

## Project Structure

One codebase builds three firmware images:

| Firmware | Hardware | Output |
|---|---|---|
| `firmware/flight/` | SpaceNav PCB - the flight computer | `build/firmware/flight/spacenav_flight.uf2` |
| `firmware/modem/` | Raspberry Pi Pico + RFM96W - USB radio for the ground station | `build/firmware/modem/spacenav_modem.uf2` |
| `firmware/handheld/` | SpaceNav PCB - handheld recovery receiver | `build/firmware/handheld/spacenav_handheld.uf2` |

- `common/`: board-independent code shared by every firmware
  - `core/`: health/fault tracking, CRC32, debug flags, event log interface
  - `usb/`: USB CDC console, command queue, descriptors (core1)
  - `radio/`: SX127x driver, radio link layer, bench-test commands
- `boards/spacenav/`: drivers for the SpaceNav PCB (flash, log, GNSS, IMU, LED, buzzer, USB drive), shared by flight and handheld
- `lib/`: third-party submodules
- `attic/`: retired source files kept for reference (not built)
- `build/`: Build artifacts (ignored by git)

Each firmware lists its source files explicitly in its own `CMakeLists.txt` - a new `.c` file has to be added there (or to the shared library's list) to be built.

## Todo:

1. [ ] Implement RadioLib
2. [ ] Implement BNO055 API
3. [ ] Find a GPS parse
4. [ ] Find a library for MS5611
5. [x] Implement USB MSC device for the 1GB Flash SPI
6. [ ] Find a use case for the extra button
7. [ ] Find a use for the RGB LED
8. [ ] Implement minimum GPS software to test groundStation
9. [ ] Select a frequency on which everything should update
10. [ ] Implement dead reckoning when GPS is lost
11. [ ] Remember to log battery percantage
12. [ ] Make a hand heald radio transreciever with a phone app (arduino, LoRa, bluetooth module, battery)
13. [x] Check how tinyUSB MSC gets implemented. Make a general class for accessing the drive and another one for MSC
14. [x] Replece littleFS with a custom file system to improve perofrmace. Other option is to use FAT32

# Module update rates:

- GPS: 1-20Hz
- BARO: 111-1667Hz
- IMU: 1-100Hz

# Modes of operation

## Config mode - entered by pressing a button on boot

1. Crates a Mass Storade Device with flight data
2. Can modify any configuration

## Standby mode

1. Half duplex communication
2. Can change settings over Radio
3. Transmitts non flight critical info like battery percantage and system health
4. turn on / off camera

## Armed Mode

1. Half duplex communication
2. Runs launch detecton
3. Loggs data to FLASH
4. Unable to modify any settings
5. Can revert to standby mode

## In flight (Ascent) Mode

1. Simplex communication
2. Runs appogee detection
3. Runs optional seconds stage ignition monotoring.

## In flight (Descent) Mode

1. Simplex communication
2. Runs recovery detection
3. Recovery system monitoring parashutes, drouge

## Recovery mode

1. Simplex communication
2. Limits power usadge to minimum
3. Poweres off the GPS module
4. Disables data logging to minimum
5. Disables all sensors
6. Puts LoRa in sleep mode
7. Transmits a packet with current GPS cords every 10s

# Program flow (in flight)

1. Gather raw data (GPS, TIME, IMU, BARO, TEMP)
2. Compute calculations
3. Log data to FLASH
4. Check if 2 seconds have past from the last sent LoRa packet, if so transmit the data
