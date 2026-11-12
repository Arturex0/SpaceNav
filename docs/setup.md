# Setup: build, flash, install the tools

This guide gets you from a fresh checkout to boards running the firmware and the `spacenav` command working in your terminal.

## 1. What you need

- **The Raspberry Pi Pico SDK** (version 2.2.0), the ARM GCC toolchain and CMake. These are only needed to build firmware.
- **Python 3.11 or newer.** This is for the `spacenav` tools and the tests.
- A USB cable for each board.

### Installing the firmware toolchain

On macOS (Homebrew):

```bash
brew install cmake
```

```bash
brew install --cask gcc-arm-embedded
```

On Debian/Ubuntu (including Raspberry Pi OS):

```bash
sudo apt install cmake gcc-arm-none-eabi libnewlib-arm-none-eabi libstdc++-arm-none-eabi-newlib
```

Get the Pico SDK once, somewhere outside this repository:

```bash
git clone --branch 2.2.0 https://github.com/raspberrypi/pico-sdk.git
```

```bash
cd pico-sdk && git submodule update --init
```

Tell CMake where it is. Put this line in `~/.zshrc` (macOS) or `~/.bashrc` (Linux), with the real path, then open a new terminal:

```bash
export PICO_SDK_PATH=/path/to/pico-sdk
```

## 2. Build the firmware

From the repository root:

```bash
mkdir -p build && cd build && cmake .. && make -j8
```

The first build takes a few minutes because it also builds `picotool`. Afterwards you'll have:

| File | Flash it onto |
|---|---|
| `build/firmware/flight/spacenav_flight.uf2` | the flight computer (SpaceNav board) |
| `build/firmware/modem/spacenav_modem.uf2` | the modem (Raspberry Pi Pico + RFM96W) |
| `build/firmware/handheld/spacenav_handheld.uf2` | a handheld (second SpaceNav board) |
| `build/firmware/tracker/spacenav_tracker.uf2` | the antenna tracker's motion controller (Pico + 2× TMC2209), see [tracker.md](tracker.md) |

Boards plugged into the ground station Pi are flashed from your Mac with `tools/gs_flash.sh flight|modem|handheld|tracker` ([ground-station.md](ground-station.md#flashing-boards-on-the-pi)).

To rebuild after a change, run `make -j8` in `build/` again. If you added a new source file, run `cmake ..` first.

### Wiring the modem

Wire the RFM96W breakout to the Pico like this. These are the same pins the SpaceNav board uses:

| RFM96W pin | Pico GPIO |
|---|---|
| MISO | GP16 |
| NSS / CS | GP17 |
| SCK | GP18 |
| MOSI | GP19 |
| RESET | GP20 |
| DIO0 | GP6 |
| DIO1 | GP7 |
| VIN / 3.3 V | 3V3(OUT) |
| GND | GND |

**Always attach an antenna before powering a radio.** The boards transmit on their own at boot and every second afterwards.

## 3. Flash a board

**Method A, drag and drop (always works):**

1. Hold the board's **BOOTSEL** button while plugging in USB.
2. A drive called **RPI-RP2** appears.
3. Copy the right `.uf2` file onto it.
4. The board reboots into the new firmware on its own, and the drive disappears.

**Method B, without touching the board.** This only works once it already runs SpaceNav firmware:

```bash
spacenav bootloader --device modem
```

That reboots the board into the same RPI-RP2 drive mode. Copy the `.uf2` as in method A, or load it with picotool:

```bash
build/_deps/picotool/picotool load -x build/firmware/modem/spacenav_modem.uf2
```

## 4. Install the `spacenav` command

`spacenav` is a Python program in `ground/`. It becomes a command in your terminal only once it's installed. Install it into a *virtual environment* inside the repository, so it doesn't touch your system Python. Do this once, from the repository root:

```bash
python3 -m venv .venv
```

```bash
.venv/bin/python -m pip install -e "ground[serial]"
```

The `-e` ("editable") means the command always runs the code currently in `ground/`. Pulling new changes needs no reinstall. `[serial]` also installs `pyserial`, which is needed to talk to hardware.

**Every time you open a new terminal**, activate the environment before using `spacenav`:

```bash
source .venv/bin/activate
```

Your prompt then starts with `(.venv)`, and this works:

```bash
spacenav --help
```

Type `deactivate` to leave the environment. If you'd rather not activate it, call the program by its full path:

```bash
.venv/bin/spacenav ports
```

**For the desktop app** ([app.md](app.md)), install the `[gui]` extra as well. It adds Qt (PySide6), pyqtgraph and numpy, a few hundred MB:

```bash
.venv/bin/python -m pip install -e "ground[serial,gui]"
```

That also installs the `spacenav-app` command next to `spacenav`.

**Running without installing at all** (pyserial must be installed in whatever Python you use):

```bash
PYTHONPATH=ground python3 -m spacenav_ground.cli ports
```

## 5. Find the serial ports

With boards plugged in:

```bash
spacenav ports
```

```
flight    console  /dev/cu.usbmodem14301   (serial E462D4404F3A1123)
flight    link     /dev/cu.usbmodem14303   (serial E462D4404F3A1123)
modem     console  /dev/cu.usbmodem1423201 (serial E66540F0A3966921)
modem     link     /dev/cu.usbmodem1423203 (serial E66540F0A3966921)
```

- The **console** port is the one you open in a terminal program ([console.md](console.md)).
- The **link** port is the one `spacenav` uses. You rarely need to type it: `spacenav` finds it, and with several boards plugged in you pick one with `--device modem` / `--device flight`.
- Port names differ by system: `/dev/cu.usbmodem…` on macOS, `/dev/ttyACM…` on Linux, `COM…` on Windows.
- **Linux:** if you get "permission denied", add yourself to the `dialout` group with `sudo usermod -aG dialout $USER`, then log out and back in.

## 6. Open a board's console

pyserial, installed in step 4, includes a small terminal program:

```bash
python -m serial.tools.miniterm /dev/cu.usbmodem14301
```

Use the **console** port from `spacenav ports`. Type a command, for example `RADIO STATUS`, and press Enter. Quit with **Ctrl-]**. Any other serial terminal works too: `screen /dev/cu.usbmodem14301` (quit with Ctrl-A then K), PuTTY, or the Arduino serial monitor. The baud rate setting doesn't matter for these USB ports.

Next: [bench-test.md](bench-test.md) to check that everything works.
