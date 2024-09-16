# SpaceNav Project

**SpaceNav** is an advanced flight computer designed to provide real-time GPS tracking and data logging for space applications. It integrates multiple sensors and communication modules to ensure accurate data collection and efficient transmission from space environments.

## Features

- **Inertial Mesurement Unit (IMU)**
- **1GB NAND Flash Memmory** for data logging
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

- `src/`: Contains all source files
- `include/`: Contains header files
- `build/`: Build artifacts (ignored by git)
