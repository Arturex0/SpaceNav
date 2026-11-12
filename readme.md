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

## Documentation

Everything about building, flashing, testing and using the tools is in [docs/](docs/README.md), starting with [docs/README.md](docs/README.md).
