# SpaceNav documentation

SpaceNav is a rocket flight computer plus the ground equipment that talks to it over LoRa radio. This folder explains how to build it, flash it, test it and use every tool in the repository. You don't need to know the code to follow these guides.

## Start here

| If you want to... | Read |
|---|---|
| Set up your computer, build the firmware and flash a board | [setup.md](setup.md) |
| Check that a flight computer and a modem work together, step by step | [bench-test.md](bench-test.md) |
| Watch a flight and command the rocket in a window with live plots | [app.md](app.md) |
| Build and run the iPhone app, or see its plan | [ios-app.md](ios-app.md), [ios-app-plan.md](ios-app-plan.md) |
| Read the design proposal for the flight computer's navigation (sensor fusion, attitude, GPS, telemetry) | [navigation-plan.md](navigation-plan.md), illustrated with charts and calculators in [navigation-plan.html](navigation-plan.html) (open in a browser) |
| See what has to change in the main loop, sensor sampling and logging before navigation can work (step 0, with measurements) | [sampling-plan.md](sampling-plan.md) |
| See the parts chosen for the V2 board and why: each category, its chips and the supporting parts they need, power and pyro diagrams, current limits, the GPIO map, 3D pictures and a drawing of the board with every part placed, every US seller found for each part with price, stock and tariff, an in-stock alternative where the first choice is out, and which seller to order each part from | [hardware/v2-parts.html](hardware/v2-parts.html) (open in a browser). To change a part or a price, edit the table in [hardware/make_v2_parts.py](hardware/make_v2_parts.py) (parts and DigiKey prices) or [hardware/v2_offers.py](hardware/v2_offers.py) (Mouser, Newark and other sellers); the board drawing follows the layout saved in [../hardware/SpaceNav_V2](../hardware/SpaceNav_V2) and is made by [hardware/v2_board.py](hardware/v2_board.py), which stops if two parts overlap. Then run `python3 docs/hardware/make_v2_parts.py`, which also writes the order list with exact order codes, [hardware/v2-bom.csv](hardware/v2-bom.csv); add a file name (`python3 docs/hardware/make_v2_parts.py parts.xlsx`, needs `pip install openpyxl`) to also write the spreadsheet |
| Move parts around on the V2 board, see it in 3D, or open it in KiCad 10: every part of the board placed at its real size, no schematic or traces yet, with a page that compares terminal blocks in 3D on the board, with a drag-and-drop layout tool that checks for overlaps and for parts that should sit close together | [../hardware/SpaceNav_V2/README.md](../hardware/SpaceNav_V2/README.md). Start the tool by double-clicking `hardware/SpaceNav_V2/Layout tool.command` (needs KiCad 10 on a Mac) |
| See the logo drafts | [brand/README.md](brand/README.md) |
| Use the `spacenav` command (monitor telemetry, send commands, replay logs) | [spacenav-cli.md](spacenav-cli.md) |
| Connect to the ground station Pi, its Wi-Fi network, update its software | [ground-station.md](ground-station.md) |
| Use, configure or troubleshoot the ground station service (recording, commands, clock, pointing) | [ground-station-service.md](ground-station-service.md) |
| Wire, set up, calibrate and use the antenna tracker (Pico + TMC2209 drivers) | [tracker.md](tracker.md) |
| Type commands into a board's serial console (`RADIO ...`, `CONFIG ...`, `MODE ...`) | [console.md](console.md) |
| Understand what the LED and buzzer are telling you | [console.md](console.md#status-led-and-buzzer) |
| Replay a flight in 3D, look at every sensor, trim a log to just the flight | [log-viewer.md](log-viewer.md) |
| Plot a flight log on a map, or inspect log files | [log-tools.md](log-tools.md) |
| Change the radio/USB protocol, run the tests, or work on the code | [developer-tools.md](developer-tools.md) |
| Read the exact wire format of every radio and USB message | [protocols.md](protocols.md) |

## The pieces

```
 Flight computer ──LoRa 434 MHz──► Modem ──USB──► your computer (spacenav-app or the spacenav command)
 (SpaceNav board)                  (Pico + RFM96W)
                                   or a Handheld (a second SpaceNav board)
```

There are four firmwares, built from this one repository:

| Firmware | Runs on | What it does |
|---|---|---|
| **flight** | The SpaceNav board in the rocket | Reads the sensors, logs to flash, sends telemetry, accepts radio commands while on the ground |
| **modem** | A Raspberry Pi Pico wired to an RFM96W radio | A USB radio for your computer or the ground station: forwards everything it hears and sends your commands |
| **handheld** | A second SpaceNav board | A portable receiver. For now it behaves like a modem; screen, compass and logging come later. |
| **tracker** | A Raspberry Pi Pico with two TMC2209 stepper drivers | The antenna tracker's motion controller, on the ground station Pi's USB ([tracker.md](tracker.md)) |

**Every board shows up on USB as two serial ports:**

- **Console:** plain text, for people. Debug messages appear here, and you type commands such as `RADIO STATUS`. See [console.md](console.md).
- **Link:** binary, for software. The ground app, the `spacenav` command and the future ground station talk to this one. See [spacenav-cli.md](spacenav-cli.md).

`spacenav ports` tells you which port is which.

## Three kinds of commands: which goes where

| | **`spacenav` commands** | **Console commands** | **Radio commands** |
|---|---|---|---|
| What they look like | `spacenav log info FLT00012.BIN`, `spacenav monitor`, `spacenav command ... arm` | `LOG LIST`, `RADIO STATUS`, `CONFIG VEHICLE 2` (upper case) | `ping`, `arm`, `disarm`, `locate on`, `reboot`, ... |
| Where you type them | Your computer's terminal | A serial terminal (`picocom`, `miniterm`) open on a board's **console** port | `spacenav command <name>` in your terminal, or the buttons in the desktop / iPhone app |
| What they reach | Programs on your computer; boards on USB through their **link** port | Only the board that terminal is plugged into | The rocket, over LoRa, through a modem or the ground station; signed with your key |
| Works in flight | Yes (monitoring) | The board is in the rocket: no | Yes, within each command's allowed states |
| Full list | [spacenav-cli.md](spacenav-cli.md) | [console.md](console.md) | [spacenav-cli.md#spacenav-command](spacenav-cli.md#spacenav-command) (protocol: [protocols.md 1.11](protocols.md#111-commands)) |

So: managing the flight log (`LOG ...`), settings (`CONFIG ...`) and bench tools (`RADIO ...`, `MODE ...`) are console commands, typed with the board on USB. Arming, locating and anything you do with the rocket on the pad or after landing are radio commands. Reading logs on your computer, watching telemetry and sending radio commands are `spacenav` commands.

## All the tools at a glance

| Tool | What it's for | Guide |
|---|---|---|
| `spacenav-app` | The desktop ground app: live plots, vehicle dashboard, link quality, command buttons, recording and replay, for every device type | [app.md](app.md) |
| `spacenav-viewer` | The flight log viewer: the flight in 3D over satellite imagery and terrain, playback, rocket attitude, synchronised charts, flight summary, trimming and converting logs | [log-viewer.md](log-viewer.md) |
| SpaceNav for iPhone (`ios/`) | The iPhone app: connects to the ground station over Wi-Fi (in development) | [ios-app.md](ios-app.md) |
| `spacenav ports` | List connected SpaceNav boards and their serial ports | [spacenav-cli.md](spacenav-cli.md#spacenav-ports) |
| `spacenav info` | Identify a board and show its status | [spacenav-cli.md](spacenav-cli.md#spacenav-info) |
| `spacenav monitor` | Show every telemetry frame the modem hears, optionally recording it | [spacenav-cli.md](spacenav-cli.md#spacenav-monitor) |
| `spacenav command` | Send a signed command to the rocket: ping, arm, disarm, locate buzzer... | [spacenav-cli.md](spacenav-cli.md#spacenav-command) |
| `spacenav monitor --key-file` | Watch telemetry and type commands in the same window | [spacenav-cli.md](spacenav-cli.md#sending-commands-from-the-monitor) |
| `spacenav linktest` | Ping the rocket repeatedly to check that commands get through | [spacenav-cli.md](spacenav-cli.md#spacenav-linktest) |
| `spacenav log` | Read the flight computer's binary flight logs (`FLTnnnnn.BIN`): summary, or export to text / CSV | [spacenav-cli.md](spacenav-cli.md#spacenav-log), [log-tools.md](log-tools.md) |
| `spacenav keygen` | Create the secret key that commands are signed with | [spacenav-cli.md](spacenav-cli.md#spacenav-keygen) |
| `spacenav replay` | Play back a recorded session | [spacenav-cli.md](spacenav-cli.md#spacenav-replay) |
| `spacenav bootloader` | Reboot a board into USB flashing mode | [spacenav-cli.md](spacenav-cli.md#spacenav-bootloader) |
| `spacenav reboot` | Restart a board on USB (flight computer: STANDBY only), or a ground station's modem, tracker or service | [spacenav-cli.md](spacenav-cli.md#spacenav-reboot) |
| Console commands | Configure and test a board by hand | [console.md](console.md) |
| `log_analyzer/gps_trajectory.py` | Plot and animate the GPS track of a flight log | [log-tools.md](log-tools.md) |
| `log_analyzer/gps_map.py` | Show a flight log on a satellite map, in 2D and interactive 3D | [log-tools.md](log-tools.md) |
| `tests/meta_read.py`, `tests/crc32*.py` | Inspect raw flash dumps, regenerate CRC tables | [log-tools.md](log-tools.md#flash-and-crc-helper-scripts) |
| `tools/protogen/protogen.py` | Regenerate the protocol code after editing `schema/` | [developer-tools.md](developer-tools.md#protocol-generator) |
| `spacenav-station` | The ground station service on the Pi: owns the modem, records, serves laptops on port 8765 | [ground-station-service.md](ground-station-service.md) |
| `spacenav ... --station ADDRESS` | Monitor, command, linktest or info through the ground station instead of a USB modem | [spacenav-cli.md](spacenav-cli.md#through-a-ground-station) |
| `tools/gs_sync.sh` | Copy this repository to the ground station Pi and reinstall the ground software there | [ground-station.md](ground-station.md#updating-the-software-on-the-pi) |
| `tools/gs_flash.sh` | Flash a board plugged into the ground station Pi (tracker, flight, modem, handheld) | [ground-station.md](ground-station.md#flashing-boards-on-the-pi) |
| Tracker panel (app) | Control and calibrate the antenna tracker, follow a vehicle | [app.md](app.md#tracker-panel), [tracker.md](tracker.md) |
| Tracker console (`STATUS`, `PROBE`, `REG`, `PINTEST`) | Check the tracker's drivers and wiring by hand | [tracker.md](tracker.md#using-it) |
| `BATT` (console) | Show the flight computer's battery voltage | [console.md](console.md#batt-battery-voltage) |
| `BARO` (console) | Show the barometer's pressure, temperature and altitude above the pad | [console.md](console.md#baro-barometer) |
| `make -C tests/host` and the Python tests | Run the automated tests (no hardware needed) | [developer-tools.md](developer-tools.md#running-the-tests) |

## Current limitations

- **No vertical speed yet.** Barometric altitude above the pad is measured (MS5611), but vertical speed waits for the navigation filter ([navigation-plan.md](navigation-plan.md)) and always reads "unknown".
- **No low-battery warning yet.** The battery voltage is measured and sent, but nothing acts on it: there's no fault for a low battery, and the recovery beacon doesn't slow down to save power.
- **Attitude isn't sent yet.** The BNO055 runs in raw-sensor mode on purpose: its built-in fusion wasn't designed for rocket flight. The attitude fields stay at "unknown" (all zeros) until an onboard filter, such as a Kalman filter, exists.
- **No automatic launch, apogee or landing detection yet.** Flight states change only when you arm or disarm over the radio, or force them with the bench-only `MODE` console command.
