#!/usr/bin/env python3
"""Build the SpaceNav V2 parts explainer (HTML), order list (CSV) and spreadsheet from one table.

    python3 docs/hardware/make_v2_parts.py              # writes v2-parts.html and v2-bom.csv here
    python3 docs/hardware/make_v2_parts.py parts.xlsx   # also writes the spreadsheet (needs openpyxl)

Built for buying in the United States: US stock, US dollars before sales tax. DigiKey's prices sit
on each part below; Mouser, Newark and restock dates are in v2_offers.py. A part that DigiKey and
Mouser can't deliver within about a week carries an in-stock alternative (alt=) with a spec check.
The order plan picks the cheaper of DigiKey and Mouser per line, counting tariffs.
"""
import csv
import html
import sys
from pathlib import Path
from urllib.parse import quote

import v2_board
from v2_offers import (DIGIKEY_CODE, DIGIKEY_DUE, DIGIKEY_EXTRA, MOUSER as MOUSER_OFFERS, NEWARK,
                       O, OTHER, SHIPPING, SOON)

E = html.escape
DK_SEARCH = "https://www.digikey.com/en/products/result?keywords={}"
DK = "https://www.digikey.com/en/products/detail/"
MOUSER = "https://www.mouser.com/c/?q={}"
SHEET_URL = "https://claude.ai/artifact/1H6v2j9supbd36t16NUgY9"
CHECKED = "23 Dec 2026"
CHECKED_24 = ("1725672", "1725711", "6TPE220MAZB", "EEH-ZK1E101UP", "PMEG3010EJ-QX", "HTSW-103-08-G-D-RA",
              "PCAL6524HEAZ", "AP22653W6-7", "SM06B-GHS-TB", "ERJ-2GE0R00X")   # DigiKey, 24 Dec


def A(mpn, maker, dk1, dk10, stock, fit, change, url=None, q=None):
    """An in-stock alternative. fit: Drop-in, Same function, Board change or Compromise."""
    return dict(mpn=mpn, maker=maker, dk1=dk1, dk10=dk10, stock=stock, fit=fit, change=change,
                dk=url or DK_SEARCH.format(quote(q or mpn)))


def P(key, role, mpn, maker, qty, dk1=None, dk10=None, stock=None, dk=None, q=None,
      parent=None, desc="", why="", sup=(), note="", usd=None, other=None,
      other_name=None, short=None, alt=None):
    q = q or mpn
    return dict(key=key, role=role, mpn=mpn, maker=maker, qty=qty, dk1=dk1, dk10=dk10,
                stock=stock, dk=dk or DK_SEARCH.format(quote(q)),
                mouser=MOUSER.format(quote(q)), q=q, parent=parent, desc=desc, why=why,
                sup=list(sup), note=note, usd=usd, other=other, other_name=other_name,
                short=short or mpn, alt=alt)


# ---------------------------------------------------------------- the parts
CATS = []


def cat(id_, name, h2, why, parts, extra=""):
    for p in parts:
        p["cat"] = name
    CATS.append(dict(id=id_, name=name, h2=h2, why=why, parts=parts, extra=extra))


cat("processor", "Processor",
    "Processor: RP2354B, the RP2350 with its 2 MB of flash inside the package",
    "It keeps the RP2040's toolchain and most of its code, and adds two Cortex-M33 cores "
    "with a hardware floating-point unit for the navigation maths, 520 KB of RAM, and, in the "
    "80-pin B package, 48 GPIO with 8 analog inputs. The 4 in RP2354 means 2 MB of flash "
    "stacked inside, so the external W25Q128 and its six fast traces go away. The firmware is "
    "about 150 KB and already builds for 2 MB. The A4 stepping fixes erratum E9, which "
    "affected GPIO inputs with pull-downs.",
    [
        P("mcu", "Microcontroller, RP2354B", "SC1512(13)-A4", "Raspberry Pi", 1, 1.3, None, 4842,
          DK + "raspberry-pi/SC1512-13-A4/28172155", short="RP2354B",
          desc="QFN-80, 2 × Cortex-M33 at 150 MHz, 520 KB SRAM, 2 MB flash in package, 48 GPIO, A4 stepping",
          why="Two cores let one run the sensor and navigation loop while the other handles "
              "radio, logging and the pyro state machine.",
          sup=["100 nF at every IOVDD and DVDD pin, 4.7 µF at the core regulator's input and output",
               "27 Ω series resistors on USB D+ and D−, 2 × 5.1 kΩ pull-downs on the USB-C CC pins",
               "BOOTSEL button pulls the flash chip-select low through 1 kΩ"],
          note="SC1512(13)-A4 is the order code for the RP2354B, A4 stepping: single chips cut from a 13-inch reel."),
        P("xtal", "12 MHz crystal", "ABM8-272-T3", "Abracon", 1, 0.69, 0.601, 15501,
          parent="mcu", desc="3.2 × 2.5 mm, 10 pF, ±30 ppm",
          why="The crystal Raspberry Pi's own design guide uses.",
          sup=["2 × 15 pF load capacitors and a 1 kΩ series resistor"]),
        P("vreg_l", "Core regulator inductor", "AOTA-B201610S3R3-101-T", "Abracon", 1, 0.21, 0.176, 43381,
          parent="mcu", desc="3.3 µH, 2.1 A, 2016 size",
          why="The RP2350 makes its 1.1 V core supply with an on-chip switcher; this is the inductor the design guide names."),
        P("usbc", "USB-C receptacle", "USB4105-GF-A", "GCT", 1, 0.8, 0.676, 286235,
          DK + "gct/USB4105-GF-A/11198441", parent="mcu", desc="USB 2.0, 16-pin, SMD",
          why="Bench power, flashing and the console."),
        P("usbesd", "USB ESD protection", "USBLC6-2SC6", "STMicroelectronics", 1, 0.54, 0.329, 69547,
          DK + "stmicroelectronics/USBLC6-2SC6/1040559", parent="mcu",
          desc="2-line low-capacitance TVS, SOT-23-6"),
        P("btn", "Buttons (BOOTSEL and user)", "PTS815 SJM 250 SMTR LFS", "C&K", 2, 0.26, 0.23, 83202,
          q="PTS815SJM250SMTRLFS", parent="mcu", desc="4.2 × 3.2 mm SMD tactile switch"),
        P("swd", "SWD debug connector", "SM03B-SRSS-TB", "JST", 1, 0.45, 0.381, 64235,
          parent="mcu", desc="3-pin 1.0 mm JST SH, the Raspberry Pi Debug Probe pinout"),
        P("psram", "8 MB PSRAM (optional)", "APS6404L-3SQR-SN", "AP Memory", 0, short="APS6404L (option)",
          desc="QSPI PSRAM, SOP-8, on the flash bus's second chip-select",
          why="Only if a large in-memory buffer is ever needed.",
          sup=["Needs a free chip-select pin (GPIO 0, 8, 19 or 47); all four are used in the pin map below"],
          note="DigiKey sells it only on a MikroE board; Mouser stocks the chip."),
    ])

cat("inertial", "Inertial sensors",
    "Inertial sensors: two IMUs from different makers, so one flaw can't take out both",
    "The ICM-45686 is the navigation IMU: the lowest gyro noise in its class (3.8 mdps/√Hz), "
    "±4000 dps for spin, ±32 g, an 8 KB FIFO and a clock input, so its samples line up with "
    "the processor's clock. The LSM6DSV320X is the cross-check and the high-g channel: its "
    "second accelerometer reads up to ±320 g, which covers motor ignition and ejection shocks. "
    "Different makers means different MEMS processes and firmware. The gyro's sensitivity to g "
    "matters on a 15 g boost, so measure gyro bias at +1 g and −1 g during the six-position "
    "calibration. No authorized US seller has either IMU in stock today. Newark takes orders for the "
    "LSM6DSV320X with deliveries from 26 Dec, and Mouser expects it on 19 Feb 2027 and the "
    "ICM-45686 on 26 Mar 2027. To build now, the ICM-42686-P and LSM6DSV32X below keep both makers "
    "and both ±4000 dps gyros, and an H3LIS331DL adds the high-g channel. Each substitute fits its "
    "first choice's footprint, so one board takes either pair.",
    [
        P("icm", "Primary IMU", "ICM-45686", "TDK InvenSense", 1, 5.26, 4.525, 0,
          DK + "tdk-invensense/ICM-45686/24374985",
          desc="6-axis, ±32 g, ±4000 dps, 8 KB FIFO, 20-bit FIFO data, clock input",
          why="Low gyro noise and bias drift decide how well attitude holds through coast, when nothing else corrects it.",
          sup=["100 nF on VDD and on VDDIO", "CLKIN from a 32.768 kHz PWM on GPIO25",
               "INT1 to GPIO27; chip-select GPIO9 on the SPI1 sensor bus"],
          alt=A("ICM-42686-P", "TDK InvenSense", None, None, None, "Same function",
                "Same maker, ±32 g, ±4000 dps, clock input and 2.5 × 3 mm LGA-14. Both datasheets put power, SPI, "
                "INT1 and INT2/CLKIN on the same pins. Ground pins 7 and 11, leave 2, 3 and 10 open, and one "
                "footprint takes either chip (this one is 0.1 mm taller). What you give up: gyro noise is 5.3 "
                "against 3.8 mdps/√Hz, drift with temperature about double (±0.01 against ±0.005 °/s per °C), and "
                "the FIFO holds 2 KB instead of 8. Accelerometer noise is the same, 70 µg/√Hz. It has its own "
                "register map, so its own driver. Mouser has only 44: order it first. If it sells out, the "
                "ICM-40609-D is the fallback (Mouser and DigiKey, $5.54), with a ±2000 dps gyro and a 3 × 3 mm "
                "footprint.")),
        P("lsm", "Second IMU, high-g", "LSM6DSV320XTR", "STMicroelectronics", 1, 8.78, 7.602, 0,
          short="LSM6DSV320X",
          desc="6-axis, ±16 g plus ±320 g accelerometers, ±4000 dps gyro, 2.5 × 3 mm LGA-14",
          why="A second, different IMU lets the filter catch one that saturates, sticks or drifts.",
          sup=["100 nF on VDD and on VDDIO", "INT1 to GPIO28; chip-select GPIO15 on SPI1"],
          alt=A("LSM6DSV32XTR", "STMicroelectronics", 6.18, 5.31, 18846, "Same function",
                "The same ST family, package and pin numbers (both datasheets checked), so one footprint takes "
                "either. Its accelerometer reads ±32 g instead of ±16 g plus ±320 g, so the H3LIS331DL below adds "
                "the high-g channel. ±4000 dps, 2.8 mdps/√Hz gyro noise (lower than either TDK part), 80 µg/√Hz, "
                "and a 1.5 KB FIFO that holds 4.5 KB compressed. Keep its OIS channel off to use ±4000 dps. It "
                "replaces the LSM6DSV16X suggested earlier: that one stops at ±16 g, too tight for a 15 g boost.")),
        P("hg", "High-g accelerometer (with the LSM6DSV32X)", "H3LIS331DLTR", "STMicroelectronics", 1,
          12.88, 11.214, 3574, short="H3LIS331DL",
          desc="3-axis ±100/200/400 g, 12-bit, up to 1 kHz, 3 × 3 mm LGA-16",
          why="Only needed while the LSM6DSV320X is unavailable. It reads the ignition and ejection "
              "shocks above the ±32 g of the two IMUs. Coarser than the LSM's high-g channel: 49 mg per "
              "count at ±100 g, 15 mg/√Hz noise and up to ±1 g offset, which is fine for peaks but not "
              "for integrating velocity. Takes the place of the ADXL375 option (none until Feb 2027).",
          sup=["100 nF on Vdd and on Vdd_IO",
               "On I2C1 at 400 kHz beside the pin expander, since no chip-select pin is left; CS tied high selects I2C",
               "Polled at up to 1 kHz"],
          note="Leave it off once the LSM6DSV320X is available."),
        P("evicm", "ICM-45686 board, for writing the driver", "EV_ICM-45686", "TDK InvenSense", 0, 36.69, None, 31,
          parent="icm", desc="Evaluation board with a genuine ICM-45686",
          why="The way to get the first-choice chip on the bench now, from an authorized seller."),
        P("evlsm", "LSM6DSV320X board, for writing the driver", "STEVAL-MKI251A", "STMicroelectronics", 0,
          18.82, None, 66, parent="lsm", desc="Adapter board with a genuine LSM6DSV320X, 24-pin DIL",
          why="Same idea for the ST part."),
        P("mmc", "Magnetometer", "MMC5983MA", "Memsic", 1, 3.32, 2.829, 70231,
          DK + "memsic-inc/MMC5983MA/10452795",
          desc="3-axis, 18-bit, SET/RESET, 3 × 3 mm LGA-16",
          why="SET/RESET removes its own offset, so heading doesn't drift with temperature. It sets attitude on the pad and tracks roll in coast.",
          sup=["Decoupling and the SET/RESET capacitor per the datasheet",
               "Read on a timer, so its interrupt pin stays unused; chip-select GPIO31 on SPI1",
               "At least 10 mm from pyro traces, battery wires and the buzzer"]),
        P("sch", "Navigation-grade gyro (optional)", "SCH16T-K10", "Murata", 0, short="SCH16T (option)",
          desc="±2000 dps gyro (bias about 2 °/h) and ±16 g accelerometer, SafeSPI, SOIC-24, about $100",
          why="The upgrade if attitude through a long coast needs to be better than any consumer IMU allows.",
          sup=["Supply and decoupling per the Murata datasheet"],
          note="DigiKey doesn't sell it and Mouser lists only its evaluation board ($87.10). Ask Murata for the chip and its exact order code."),
    ])

cat("baro", "Barometers",
    "Barometers: MS5611 for the full range, BMP581 for low noise near the ground",
    "Two sensors of different kinds (piezo-resistive MS5611, capacitive BMP581) cross-check "
    "apogee and the main-chute altitude. Above about 31 km the air is below the MS5611's "
    "10 mbar floor, and GPS and the inertial sensors take over. V1 had the MS5611's PS pin on "
    "3V3, which selects I2C; V2 ties it low for SPI, and gives each baro its own chip-select "
    "on the sensor bus instead of sharing the radio's.",
    [
        P("ms5611", "Baro, full range", "MS561101BA03-50", "TE Connectivity", 1, 11.56, None, 7719,
          DK + "te-connectivity-measurement-specialties/MS561101BA03-50/5277445", short="MS5611",
          desc="10–1200 mbar, 24-bit, 5 × 3 mm",
          why="Works to about 31 km and is the sensor the V1 firmware already knows.",
          sup=["100 nF; PS pin tied LOW (SPI)", "Chip-select GPIO32 on SPI1",
               "Light-proof foam cover: the die is light-sensitive"]),
        P("bmp581", "Baro, low noise", "BMP581", "Bosch Sensortec", 1, 3.35, 2.855, 230886,
          DK + "bosch-sensortec/BMP581/16036134",
          desc="300–1250 hPa (to about 9 km), capacitive, FIFO, 2 × 2 mm LGA-10",
          why="Lower noise near the ground gives a cleaner main-chute deploy altitude.",
          sup=["100 nF on VDD and on VDDIO", "Chip-select GPIO33 on SPI1", "Foam cover against airflow"]),
    ])

cat("gps", "GPS",
    "GPS: two receivers, because none sold freely works all the way to 100 km",
    "Export rules limit civilian receivers above 18 km and 515 m/s. u-blox applies both limits "
    "together (AND), but adds a hard altitude cap: 80 km on M9 and M10, 50 km on older parts. "
    "On a 100 km flight the rocket is slower than 515 m/s only in the top 14 km or so, about "
    "110 s around apogee, so the apogee receiver must use AND logic with no altitude cap. "
    "Both PPS lines go to the processor, which keeps time to the microsecond.",
    [
        P("maxm10", "GPS, launch to 80 km and recovery", "MAX-M10S-00B", "u-blox", 1, 11.15, None, 16766,
          short="MAX-M10S",
          desc="M10, 10 × 9.7 mm, LNA and SAW filter inside, 80 km altitude cap",
          why="Fast fixes, low power and good sensitivity for the descent and the search on the ground.",
          sup=["UART0 on GPIO0/1, PPS to GPIO6, reset from the pin expander",
               "Antenna feed as a 50 Ω trace to the U.FL"],
          note="No qty-10 price listed."),
        P("skytraq", "GPS, apogee (the V1 receiver)", "S1216F8-BD", "SkyTraq", 1, short="S1216F8-BD",
          other="https://www.skytraq.com.tw/", other_name="SkyTraq",
          desc="Same receiver as V1, 12.2 × 16 mm, up to 20 Hz with BeiDou",
          why="SkyTraq's S1216 datasheet (v0.10) gives the limit as \"Altitude < 18,000m or velocity < 515m/s, not exceeding both\", which is the AND rule this flight needs. The same sheet lists the NMEA altitude field only up to 17,999.9 m, so the fix may hold while the reported height stops. Test both above 18 km with a GPS signal simulator, over coax with attenuators, never radiated.",
          sup=["UART1 on GPIO4/5, PPS to GPIO7, reset from the pin expander",
               "Fallback: Quectel LG290P03AAMD in the same 12.2 × 16 mm size, $81.66 plus a 30% tariff at Mouser, 200 due 19 Jan 2027. Quectel's product page states no altitude limit, so ask about its high-altitude firmware first"],
          note="No US seller has it. SkyTraq's own store has ended the sister S1216F8-GL, and its replacement, the PX1120S, stops at 80 km. Use V1 stock or ask SkyTraq."),
        P("ufl", "U.FL connectors", "U.FL-R-SMT-1(10)", "Hirose", 2, 1.67, 1.417, 421218,
          parent="maxm10", desc="One per GPS antenna",
          why="Rated for only 30 matings, so plug the antennas in once and hold each plug with a dab of "
              "silicone. If they will come off between flights, use MMCX, which is rated for 500."),
        P("gnssant", "GNSS antennas", "2065600100", "Molex", 2, 4.16, None, 2025,
          parent="maxm10", desc="Passive flexible patch, 1575 MHz, 100 mm U.FL cable, adhesive",
          why="Stuck inside a non-conductive section; the receivers' built-in LNA drives it directly.",
          note="Mouser writes the same part as 206560-0100."),
        P("bkp", "GPS backup cell, shared", "MS621FE-FL11E", "Seiko", 1, 2.66, 2.215, 30876, parent="maxm10",
          desc="3 V rechargeable lithium coin, 6.8 mm",
          why="Keeps the time and satellite data between power-ups, for fixes in seconds instead of minutes.",
          sup=["Charged from 3V3 through a resistor and a Schottky diode", "Feeds the backup pin of both receivers, so it runs down sooner than one cell each would"],
          note="Sold as a tray part at DigiKey US."),
    ])

cat("radio", "Radio",
    "Radio: 1 W LoRa on 434 MHz through an SMA, and Bluetooth for setup on the ground",
    "At 100 km the path loss on 434 MHz is about 125 dB, which leaves the 17 dBm SX1276 too "
    "little margin when the antenna points a null at the ground. The E22-400M30S transmits at "
    "30 dBm and hears better through its LNA. Its SX1268 interoperates over the air with the "
    "SX127x ground side (sync word 0x1424 matches 0x12). Its TCXO holds frequency through "
    "temperature swings, which matters at SF11 and 125 kHz. A fore and aft antenna through an "
    "RF switch rated for 1 W, and a circularly polarized ground antenna, fill the overhead null. "
    "Bluetooth is only for configuration: the firmware holds it in reset once the board is armed or "
    "flying, and never accepts an ARM or FIRE command from it.",
    [
        P("e22", "LoRa module, 1 W", "E22-400M30S", "Ebyte", 1, usd=6.71,
          other="https://www.robotshop.com/products/ebyte-e22-400m30s-sx1262-30dbm-spi-12km-ebyte-400mhz-lora-smd-sx1268", other_name="RobotShop",
          desc="SX1268 + power amplifier + LNA + TCXO, 30 dBm, 410–493 MHz, 38.5 × 24 mm",
          why="It draws about 650 mA when transmitting and needs 5 V for full power, so it gets its own rail.",
          sup=["5 V from the second TPS63070", "Chip-select GPIO17 on SPI0; BUSY and DIO1 on GPIO23 and 26; RESET from the pin expander",
               "50 Ω trace from its antenna pad to the SMA, as short as possible, over solid ground",
               "Never transmit without an antenna or a dummy load on the SMA: 1 W reflected back can damage the amplifier"],
          note="Not sold by DigiKey, Mouser or Newark, and LCSC has dropped it. RobotShop US lists it at $6.71 "
               "with tariffs included and 36 in stock, but its site blocks automated reading, so check the page. "
               "Ebyte's own store asks $7.14 and shows it out of stock. In the US, 1 W at 433 MHz needs an amateur radio licence (Technician or higher): "
               "434 MHz is in the 70 cm amateur band, and licence-free transmitters there are limited to very "
               "low power. Ebyte's 915 MHz E22-900M30S can run licence-free under the FCC's Part 15 rules, "
               "but won't talk to the 434 MHz V1 ground station."),
        P("sma", "LoRa antenna connector, SMA", "73251-1153", "Molex", 1, 4.35, 3.695, 9063,
          parent="e22", desc="Edge-mount SMA jack, 50 Ω, the same part as V1",
          why="A threaded coupling can't pop off at ejection, and it takes any common antenna or cable. MMCX is "
              "smaller but only snaps in, and U.FL is rated for 30 matings.",
          note="DigiKey writes the same part as 0732511153."),
        P("match", "LoRa antenna tuning link", "ERJ-2GE0R00X", "Panasonic", 1, 0.10, 0.015, 17944017,
          parent="e22", desc="0 Ω 0402 link between the radio and the SMA, with an empty 0402 spot on each side of it",
          why="The radio and the SMA are both 50 Ω, so nothing more is needed to start. If a network analyzer shows "
              "that the antenna is off once it sits in the airframe, these three spots take the coil and capacitors that correct it."),
        P("inv", "RXEN inverter", "SN74LVC1G04DBVR", "Texas Instruments", 1, 0.19, 0.127, 368659,
          DK + "texas-instruments/SN74LVC1G04DBVR/385716", parent="e22", desc="Single inverter, SOT-23-5",
          why="DIO2 drives TXEN directly and RXEN through the inverter, so the RF switch follows the radio with no extra pin."),
        P("e22cap", "Radio bulk capacitor", "6TPE220MAZB", "Panasonic", 1, 1.97, 1.32, 74472,
          parent="e22", desc="220 µF 6.3 V tantalum polymer, 35 mΩ, 3.5 × 2.8 mm and 2 mm tall, right over the module's supply pins"),
        P("bt", "Bluetooth, for configuration", "ANNA-B412-00B", "u-blox", 1, 8.42, None, 742, short="ANNA-B412",
          desc="Bluetooth LE 5.1 module with its antenna inside, 6.5 × 6.5 mm, 1.7–3.6 V, FCC certified",
          why="It arrives with u-blox's firmware, so the flight computer sees a plain serial port. That can carry the "
              "same settings protocol as USB, from a phone, with the airframe closed. It draws about 1 mA while "
              "connected and 21 mA in short peaks.",
          sup=["Serial at 115200 baud on GPIO24/29, through one of the RP2354B's PIO blocks, because both "
               "hardware UARTs serve the GPS receivers",
               "RESET_N and SWITCH_2 from the pin expander; join ANT to ANT_INT to use the antenna inside",
               "One board corner: 6.5 × 3.5 mm beside it carries only u-blox's antenna strip, no other copper on any layer. "
               "Copy u-blox's layout exactly to keep its FCC approval",
               "100 nF and 4.7 µF on VCC"],
          note="It works through fibreglass but not through carbon fibre or metal. The firmware and the iOS app don't support Bluetooth yet. "
               "Alternative: Microchip RN4871-I/RM140, 9 × 11.5 mm, $9.24 and 8,623 in stock at Mouser."),
    ])

cat("storage", "Storage",
    "Storage: FRAM for state that must survive a reset, NAND for the log",
    "Writing the RP2354B's own flash pauses code running from it on both cores, which is fine "
    "on the bench but not in flight. The NAND writes 2 KB pages and stalls for milliseconds "
    "while it erases a block. FRAM writes at bus speed with no erase and survives 10¹⁵ writes, "
    "so it can hold a 64-byte flight-state record at 50–100 Hz (phase, time since launch, "
    "fired channels, attitude, sensor biases). After a reset mid-flight the board resumes "
    "within milliseconds with its attitude intact. FRAM also holds the log's session table, "
    "settings, calibration and crash records.",
    [
        P("nand", "Flight log, 512 MB", "W25N04KVZEIR", "Winbond", 1, 30.69, 28.416, 2551,
          DK + "winbond-electronics/W25N04KVZEIR/15182086", short="W25N04KV",
          desc="4 Gbit SPI NAND, WSON-8 8 × 6 mm, same chip as V1",
          why="Cheap bulk space for the full-rate log; the log's bookkeeping moves to FRAM.",
          sup=["100 nF; 10 kΩ pull-up on chip-select; WP# and HOLD# to 3V3",
               "Chip-select GPIO21 on SPI0"],
          note="The price is real: Mouser asks $34.50."),
        P("fram", "FRAM, 4 Mbit", "CY15B104QN-50SXI", "Infineon", 1, 21.84, 20.248, 1672,
          DK + "infineon-technologies/CY15B104QN-50SXI/10378294", short="CY15B104QN",
          desc="Excelon LP, 50 MHz SPI, 10¹⁵ writes, SOIC-8",
          why="Byte writes with no erase and no wear limit worth counting.",
          sup=["100 nF; 10 kΩ pull-up on chip-select", "Chip-select GPIO22 on SPI0"]),
        P("framq", "FRAM, quad 108 MHz (alternative)", "CY15B104QSN-108SXI", "Infineon", 0, 33.37, 30.883, 1266,
          DK + "infineon-technologies/CY15B104QSN-108SXI/8554861", short="CY15B104QSN (option)",
          desc="4 Mbit, quad SPI up to 108 MHz, SOIC-8",
          why="Only if the black-box tail (the last 8 s at full rate) needs more bandwidth."),
    ])

POWER_FLOW = """
<div class="flow" role="img" aria-label="Power tree: battery and USB feed VSYS through an eFuse and an ideal diode; two buck-boost converters make 3.6 V and 5 V; two LDOs make the digital and sensor 3.3 V rails.">
  <div class="row">
    <div class="box">Battery 1S–3S<small>3.0–12.6 V, screw switch drives EN</small></div><i></i>
    <div class="box">SMBJ14CA<small>two-way TVS</small></div><i></i>
    <div class="box key">TPS259470A eFuse<small>5.5 A, reverse polarity, blocks backflow</small></div><i></i>
    <div class="box">10 mΩ shunt<small>INA3221 reads battery volts and amps</small></div><i></i>
    <div class="box bus">VSYS<small>feeds all three converters</small></div>
  </div>
  <div class="row"><div class="box">USB 5 V<small>bench</small></div><i></i><div class="box">LM66100<small>ideal diode</small></div><i></i><div class="box bus">VSYS</div></div>
  <ul class="tree2">
    <li><div class="box key">Diode + 220 µF → TPS63070 → 3.6 V<small>the diode keeps the hold-up charge for the logic</small></div>
      <ul>
        <li><div class="box">TLV75533P → 3V3 digital<small>processor, NAND, FRAM, GPS, expander</small></div></li>
        <li><div class="box">TPS7A2033P → 3V3 sensors<small>IMUs, magnetometer, baros; EN power-cycles them</small></div></li>
      </ul></li>
    <li><div class="box key">TPS63070 → 5.0 V</div>
      <ul><li><div class="box">Radio, buzzer, two switched outputs<small>about 1.2 A left for the outputs, each limited to about 1 A</small></div></li></ul></li>
    <li><div class="box">TPS62933 → 5.0 V servo rail (option)<small>3 A for both servos, 2S or 3S only</small></div></li>
  </ul>
</div>
<p class="cap">A buck can't make 3.6 V from a 3.3 V cell and a boost can't take 12.6 V, so the converter is a buck-boost. If the battery drops out, the 220 µF hold-up capacitor runs the logic for t = C·(V₁² − V₂²) / (2·P): about 9 ms on 2S, 22 ms on 3S, but only 1 ms on 1S (calculated at 0.5 W, down to 2.2 V). Behind its diode, the radio can't drain it. The radio itself may restart after a longer dropout.</p>
<h3>How much current each part can give</h3>
<div class="scroll"><table class="stack">
<thead><tr><th>Supply</th><th>Limit</th><th>Set by</th><th>Expected use</th></tr></thead><tbody>
<tr><td><b>Main battery</b></td><td>5.5 A continuous</td><td>The input eFuse, adjustable down to 0.5 A. The terminal block is rated 6 A.</td><td>About 0.6 A at 7.4 V while transmitting, 1.4 A on an empty 1S. With both servos at full load: 2.8 A at 7.4 V, 3.5 A on an empty 2S, or about 4.7 A if the 5 V output is fully loaded too.</td></tr>
<tr><td><b>Pyro battery (optional)</b></td><td>About 5 A, then latches off</td><td>The ARM eFuse. The terminal block is rated 6 A.</td><td>1 mA for the continuity check, then one match at a time for tens of milliseconds. The battery supplies the pulse; the 100 µF capacitor takes the first spike.</td></tr>
<tr><td><b>5 V rail</b></td><td>2 A, about 1.4 A on an empty 1S</td><td>The TPS63070</td><td>Radio 0.65 A, buzzer 0.15 A. The rest is for the two switched outputs.</td></tr>
<tr><td><b>Each switched 5 V output</b></td><td>About 1 A (0.91–1.13 A)</td><td>Its AP22653 switch and a 24.9 kΩ resistor</td><td>Camera, tracker or telemetry module. Both share what the 5 V rail has left, about 1.2 A.</td></tr>
<tr><td><b>Servo rail (option)</b></td><td>3 A for both servos</td><td>The TPS62933, which cuts out and retries if a servo stalls</td><td>About 1.5 A each at 5 V. Needs 2S or 3S.</td></tr>
<tr><td><b>3.3 V digital</b></td><td>1 A</td><td>The TLV75733P</td><td>About 0.2 A</td></tr>
<tr><td><b>3.3 V sensors</b></td><td>250 mA</td><td>The LP5907</td><td>Under 20 mA</td></tr>
</tbody></table></div>
<p class="cap">The use figures are estimates from datasheet currents, not measurements. The battery itself must also be able to give this: check its C rating.</p>
<h3>Servos: 3 A between them</h3>
<p class="lede">The radio's 5 V rail can't carry servos: a stalled servo would brown out the radio. So they get their own 5 V converter, fitted only when you need it. Check your servos' stall current: 1.5 A each is enough for most micro servos, but not for many standard-size ones. The rail is limited to 3 A on purpose, so two stalled servos can't push the main battery into its 5.5 A limit and take the logic down. Its enable divider switches it off when the battery sags to about 5.5 V, so the servos go before the logic does. Large or high-voltage servos should run from their own battery, with only the signal and ground on this board.</p>
<h3>Efficiency: about 90% while transmitting</h3>
<p class="lede">The radio's 5 V converter runs at about 95% from 7 V at 0.65 A (TI's curve). The logic path is about 82%: roughly 90% in the 3.6 V converter, which TI doesn't plot, times 92% in the LDOs. The radio takes most of the power, so the total lands near 90%. The eFuse and shunt lose under 1%.</p>
<h3>Why LDOs after the converters</h3>
<p class="lede">A switching converter leaves a ripple of tens of millivolts, worst when it idles in power-save mode. The LDOs remove it, keep the processor's noise off the sensors' supply, and let the firmware power-cycle a stuck sensor. The price is 0.3 V across them, about 60 mW in total, under 2% of what the radio uses. Keep both.</p>
"""

cat("power", "Power",
    "Power: a buck-boost from 1S to 3S, then two quiet LDOs",
    "The TPS63070 takes 2–16 V, so a full 3S pack has headroom, and gives 2 A in both buck and "
    "boost. The same part makes the radio's 5 V, so there is one layout to get right. Making "
    "3.6 V and dropping it to 3.3 V with LDOs costs about 8% efficiency and buys clean supplies "
    "for the IMUs, plus an enable pin that fully power-cycles a stuck sensor. The eFuse "
    "replaces V1's P-FET, which had no gate pull-down and no clear reverse-polarity protection. "
    "Every battery is measured: volts and amps on the main one, volts on the pyro one.",
    [
        P("pwr_tb", "Terminal block: main battery and power switch", "1725672", "Phoenix Contact", 1, 2.86, 2.349, 10791,
          DK + "phoenix-contact/1725672/267464", short="MPT 0,5/4-2,54",
          desc="MPT 0,5/4-2,54: 4 screw terminals, 2.54 mm apart, 6 A, AWG 30–20, 8.5 mm tall",
          why="The smallest screw terminal that carries the current, and the reason the board could shrink. No plug to work "
              "loose: each wire is clamped on its own.",
          sup=["Wires from the antenna end: switch, switch, battery −, battery +",
               "AWG 20 is the thickest wire it takes. Tighten to 0.12–0.15 Nm",
               "Tie the wires down close to the board, so the screws carry no load at ejection"],
          note="Read at DigiKey on 24 Dec 2026. It says a tariff may apply but not how much, so none is counted."),
        P("pwr_tvs", "Input TVS", "SMBJ14CA", "Bourns", 1, 0.60, 0.368, 6814,
          DK + "bourns-inc/SMBJ14CA/2254638", desc="Two-way, 14 V standoff, 23.2 V clamp, SMB",
          why="Clamps spikes from long battery leads before they reach the eFuse. It must be the two-way CA type: "
              "a one-way SMBJ14A conducts like a plain diode when the battery is connected backwards, which "
              "shorts the pack through it."),
        P("efuse", "Input eFuse (auto-retry)", "TPS259470ARPWR", "Texas Instruments", 1, 1.95, 1.434, 0,
          DK + "texas-instruments/TPS259470ARPWR/14123984", short="TPS259470A",
          desc="2.7–23 V, 5.5 A, 28 mΩ, survives −15 V reversed input, blocks reverse current, 2 × 2 mm",
          why="Its enable pin turns the board on, so the screw switch carries almost no current, and an RC on it rides out switch chatter at ejection.",
          sup=["Current-limit resistor; dV/dt capacitor", "Enable from the screw switch through an RC; its two wires go in the main battery's terminal block"],
          note="None in the US: DigiKey expects 3,000 on 8 Jul 2027 and Mouser its next lot in Jan 2028. TI's comparison table confirms A is auto-retry, L latch-off.",
          alt=A("TPS259472ARPWR", "Texas Instruments", 1.95, 1.434, 33322, "Board change",
                "Same family, package and pin positions; still auto-retry, active current limiting, "
                "reverse-polarity protection and 2.7–23 V. Two pins change. Pin 2 becomes OVCSEL: overvoltage is "
                "a fixed clamp at 13.85 V (13.2–14.5 V) with 390 kΩ to ground, instead of a cut-off you set with "
                "a divider; above it the output is held at the clamp rather than switched off. A full 3S pack "
                "(12.6 V) sits below it. Pins 3 and 4 become a power-good output and its threshold input "
                "(PG, PGTH), in place of AUXOFF and the fault flag.")),
        P("usbdiode", "USB ideal diode", "LM66100DCKR", "Texas Instruments", 1, 0.36, 0.251, 29096,
          short="LM66100", desc="1.5 A, 5.5 V, SC-70-6",
          why="Lets USB power the board on the bench without ever back-feeding the battery."),
        P("mon", "Battery monitor", "INA3221AIRGVR", "Texas Instruments", 1, 4.09, 3.091, 49027, short="INA3221",
          desc="3 channels of voltage and current over I2C, 0–26 V, 4 mA steps with a 10 mΩ shunt, 4 × 4 mm",
          why="Shows remaining battery, a servo that stalls or a radio that draws too much, live and in the log.",
          sup=["Channel 1: main battery volts and amps. Channel 2: pyro battery volts. Channel 3: servo amps, if fitted",
               "On I2C1 beside the pin expander, which leaves GPIO40 and 41 for the expansion port",
               "Shunt after the input eFuse and pyro reading after the reverse-blocking FET, because its inputs can't go below −0.3 V"]),
        P("mon_sh", "Battery current shunt", "WSL2010R0100FEA", "Vishay Dale", 1, 0.75, 0.454, 204681,
          DK + "vishay-dale/WSL2010R0100FEA/712517", parent="mon", desc="10 mΩ, 1%, 0.5 W; loses 0.3 W at 5.5 A"),
        P("buckboost", "Buck-boost converters", "TPS63070RNMR", "Texas Instruments", 2, 3.37, 2.526, 39399,
          short="TPS63070 × 2", desc="2–16 V in, 2.5–9 V out, 2 A, 15-pin VQFN",
          why="One makes 3.6 V for the LDOs, one makes 5 V for the radio.",
          sup=["2 × 10 µF 25 V in, 3 × 22 µF out, feedback divider per converter"]),
        P("bbl", "Buck-boost inductors", "XFL4020-152MEC", "Coilcraft", 2, parent="buckboost",
          desc="1.5 µH, 4 × 4 × 2.1 mm; saturation current must clear the converter's ~4 A switch limit",
          note="DigiKey doesn't sell it; Mouser expects 43,642 on 4 Mar 2027. Octopart shows 30 at Newark, but Newark's own site doesn't list it.",
          alt=A("74438357015", "Würth Elektronik", 1.69, 1.607, 2705, "Board change",
                "1.5 µH, 8.5 A saturation, 6.2 A rated, 20 mΩ maximum: well clear of the converter's ~4 A "
                "switch limit. It measures 4.1 × 4.1 mm and is 3.1 mm tall against the XFL4020's 2.1 mm, so it "
                "needs its own footprint and the extra height.")),
        P("ldo_d", "LDO, 3.3 V digital", "TLV75533PDBVR", "Texas Instruments", 1, 0.42, 0.293, 0,
          short="TLV75533P", desc="500 mA, SOT-23-5",
          sup=["1 µF in and out"], alt=A("TLV75733PDBVR", "Texas Instruments", 0.34, 0.236, 22033, "Drop-in",
                "The 1 A part of the same family: identical SOT-23-5 pinout (IN 1, GND 2, EN 3, NC 4, OUT 5), "
                "active output discharge, 1.45–5.5 V input, 25 µA quiescent current. Dropout per amp is the "
                "same, about 0.3 Ω (150 mV at 500 mA for the TLV755P, 300 mV at 1 A for this one), so the "
                "3.6 V rail leaves the same headroom.")),
        P("ldo_s", "LDO, 3.3 V sensors (low noise)", "TPS7A2033PDBVR", "Texas Instruments", 1, 0.35, 0.245, 0,
          short="TPS7A2033P", desc="300 mA, ultra-low noise, SOT-23-5",
          sup=["1 µF in and out; enable from the pin expander"], alt=A("LP5907MFX-3.3/NOPB", "Texas Instruments", 0.66, 0.471, 203484, "Drop-in",
                "Same SOT-23-5 pinout (IN 1, GND 2, EN 3, NC 4, OUT 5) and output discharge when disabled. "
                "Noise is slightly lower (under 6.5 against 7 µVrms); supply rejection at 1 kHz is lower (82 "
                "against 95 dB); it gives 250 mA instead of 300 and needs at least 2.2 V in. The sensors draw "
                "far less than 250 mA from the 3.6 V rail, so none of that limits it.")),
        P("holdup", "Hold-up capacitor", "EEH-ZC1E221P", "Panasonic", 1, 1.19, 0.761, 5131,
          desc="220 µF 25 V hybrid polymer, 27 mΩ",
          why="Carries the logic through a voltage dip or a loose wire: about 9 ms on 2S. On 1S it lasts only "
              "about 1 ms, so fly 2S or 3S."),
        P("holdup_d", "Hold-up diode", "PMEG3010EJ-QX", "Nexperia", 1, 0.43, 0.263, 1473,
          parent="holdup", desc="30 V, 1 A Schottky, SOD-323F, between VSYS and the hold-up capacitor",
          why="Keeps the hold-up charge for the 3.6 V converter, so the radio's 1 W bursts can't use it up. "
              "That is why one capacitor now does better than two did."),
        P("servo", "Servo converter (option)", "TPS62933DRLR", "Texas Instruments", 0, 1.70, 1.242, 48265,
          short="TPS62933 (option)", desc="3.8–30 V in, 5 V out, 3 A, 1.6 × 2.1 mm SOT-583",
          why="A separate rail, so a stalled servo can't pull down the radio or the logic.",
          sup=["Enable from the pin expander, with a divider that cuts out near 5.5 V",
               "2 × 10 µF 25 V in, 2 × 22 µF and one 220 µF polymer out", "PWM on GPIO12/13 through a series resistor and ESD protection"],
          note="Not fitted by default, but the board has room for it. Needs a 2S or 3S battery, not 1S or USB."),
        P("servo_l", "Servo converter inductor (option)", "74438357047", "Würth Elektronik", 0, 1.69, 1.607, 4674,
          parent="servo", desc="4.7 µH, 6.4 A saturation, 4.1 × 4.1 mm"),
        P("servo_c", "Servo connector (option)", "HTSW-103-08-G-D-RA", "Samtec", 0, 1.03, 0.873, 28,
          parent="servo", desc="Two rows of 3 pins, 2.54 mm, right angle, gold: two standard servo plugs, one above the other"),
        P("servo_sh", "Servo current shunt (option)", "WSL2010R0100FEA", "Vishay Dale", 0, 0.75, 0.454, 204681,
          DK + "vishay-dale/WSL2010R0100FEA/712517", parent="servo", desc="10 mΩ, to the battery monitor's channel 3"),
    ], extra=POWER_FLOW)

PYRO_FLOW = """
<div class="flow" role="img" aria-label="Pyro chain: pyro battery, physical arm switch, TVS and reverse-blocking FET, reservoir capacitor, ARM eFuse, pyro rail, e-match, firing FET, shunt to pyro ground.">
  <div class="row">
    <div class="box">Pyro battery<small>optional, 2S recommended</small></div><i></i>
    <div class="box key">Arm switch<small>off-board, switch 1</small></div><i></i>
    <div class="box">SMBJ14CA + P-FET<small>spikes and reversed battery · volts to the INA3221</small></div><i></i>
    <div class="box">100 µF<small>reservoir, 10 kΩ bleed</small></div><i></i>
    <div class="box key">TPS259470L ARM<small>switch 2 · ≈5 A latch-off · EN from heartbeat</small></div>
  </div>
  <div class="row">
    <div class="box bus">PYRO_RAIL<small>from the ARM eFuse · → GPIO42</small></div><i></i>
    <div class="box">E-match 1–4<small>one 8-way terminal block, SMF15A each · CONT divider → GPIO43–46</small></div><i></i>
    <div class="box key">AO3400A FIRE 1–4<small>switch 3 · GPIO34–37</small></div><i></i>
    <div class="box">10 mΩ shunt → pyro ground<small>INA180 → GPIO47 confirms the fire</small></div>
  </div>
</div>
<p class="cap">A 10 kΩ resistor across the ARM eFuse lets about 1 mA through for the continuity check before arming. Even with a firing FET failed short, that is orders of magnitude below what any e-match needs.</p>
<h3>The pyro battery is optional</h3>
<p class="lede">Fit one for two-stage flights. Without it, the main battery can feed pyro too, through the same arm switch. With neither, the board still flies, logs and transmits, but refuses to arm.</p>
<div class="scroll"><table class="stack">
<thead><tr><th>Setup</th><th>How</th><th>When</th></tr></thead>
<tbody>
<tr><td><b>Separate batteries (default)</b></td><td>The pyro battery feeds only pyro. Logic runs from the main battery or USB.</td><td>Two-stage flights, and anything that matters. A shorted match or a 2–5 A firing dip can't touch the logic, and the avionics can be powered with pyro physically dead.</td></tr>
<tr><td><b>Single battery</b></td><td>Split the main battery's lead: one branch to the main battery terminals, the other through the arm switch to the pyro terminals. There is no jumper on the board for this, because it would bypass the arm switch. The logic eFuse blocks backflow and the hold-up capacitor carries the logic through the firing dip.</td><td>Simple flights.</td></tr>
<tr><td><b>Backup logic power (option)</b></td><td>A third TPS25947 as an ideal diode from the pyro side, before the ARM eFuse, into VSYS. The logic runs from whichever battery is higher.</td><td>Redundancy if a main battery wire comes loose at ejection. Needs the arm switch on, and drains the pyro battery.</td></tr>
</tbody></table></div>
<p class="cap">Never automatic: you choose by wiring. The pyro voltage is read after the arm switch, so it also tells the firmware whether that switch is on. If it is low, the board refuses to arm.</p>
"""

cat("pyro", "Pyro",
    "Pyro: three independent switches between the battery and each e-match",
    "The physical arm switch cuts pyro power whatever the firmware does. The ARM eFuse limits "
    "current, so a shorted match can't collapse the battery, and its enable comes from a charge "
    "pump fed by a PWM heartbeat: if the processor crashes or its pin sticks high or low, ARM "
    "drops within milliseconds. The firing FETs sit on the low side, so once a pulse ends, a "
    "match that burned through to a short is disconnected. The reservoir capacitor goes before the "
    "ARM eFuse, never after it: 200 µF at 12 V stores enough to fire a match after disarming.",
    [
        P("arm", "ARM eFuse (latch-off)", "TPS259470LRPWR", "Texas Instruments", 1, 1.95, 1.434, 0,
          short="TPS259470L",
          desc="Same eFuse family as the input, latch-off variant",
          why="Latches off after a fault and stays off until re-armed.",
          sup=["Current limit set to about 5 A", "100 kΩ pull-down on EN"],
          note="Back-order at DigiKey: 2,864 due 28 Dec 2026. Mouser's next lot is due Aug 2027.",
          alt=A("TPS259474LRPWR", "Texas Instruments", 1.95, 1.434, 40990, "Compromise",
                "Same family, package, adjustable overvoltage cut-off and latch-off. Its overcurrent response "
                "is a circuit breaker: current between the limit and twice the limit is allowed for the ITIMER "
                "blanking time, then the switch turns off and latches. The TPS259470L instead holds the current "
                "at the limit. Set the limit above the firing current and the blanking time longer than the "
                "firing pulse. Pins 3 and 4 become PG and PGTH, so there is no fault flag.")),
        P("hb", "Heartbeat charge pump", "BAT54S,215", "Nexperia", 1, 0.14, 0.087, 0,
          DK + "nexperia-usa-inc/BAT54S-215/763218", parent="arm",
          desc="Dual Schottky, SOT-23",
          alt=A("BAT54SLT1G", "onsemi", 0.16, 0.099, 4146272, "Drop-in",
                "The same BAT54S series pair from onsemi: two 30 V, 200 mA Schottky diodes in SOT-23.",
                url=DK + "onsemi/BAT54SLT1G/918317"),
          why="PWM on GPIO14 through two 100 nF capacitors and this diode pair makes the ARM enable; a steady pin makes nothing."),
        P("pyro_tvs", "Pyro TVS", "SMBJ14CA", "Bourns", 1, 0.60, 0.368, 6814,
          DK + "bourns-inc/SMBJ14CA/2254638", parent="arm", desc="Two-way, across the pyro input"),
        P("pyro_rp", "Pyro reverse-battery FET", "DMP3013SFV-13", "Diodes Incorporated", 1, 1.11, 0.693, 0,
          parent="arm", desc="P-channel, 30 V, 9.5 mΩ, ±25 V gate, 3.3 × 3.3 mm",
          why="The reservoir capacitor sits before the ARM eFuse, so without this a reversed pyro battery would "
              "destroy it. Drops about 50 mV at 5 A.",
          sup=["Drain to the arm switch, source to the capacitor, gate to ground through 100 kΩ"]),
        P("resv", "Reservoir capacitor", "EEH-ZK1E101UP", "Panasonic", 1, 1.09, 0.692, 336,
          parent="arm", desc="100 µF 25 V hybrid polymer, 6.3 mm wide and 6 mm tall, battery side of the ARM eFuse, with a 10 kΩ bleed",
          why="Takes the first firing spike and the battery wire's ringing. The battery itself must give the 5 A pulse, "
              "which a LiPo does easily."),
        P("fet", "Firing FETs", "AO3400A", "Alpha & Omega", 5, 0.52, 0.322, 7553,
          DK + "alpha-omega-semiconductor-inc/AO3400A/1855772",
          desc="30 V, 5.7 A, logic-level N-channel, SOT-23",
          why="Fully on from a 3.3 V pin. Four fire the channels; the fifth drives the buzzer.",
          sup=["100 Ω gate resistor and 100 kΩ pull-down each",
               "Continuity divider from each channel node to GPIO43–46"],
          note="Stand-in for the IRLML6344 (30 V, 29 mΩ), which is out of stock. Mouser doesn't list the AO3400A."),
        P("fet_alt", "Firing FETs (preferred, long lead)", "IRLML6344TRPBF", "Infineon", 0, 0.47, 0.291, 0,
          parent="fet", desc="30 V, 5 A, 29 mΩ at 4.5 V", note="None at DigiKey or Mouser; Mouser has 255,742 on order, no date shown."),
        P("chtvs", "Channel TVS", "SMF15A", "Littelfuse", 4, 0.53, None, 0,
          DK + "littelfuse-inc/SMF15A/3672397", parent="fet", desc="15 V standoff, SOD-123FL, one per output",
          note="Littelfuse's is out at DigiKey and Mouser.",
          alt=A("SMF15A-TP", "Micro Commercial (MCC)", 0.39, 0.238, 14594, "Drop-in",
                "The same SMF15A ratings in SOD-123FL: 15 V standoff, 24.4 V clamp at 8.2 A. Mouser's equivalent is Taiwan Semiconductor's SMF15A.")),
        P("ina", "Firing-current amplifier", "INA180A2IDBVR", "Texas Instruments", 1, 0.58, 0.412, 30979,
          short="INA180A2", desc="Gain 50, SOT-23-5",
          why="Logs each fire, for example 2.3 A for 18 ms then open, so you know the match fired and when.",
          sup=["Output to GPIO47 (ADC)"]),
        P("shunt", "Current shunt", "WSL2010R0100FEA", "Vishay Dale", 1, 0.75, 0.454, 204681,
          DK + "vishay-dale/WSL2010R0100FEA/712517", parent="ina", desc="10 mΩ, 1%, 0.5 W, 2010, in the pyro return"),
        P("pyb_tb", "Terminal block: pyro battery and 5 V output", "1725672", "Phoenix Contact", 1, 2.86, 2.349, 10791,
          DK + "phoenix-contact/1725672/267464", short="MPT 0,5/4-2,54",
          desc="The same 4-way block as the main battery's, on the opposite edge",
          sup=["Wires from the antenna end: 5 V, ground, pyro −, pyro +. The two grounds are neighbours, so a stray strand between them does no harm",
               "Both blocks take any wire: check the label before connecting a battery",
               "Pyro ground joins logic ground at one point, near the battery inputs"]),
        P("py_tb", "Terminal block: e-matches", "1725711", "Phoenix Contact", 1, 5.72, 4.69, 6613,
          DK + "phoenix-contact/1725711/267468", short="MPT 0,5/8-2,54",
          desc="MPT 0,5/8-2,54: 8 screw terminals, 2.54 mm apart, 6 A, AWG 30–20",
          why="All four matches on the aft edge, 21 mm long, between the two mounting holes. Two wires per match, 1 to 4 from the left.",
          note="Read at DigiKey on 24 Dec 2026. Mouser had 2,852 too."),
        P("smart", "Per-channel smart switch (alternative design)", "TPS1H200AQDGNRQ1", "Texas Instruments", 0,
          2.14, 1.575, 43262, short="TPS1H200A-Q1 (option)",
          desc="3.4–40 V, 200 mΩ, adjustable current limit, open-load detection, HVSSOP-8",
          why="Gives each channel its own current limit and continuity check. Needs at least 3.4 V, so only with a 2S–3S pyro battery."),
    ], extra=PYRO_FLOW)

GPIO_MAP = [
    ("0, 1", "UART0 → u-blox GPS", "bus"), ("2, 3", "I2C1 → pin expander and expansion header", "bus"),
    ("4, 5", "UART1 → apogee GPS", "bus"), ("6, 7", "PPS from u-blox, apogee GPS", "time"),
    ("8, 10, 11", "SPI1 sensor bus (MISO, SCK, MOSI)", "bus"), ("9", "ICM-45686 chip-select", "cs"),
    ("12, 13", "Servo 1, 2 (PWM, one 50 Hz slice)", "out"), ("14", "ARM heartbeat (PWM)", "pyro"),
    ("15", "LSM6DSV320X chip-select", "cs"), ("16, 18, 19", "SPI0 radio and storage bus (MISO, SCK, MOSI)", "bus"),
    ("17", "Radio chip-select", "cs"), ("20", "Buzzer (PWM)", "out"), ("21", "NAND chip-select", "cs"),
    ("22", "FRAM chip-select", "cs"), ("23", "Radio BUSY", "in"), ("24, 29", "Bluetooth serial, TX and RX (PIO)", "bus"),
    ("25", "IMU clock, 32.768 kHz (PWM)", "time"), ("26", "Radio DIO1 interrupt", "in"),
    ("27, 28", "ICM, LSM interrupts", "in"), ("30", "Pin expander interrupt", "in"),
    ("31, 32, 33", "MMC5983MA, MS5611, BMP581 chip-selects", "cs"), ("34–37", "FIRE 1–4", "pyro"),
    ("38, 39", "Breakwire 1, 2", "in"), ("40, 41", "Expansion port: TX and RX (PIO), analog inputs or plain I/O", "bus"),
    ("42", "ADC: pyro rail", "adc"), ("43–46", "ADC: continuity 1–4", "adc"),
    ("47", "ADC: firing current", "adc"),
]
KIND = {"bus": "Bus", "cs": "Chip-select", "in": "Input", "out": "Output", "time": "Timing",
        "pyro": "Pyro", "adc": "Analog"}

GPIO_EXTRA = """
<div class="scroll"><table class="pins">
<thead><tr><th>GPIO</th><th>Use</th><th>Kind</th></tr></thead><tbody>
""" + "".join(f'<tr class="k-{k}"><td class="mono">{E(g)}</td><td>{E(u)}</td><td>{KIND[k]}</td></tr>'
              for g, u, k in GPIO_MAP) + """
</tbody></table></div>
<ul class="rules">
<li><b>On the expander:</b> RGB LED, button, USB-present sense, both GPS resets, radio reset, sensor-rail and radio-rail enables, the two switched outputs and their fault signals, servo-rail enable, antenna switch, Bluetooth reset and mode, and two lines on the expansion port. 20 of its 24 pins; 4 spare.</li>
<li><b>Expansion port</b>, a 6-pin JST GH plug: 5 V, TX, RX, IO1, IO2, ground, in the same order as a Pixhawk telemetry port, so ready-made cables fit. The firmware can use TX and RX as two analog inputs (0–3.3 V), PWM or plain I/O instead. IO1 and IO2 are slow lines from the expander, for buttons, status signals or switching something on. All four are 3.3 V signals, for logic and LEDs only.</li>
<li><b>With the in-stock IMUs:</b> the ICM-42686-P and LSM6DSV32X take the ICM-45686 and LSM6DSV320X chip-selects and interrupts, and the H3LIS331DL goes on I2C1 beside the expander, because no chip-select pin is left.</li>
<li><b>On I2C1:</b> the expander, the battery monitor, the H3LIS331DL and the expansion connector. Give each its own address.</li>
<li><b>Never on the expander:</b> firing pins, ARM, chip-selects, interrupts, PPS or breakwires. They need the processor's own pins.</li>
<li><b>Pull-downs and pull-ups:</b> 100 kΩ pull-downs on all firing pins and ARM; 10 kΩ pull-ups on every chip-select, so nothing fights over a bus during boot.</li>
<li><b>Off-board lines:</b> a series resistor and ESD protection on the breakwires, servos and expansion port. The A4's 5 V-tolerant pins tolerate 5 V only while the chip is powered.</li>
<li><b>Out of pins:</b> all 48 are in use. An RS-485 link between stages can run through the expansion port. Two more pyro channels would take its two analog pins for continuity and the two servo pins for firing.</li>
<li><b>Before layout:</b> check every number against the RP2350 datasheet's pin function table.</li>
</ul>
"""

cat("gpio", "GPIO and I/O",
    "GPIO: all 48 pins used, slow signals on an I2C expander, and a port for your own additions",
    "Analog inputs exist only on GPIO40–47; SPI, UART and I2C appear only at fixed pins; PWM "
    "pins come in pairs that share one frequency. This map keeps every PWM function within "
    "GPIO0–29, where the mapping is the same as the RP2040's, and gives each sensor its own "
    "chip-select, and both IMUs their own interrupt, on a bus the radio doesn't share.",
    [
        P("exp", "GPIO expander", "PCAL6524HEAZ", "NXP", 1, 2.20, 1.626, 44587,
          DK + "nxp-usa-inc/PCAL6524HEAZ/5823391", short="PCAL6524",
          desc="24-bit I2C expander with interrupt output, 1 MHz, 5 × 5 mm HUQFN-32",
          why="Eight more lines than the usual 16-bit TCA9555, on less board and for less money. Pull-ups and pull-downs are inside, set by firmware.",
          sup=["4.7 kΩ I2C pull-ups; interrupt to GPIO30", "100 nF on each of its two supply pins; 10 kΩ pull-up on RESET"]),
        P("led", "RGB status LED", "APTF1616SEEZGQBDC", "Kingbright", 1, 1.18, 0.827, 50379,
          parent="exp", desc="1.6 × 1.6 mm, common anode", sup=["3 resistors, driven by the expander"]),
        P("buz", "Buzzer", "CMT-8540S-SMT-TR", "Same Sky (CUI)", 1, 4.25, 3.241, 23626,
          short="CMT-8540S", desc="Magnetic, 5 V, 150 mA, 4 kHz, 8.5 mm",
          why="On the board this time (V1 had it off-board), for arming beeps and the recovery search.",
          sup=["PWM on GPIO20 through an AO3400A, with a flyback diode, from the 5 V rail"]),
        P("lsw", "Switched 5 V outputs (camera and similar)", "AP22653W6-7", "Diodes Inc.", 2, 0.43, 0.30, 109634,
          DK + "diodes-incorporated/AP22653W6-7/10481162", short="AP22653 × 2",
          desc="Load switch with adjustable current limit, 3–5.5 V, SOT-23-6",
          why="A shorted camera cable gets about 1 A and no more, so it can't take the radio's 5 V rail down with it. "
              "The switch reports the fault and recovers by itself once the short is gone.",
          sup=["Output 1 is the 5 V terminal next to the pyro battery, output 2 is on the expansion port",
               "24.9 kΩ on ILIM sets the limit: 0.91 to 1.13 A", "Enable and fault signal on the expander; 100 kΩ pull-down on enable keeps both outputs off at power-up"],
          note="TI's TPS2553DBVR has the same pins and does the same job, but DigiKey and Mouser are out of it."),
        P("qwiic", "I2C expansion connector", "SM04B-SRSS-TB", "JST", 1, 0.51, 0.433, 176615,
          short="JST SH 4-pin", desc="4-pin JST SH, Qwiic / STEMMA QT pinout"),
        P("bwc", "Breakwire connector", "SM04B-GHS-TB", "JST", 1, 0.39, 0.33, 44505,
          short="JST GH 4-pin", desc="4-pin JST GH, locking",
          sup=["1 kΩ series resistor and pull-up per line"]),
        P("port", "Expansion port", "SM06B-GHS-TB", "JST", 1, 0.49, 0.416, 137684,
          short="JST GH 6-pin", desc="6-pin JST GH, locking: 5 V, TX, RX, IO1, IO2, ground",
          why="For a camera, a tracker, a telemetry module or your own sensor. The pin order is that of a Pixhawk telemetry port.",
          sup=["Series resistor per signal line", "5 V from switched output 2"]),
        P("esd", "ESD arrays for off-board lines", "TPD4E05U06DQAR", "Texas Instruments", 3, 0.86, 0.531, 580511,
          DK + "texas-instruments/TPD4E05U06DQAR/3996774", short="TPD4E05U06 × 3",
          desc="4-channel, USON-10", why="One each for I²C, breakwires and the expansion port."),
    ], extra=GPIO_EXTRA)

cat("passives", "Passives",
    "Passives across the board",
    "Counts are estimates for the whole board; the schematic will settle them. Any equivalent "
    "part with the same value, voltage and dielectric works.",
    [
        P("c100n", "100 nF 16 V X7R 0402", "GRM155R71C104KA88D", "Murata", 41, 0.1, 0.025, 11141182,
          desc="Decoupling at every IC supply pin"),
        P("c1u", "1 µF 25 V X5R 0402", "CL05A105KA5NQNC", "Samsung", 12, 0.19, 0.109, 1060395,
          desc="LDO inputs and outputs, sensor supplies"),
        P("c4u7", "4.7 µF 25 V X5R 0603", "CL10A475KA8NQNC", "Samsung", 8, 0.39, 0.23, 89652,
          desc="Processor core regulator, bulk on each rail", note="DigiKey marks it not for new designs. Murata's GRM188R61E475KE11D is the active equivalent, but DigiKey and Mouser are out of it until 2027."),
        P("c10u", "10 µF 25 V X5R 0805", "GRM21BR61E106KA73L", "Murata", 10, 0.17, 0.095, 1562284,
          desc="Converter inputs (VSYS reaches 12.6 V)"),
        P("c22u", "22 µF 10 V X5R 0805", "GRM21BR61A226ME44L", "Murata", 6, 0.32, 0.187, 0,
          desc="Converter outputs", note="None at DigiKey (3,000 due 23 Mar 2027) or Mouser. Newark has 10,798 at $0.602, tariffs included.",
          alt=A("GXT21BR61C226ME13L", "Murata", 0.46, 0.279, 0, "Drop-in",
                "Same maker, 22 µF, X5R, 0805, ±20%, but rated 16 V instead of 10 and automotive grade (AEC-Q200).")),
        P("c15p", "15 pF 50 V C0G 0402", "GRM1555C1H150JA01D", "Murata", 2, 0.1, 0.023, 54395,
          desc="Crystal load capacitors"),
        P("res", "Resistors, 0402 1% (priced as 10 kΩ)", "RC0402FR-0710KL", "Yageo", 66, 0.1, 0.023, 11762561,
          desc="Pull-ups, dividers, gate resistors, CC resistors"),
    ])

ROWS = [p for c in CATS for p in c["parts"]]


# ---------------------------------------------------------------- offers and the order plan
def dk_offers():
    """DigiKey's offer per part number, gathered from the parts above."""
    out = dict(DIGIKEY_EXTRA)
    for p in ROWS:
        for x in (p, p["alt"]):
            if x and x["dk1"] is not None:
                code, maker = DIGIKEY_CODE.get(x["mpn"], (None, None))
                out[x["mpn"]] = O(x["dk1"], x["dk10"], x["stock"], code=code, maker=maker,
                                  eta=DIGIKEY_DUE.get(x["mpn"], ""), url=x["dk"])
    return out


DK_OFFERS = dk_offers()
SELLERS = {"DigiKey": DK_OFFERS, "Mouser": MOUSER_OFFERS, "Newark": NEWARK}
PLAN = ("DigiKey", "Mouser")


def offers(mpn):
    """Every known (seller, offer) for a part number, preferred sellers first."""
    out = []
    for name, table in SELLERS.items():
        if mpn in table:
            o = dict(table[mpn])
            o["url"] = o["url"] or (MOUSER if name == "Mouser" else DK_SEARCH).format(quote(o["code"] or mpn, safe=""))
            out.append((name, o))
    return out + OTHER.get(mpn, [])


def tariff(mpn, seller, o):
    """Tariff fraction to budget. DigiKey shows no rate, so assume Mouser's for the same part."""
    if o["incl"]:
        return 0.0
    if o["tariff"] is not None:
        return o["tariff"]
    return (MOUSER_OFFERS.get(mpn, {}).get("tariff") or 0.0) if seller == "DigiKey" else 0.0


def buy(mpn, need, sellers):
    """Cheapest way to get `need` pieces, counting price breaks and tariffs, or None."""
    found = []
    main = any(mpn in table for table in SELLERS.values())  # others only for parts no main seller lists
    for i, (seller, o) in enumerate(offers(mpn)):
        listed = seller in sellers or (seller not in SELLERS and not main)
        if not listed or not need or ((o["stock"] or 0) < need and (seller, mpn) not in SOON):
            continue
        n = -(-need // o["mult"]) * o["mult"]
        unit = o["p10"] if n >= 10 and o["p10"] else o["p1"]
        if n < 10 and o["p10"] and 10 * o["p10"] < n * unit:
            n, unit = 10, o["p10"]
        t = tariff(mpn, seller, o)
        found.append((round(n * unit * (1 + t), 6), i, dict(
            seller=seller, mpn=mpn, code=o["code"] or mpn, maker=o["maker"], n=n, unit=unit, parts=n * unit,
            tariff=n * unit * t, rate=t, url=o["url"], soon=(o["stock"] or 0) < need, eta=o["eta"])))
    return min(found)[2] if found else None


def pick(p, sellers=PLAN, boards=1):
    """What to buy for a part line: the part itself, else its in-stock alternative."""
    need = p["qty"] * boards
    return buy(p["mpn"], need, sellers) or (buy(p["alt"]["mpn"], need, sellers) if p["alt"] else None)


FITTED = [p for p in ROWS if p["qty"]]
PICKS = {p["key"]: pick(p) for p in FITTED}
UNPRICED = [p for p in FITTED if PICKS[p["key"]] is None]
SWAPPED = [p for p in FITTED if PICKS[p["key"]] and PICKS[p["key"]]["mpn"] != p["mpn"]]
BACKORDER = [p for p in FITTED if PICKS[p["key"]] and PICKS[p["key"]]["soon"]]


def totals(sellers, boards=1):
    """(parts $, tariffs $, shipping $, missing part numbers) for a set of sellers."""
    parts = duty = 0.0
    missing = []
    for p in FITTED:
        b = pick(p, sellers, boards)
        if b is None:
            missing.append((p["alt"] or p)["mpn"])
        else:
            parts += b["parts"]
            duty += b["tariff"]
    return parts, duty, sum(SHIPPING[s] for s in sellers), missing


PARTS, DUTY, SHIP, _ = totals(PLAN)
TOTAL = PARTS + DUTY


def line_total(p):
    b = PICKS.get(p["key"])
    return b["parts"] + b["tariff"] if b else 0.0


def usd(x):
    return f"${x:,.2f}"


def unit_usd(x):
    return f"${x:,.2f}" if x >= 0.1 and round(x, 2) == x else f"${x:,.3f}"


# ---------------------------------------------------------------- HTML
def price_tag(p):
    if not p["qty"]:
        return ""
    b = PICKS[p["key"]]
    if b is None:
        return '<span class="price none">no US seller today</span>'
    extra = f' + {b["rate"]:.0%} tariff' if b["rate"] else ""
    each = " each" if b["n"] > 1 else ""
    when = f', {b["eta"]}' if b["soon"] else ""
    return (f'<a class="price" href="{E(b["url"])}">Buy {b["n"]} × {E(b["code"])} at {E(b["seller"])} '
            f'<span>{unit_usd(b["unit"])}{each}{extra}{E(when)}</span></a>')


def offer_line(mpn):
    """Every seller of one part number, on one line."""
    bits = []
    brokers = [o for _, o in offers(mpn) if o["broker"]]
    for seller, o in offers(mpn):
        if o["broker"] or (not o["stock"] and "minimum order" in o["eta"]):
            continue
        if o["stock"] is None:
            stock = o["eta"]
        elif o["stock"]:
            stock = f'{o["stock"]:,} in stock' + (f', {o["eta"]}' if seller not in SELLERS and o["eta"] else "")
        else:
            stock = "none" + (f', {o["eta"]}' if o["eta"] else "")
        duty = " incl. tariffs" if o["incl"] else (f' +{o["tariff"]:.0%} tariff' if o["tariff"] else "")
        unread = " (page not read)" if not o["seen"] else ""
        other = f' ({E(o["maker"])}\'s {E(o["code"] or mpn)})' if o["maker"] else ""
        bits.append(f'<a href="{E(o["url"])}">{E(seller)}</a>{other} {unit_usd(o["p1"])}{duty}, {E(stock)}{unread}')
    if brokers:
        low, high = min(o["p1"] for o in brokers if o["p1"]), max(o["p1"] for o in brokers if o["p1"])
        bits.append(f'<a href="{E(brokers[0]["url"])}">{len(brokers)} brokers on Octopart</a> {usd(low)}–{usd(high)}, '
                    'claim stock but aren\'t authorized: <a href="#prices">don\'t fly these</a>')
    return f'<p class="offers">{" · ".join(bits)}</p>' if bits else ""


def alt_box(p):
    a = p["alt"]
    if not a:
        return ""
    head = "If that date slips:" if p in BACKORDER else "Buy instead:"
    return (f'<div class="alt"><p class="ah">{head} <b class="mono">{E(a["mpn"])}</b> ({E(a["maker"])}) '
            f'<span class="fit f-{a["fit"].split()[0].lower()}">{E(a["fit"])}</span></p>'
            f'{offer_line(a["mpn"])}<p>{E(a["change"])}</p></div>')


def sentences(items):
    out = []
    for s in items:
        s = s.strip()
        if s:
            out.append(s if s[-1] in ".!?" else s + ".")
    return " ".join(out)


def support_li(p):
    head = f'<b class="mono">{E(p["mpn"])}</b> · {E(p["role"])}'
    body = sentences([p["desc"], p["why"], *p["sup"]])
    warn = f'<span class="warn">{E(p["note"])}</span>' if p["note"] else ""
    return f'<li class="bom">{head} {price_tag(p)}<br><span class="d">{E(body)}</span>{offer_line(p["mpn"])}{warn}{alt_box(p)}</li>'


def part_card(p, kids):
    opt = " opt" if p["qty"] == 0 else ""
    sup = "".join(support_li(k) for k in kids) + "".join(f"<li>{E(s)}</li>" for s in p["sup"])
    warn = f'<p class="warn">{E(p["note"])}</p>' if p["note"] else ""
    why = f"<p>{E(p['why'])}</p>" if p["why"] else ""
    support = (f'<div class="sup"><h4>Supporting parts</h4><ul>{sup}</ul></div>'
               if sup else '<div class="sup empty"></div>')
    return f"""<article class="part{opt}" id="p-{p['key']}">
<div class="main"><p class="role">{E(p['role'])}</p><h3 class="mono">{E(p['mpn'])}</h3>
<p class="mk">{E(p['maker'])} · {E(p['desc'])}</p>{why}{price_tag(p)}{offer_line(p["mpn"])}{warn}</div>
{support}{alt_box(p)}</article>"""


def section(c):
    tops = [p for p in c["parts"] if p["parent"] is None]
    cards = "".join(part_card(p, [k for k in c["parts"] if k["parent"] == p["key"]]) for p in tops)
    return f"""<section class="band cat" id="{c['id']}">
<div class="wrap"><h2>{E(c['h2'])}</h2><p class="lede">{E(c['why'])}</p>{c['extra']}
<div class="tree">{cards}</div></div></section>"""


def hero_map():
    rows = []
    for c in CATS:
        if c["id"] == "passives":
            continue
        chips = "".join(
            f'<li class="{"opt" if p["qty"] == 0 else ""}"><a href="#p-{p["key"]}">{E(p["short"])}</a></li>'
            for p in c["parts"] if p["parent"] is None)
        rows.append(f'<li><a class="node" href="#{c["id"]}">{E(c["name"])}</a><ul class="chips">{chips}</ul></li>')
    return ('<nav class="map" aria-label="Parts hierarchy: the flight computer splits into '
            'processor, inertial sensors, barometers, GPS, radio, storage, power, pyro and GPIO, each with its main parts.">'
            '<div class="root">SpaceNav V2<small>flight computer</small></div>'
            f'<ol class="cats">{"".join(rows)}</ol></nav>')


def cost_bars():
    sub = []
    for c in CATS:
        s = sum(line_total(p) for p in c["parts"])
        sub.append((c["name"], s))
    top = max(s for _, s in sub)
    return "".join(
        f'<div class="bar"><span class="bl">{E(n)}</span><span class="bt"><span style="width:{s / top * 100:.1f}%"></span></span>'
        f'<span class="bv">{usd(s)}</span></div>' for n, s in sub)


CSS = """
:root{color-scheme:light dark;
--bg:light-dark(#f3f4f8,#0a0d1a);--panel:light-dark(#fff,#131830);--ink:light-dark(#151b38,#eceef6);
--muted:light-dark(#525a78,#a4aac3);--line:light-dark(#d3d7e3,#2b3253);--acc:light-dark(#a85600,#ff9f0a);
--org:#ff9f0a;--navy:#151b38;--warn:light-dark(#fdf0dc,#33270f);--warnk:light-dark(#7a4300,#ffc56b)}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
html{scroll-padding-top:72px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 "IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif;overflow-x:clip}
a{color:inherit}
.mono{font-family:"IBM Plex Mono",ui-monospace,Menlo,monospace}
.band{padding-block:clamp(28px,4vw,56px);padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
.wrap{max-width:1240px;margin:0 auto}
h1,h2,h3{line-height:1.08;margin:0}
h1{font-size:clamp(34px,5vw,52px);font-weight:700;letter-spacing:-.01em}
h2{font-size:clamp(24px,3vw,34px);font-weight:700;margin-bottom:12px;max-width:30ch}
h3{font-size:19px;font-weight:600}
h4{margin:0 0 6px;font-size:14px;font-weight:600;color:var(--muted)}
.lede{max-width:70ch;margin:0 0 20px}
.cap{max-width:70ch;color:var(--muted);font-size:15px;margin:10px 0 22px}
/* hero */
.hero{background:var(--navy);color:#eef0f7}
.hgrid{display:grid;gap:28px;grid-template-columns:minmax(0,1fr)}
.hmore{display:grid;gap:22px}
@media(min-width:1180px){.hgrid{grid-template-columns:minmax(0,5fr) minmax(0,7fr);grid-template-areas:"t m" "x m";align-items:start}.htext{grid-area:t}.hmap{grid-area:m;align-self:center}.hmore{grid-area:x}}
.hero p{max-width:68ch;margin:12px 0 0;font-size:17px}
.figs{display:flex;flex-wrap:wrap;gap:12px 36px;margin:4px 0 0;padding:0;list-style:none}
.figs b{display:block;font-size:30px;font-weight:700;color:var(--org)}
.figs span{font-size:14px;color:#b9bfd6}
.todo{margin:0;padding-left:20px;max-width:75ch}.todo li{margin:4px 0}
.hero a{color:#ffc56b}
.map{display:grid;grid-template-columns:150px minmax(0,1fr);align-items:center}
.root{background:var(--org);color:#151b38;font-weight:700;font-size:18px;padding:14px;border-radius:6px;position:relative;line-height:1.2}
.root small{display:block;font-weight:500;font-size:13px}
.root::after{content:"";position:absolute;left:100%;top:50%;width:22px;border-top:2px solid #8b93b8}
.cats{list-style:none;margin:0 0 0 22px;padding:0}
.cats>li{position:relative;display:grid;grid-template-columns:150px minmax(0,1fr);align-items:center;gap:10px;padding:5px 0 5px 22px}
.cats>li::before{content:"";position:absolute;left:0;top:50%;width:18px;border-top:2px solid #8b93b8}
.cats>li::after{content:"";position:absolute;left:0;top:0;bottom:0;border-left:2px solid #8b93b8}
.cats>li:first-child::after{top:50%}.cats>li:last-child::after{bottom:50%}
.node{font-weight:600;text-decoration:none;border-bottom:1px solid #8b93b8}
.chips{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.chips a{display:inline-block;padding:4px 9px;border-radius:4px;background:#232b52;font:13px/1.3 "IBM Plex Mono",monospace;text-decoration:none;color:#eef0f7}
.chips .opt a{background:none;outline:1px dashed #6d769c;color:#b9bfd6}
.chips a:hover,.chips a:focus-visible{background:var(--org);color:#151b38}
nav.scroll{display:flex;gap:6px 18px;white-space:nowrap;overflow-x:auto;padding:12px max(5vw,16px);background:var(--panel);border-bottom:1px solid var(--line);font-size:15px}
nav.scroll a{text-decoration:none;padding:8px 0}nav.scroll a:hover{color:var(--acc)}
@media(min-width:900px){nav.scroll{position:sticky;top:0;z-index:5}}
/* sections */
.cat:nth-of-type(even){background:var(--panel)}
.tree{border-left:2px solid var(--line);margin-left:6px;padding-left:22px;display:grid;gap:14px}
.part{position:relative;display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);gap:18px 28px;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:16px 18px}
.cat:nth-of-type(odd) .part{background:var(--panel)}
.part::before{content:"";position:absolute;left:-24px;top:28px;width:22px;border-top:2px solid var(--line)}
.part.opt{border-style:dashed}
.role{margin:0 0 4px;font-size:14px;color:var(--acc);font-weight:600}
.mk{margin:6px 0;color:var(--muted);font-size:15px}
.main p{margin:6px 0}
.price{display:inline-block;margin-top:6px;font-size:14px;font-weight:600;text-decoration:none;border-bottom:1px solid var(--acc)}
.price span{font-weight:400;color:var(--muted)}
.price.none{border:0;color:var(--muted);font-weight:400}
.nw{white-space:nowrap}
.offers{margin:4px 0!important;font-size:14px;color:var(--muted)}.offers a{font-weight:600}
.warn{background:var(--warn);color:var(--warnk);font-size:14px;padding:4px 8px;border-radius:4px;display:block;margin-top:8px}
.alt{margin-top:10px;padding:8px 10px;border-left:3px solid var(--org);background:light-dark(#fff7ea,#1d1b17);border-radius:0 4px 4px 0;font-size:14px}
.part>.alt{grid-column:1/-1;margin-top:0}
.alt p{margin:4px 0}.alt .ah{font-weight:600}.alt a{font-weight:400}
.fit{display:inline-block;margin-left:4px;padding:1px 8px;border-radius:10px;font-size:12px;font-weight:600;white-space:nowrap;background:var(--line);color:var(--ink)}
.f-drop-in{background:light-dark(#d8efe0,#16342a);color:light-dark(#11532d,#93e3b2)}
.f-compromise{background:var(--warn);color:var(--warnk)}
.sup li .alt{color:var(--ink)}
.sup ul{list-style:none;margin:0;padding:0 0 0 16px;border-left:2px solid var(--line)}
.sup li{position:relative;margin:0 0 8px;font-size:15px}
.sup li::before{content:"";position:absolute;left:-16px;top:.75em;width:12px;border-top:2px solid var(--line)}
.sup li.bom .d{color:var(--muted)}
.sup li .price{margin:0 0 0 6px}
@media(max-width:760px){.part{grid-template-columns:minmax(0,1fr)}.sup.empty{display:none}}
@media(max-width:640px){.map{grid-template-columns:minmax(0,1fr)}.root{justify-self:start}.root::after{display:none}.cats{margin:10px 0 0 12px}.cats>li{grid-template-columns:minmax(0,1fr)}}
/* flow diagrams */
.flow{margin:6px 0 4px;overflow-x:auto;padding-bottom:4px}
.row{display:flex;align-items:stretch;margin-bottom:10px;width:max-content}
.row i{align-self:center;width:24px;height:2px;background:var(--ink);position:relative;flex:none}
.row i::after{content:"";position:absolute;right:-1px;top:-4px;border:5px solid transparent;border-left:7px solid var(--ink);border-right:0}
.box{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:8px 10px;font-weight:600;font-size:14px;max-width:180px;flex:none}
@media(max-width:700px){.row{flex-direction:column;align-items:flex-start;width:auto}.row i{width:2px;height:20px;margin-left:24px}.row i::after{right:-4px;top:auto;bottom:-1px;border:5px solid transparent;border-top:7px solid var(--ink);border-bottom:0}.box{max-width:none}}
.cat:nth-of-type(even) .box{background:var(--bg)}
.box small{display:block;font-weight:400;font-size:13px;color:var(--muted);margin-top:2px}
.box.key{border:2px solid var(--org)}
.box.bus{background:var(--navy)!important;color:#fff;border-color:var(--navy)}.box.bus small{color:#c9cee3}
.tree2,.tree2 ul{list-style:none;margin:0;padding:0 0 0 22px;border-left:2px solid var(--ink)}
.tree2{margin-left:12px}
.tree2 li{position:relative;padding:6px 0}
.tree2 li::before{content:"";position:absolute;left:-22px;top:24px;width:20px;border-top:2px solid var(--ink)}
.tree2 ul{margin:8px 0 0 18px}
/* board */
.sides{display:flex;flex-wrap:wrap;gap:20px 36px;margin:4px 0 10px}
.side{flex:1 1 300px;max-width:470px;margin:0}.side svg{display:block;width:100%;height:auto}
.side figcaption{font-weight:600;margin-bottom:6px}
.pcb{fill:var(--bg);stroke:var(--ink);stroke-width:2}.cat:nth-of-type(odd) .pcb{fill:var(--panel)}
.b-hole{fill:none;stroke:var(--muted);stroke-width:2}
.b-logic,.b-sense,.b-power,.b-pyro{fill:var(--line);stroke:var(--muted)}
.b-rf{fill:light-dark(#ffe0ae,#5a3c08);stroke:var(--acc)}
.b-conn{fill:var(--navy);stroke:light-dark(#151b38,#8b93b8)}
.b-keep{fill:none;stroke:var(--acc);stroke-dasharray:5 4;stroke-width:1.5}
.b-small{fill:var(--line);stroke:none}.b-pin{fill:none;stroke:var(--muted);stroke-width:1}
.shots{display:flex;flex-wrap:wrap;gap:20px 36px;margin:4px 0 10px}.shots img{flex:1 1 320px;max-width:560px;min-width:0;width:100%;height:auto}
ul.why{max-width:75ch;margin:0 0 22px;padding-left:20px}ul.why li{margin:6px 0}
.b-t{font:12px "IBM Plex Sans",system-ui,sans-serif;text-anchor:middle;fill:var(--ink)}
.b-t.b-tc{fill:#fff!important}
/* tables */
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%;max-width:980px;margin:10px 0 18px;font-size:15px}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:14px;color:var(--muted);font-weight:600}
.pins td:first-child{white-space:nowrap;font-weight:600}
.pins tr td:last-child{color:var(--muted)}
.pins tr.k-pyro td:first-child{color:var(--acc)}
.rules{max-width:75ch;padding-left:20px}.rules li{margin:6px 0}
/* prices */
.bars{max-width:820px;margin:10px 0 24px}
.bar{display:grid;grid-template-columns:150px minmax(0,1fr) 80px;gap:12px;align-items:center;padding:5px 0;font-size:15px}
.bt{height:14px;background:var(--line);border-radius:3px;overflow:hidden}.bt span{display:block;height:100%;background:var(--org)}
.bv{text-align:right;font-variant-numeric:tabular-nums}
.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr));gap:24px}
.cols ul{padding-left:20px;margin:6px 0}.cols li{margin:4px 0}
.btn{display:inline-block;background:var(--org);color:#151b38;font-weight:700;text-decoration:none;padding:12px 18px;border-radius:6px;margin:6px 0 4px}
.btn:focus-visible,a:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
footer{color:var(--muted);font-size:14px}
@media(max-width:600px){table{font-size:13px}.stack thead{display:none}.stack tr{display:grid;padding-block:10px}.stack td{display:flow-root;border:0;padding:3px 0;padding-inline-start:8em;text-align:start}.stack td::before{content:attr(data-l);float:inline-start;width:7.5em;margin-inline-start:-8em;white-space:normal;color:var(--muted)}.stack td:empty{display:none}.bar{grid-template-columns:110px minmax(0,1fr) 70px}}
"""

STACK_JS = """<script>new MutationObserver(()=>{for(const c of document.querySelectorAll('.stack td:not([data-l])')){let i=0,p=c;while(p=p.previousElementSibling)i+=p.colSpan;c.dataset.l=c.closest('table').rows[0].cells[i]?.textContent||''}}).observe(document,{childList:true,subtree:true})</script>"""


def anchor(p):
    return f'#p-{p["parent"] or p["key"]}'


def carts():
    """{seller: [line, ...]} for the order plan, same order code merged into one line."""
    out = {}
    for p in FITTED:
        b = PICKS[p["key"]]
        if b:
            line = out.setdefault(b["seller"], {}).setdefault(b["code"], dict(
                code=b["code"], maker=b["maker"] or (p["alt"] if b["mpn"] != p["mpn"] else p)["maker"], n=0, cost=0.0,
                keys=[], url=b["url"], soon=b["soon"], eta=b["eta"]))
            line["n"] += b["n"]
            line["cost"] += b["parts"] + b["tariff"]
            line["keys"].append(p["key"])
    return {k: list(v.values()) for k, v in out.items()}


def scenario_rows():
    rows = [("DigiKey + Mouser (chosen)", PLAN, "The ICM-42686-P and LSM6DSV32X, both ±4000 dps."),
            ("DigiKey + Mouser + Newark", ("DigiKey", "Mouser", "Newark"),
             "Newark's tariffs are included in its prices, but its shipping costs more than that saves. The fee for its UK stock isn't published, so this is a minimum.")]
    out = ""
    for name, sellers, note in rows:
        parts, duty, ship, missing = totals(sellers)
        assert set(missing) <= {p["mpn"] for p in UNPRICED}, f"{name} leaves out {missing}"
        out += (f"<tr><td><b>{E(name)}</b></td><td>{usd(parts)}</td><td>{usd(duty)}</td><td>{usd(ship)}</td>"
                f"<td><b>{usd(parts + duty + ship)}</b></td><td>{E(note)}</td></tr>")
    return out


def one_seller_note():
    """Why a single order doesn't work: what each main seller can't deliver."""
    skip = {p["mpn"] for p in UNPRICED} | {"E22-400M30S"}
    lack = {s_: list(dict.fromkeys(m for m in totals((s_,))[3] if m not in skip)) for s_ in PLAN}
    return " ".join(f"{s_} alone can't deliver {', '.join(m)}." for s_, m in lack.items() if m)


def cart_rows():
    out = ""
    for seller, lines in sorted(carts().items(), key=lambda kv: -len(kv[1])):
        items = ", ".join(f'<span class="nw"><a class="mono" href="{E(x["url"])}">{E(x["code"])}</a> × {x["n"]}</span>'
                          + (f' ({E(x["eta"])})' if x["soon"] else "") for x in lines)
        out += (f'<tr><td><b>{E(seller)}</b></td><td>{len(lines)}</td><td>{usd(sum(x["cost"] for x in lines))}</td>'
                f'<td>{items}</td></tr>')
    return out


def board_section():
    w, h = v2_board.W, v2_board.H
    return f"""<section class="band cat" id="board"><div class="wrap">
<h2>Board: about {w:.0f} × {h:.0f} mm, on 6 layers</h2>
<p class="lede">That is about {w * h / v2_board.V1_W / v2_board.V1_H:.1f} times the area of V1's {v2_board.V1_W:.0f} × {v2_board.V1_H} mm. The 1 W radio covers a third of one side, and the two GPS receivers and three terminal blocks cover about a quarter of the other. Every part is placed at its real size with no overlaps, including the optional servo parts, and {v2_board.FILL:.0%} of both sides is covered, which is dense. Drawing the traces may add 5–10 mm.</p>
{v2_board.pictures()}
<p class="cap">Drawn by KiCad from real footprints and 3D models. The S1216F8 GPS receiver is shown as a u-blox NEO-M8N of the same size, because nobody offers its model.</p>
<h3>Where things are, and why</h3>
<ul class="why">
<li><b>Antenna end:</b> the LoRa connector sits on the edge with the radio right behind it, on the back. Each GPS receiver sits right below its own antenna socket, on the front.</li>
<li><b>Laptop side:</b> USB-C, debug port, both buttons, the status light and Bluetooth, whose antenna must be at an edge.</li>
<li><b>Wiring side:</b> expansion port, I²C, breakwires, servos, the 5 V output and the pyro battery.</li>
<li><b>Middle:</b> the processor with its crystal and flight log beside it, and the sensors together on the centre line, away from the converters, the buzzer and the high currents.</li>
<li><b>Aft end:</b> three terminal blocks around the two tall capacitors: main battery and power switch on the left, 5 V output and pyro battery on the right, e-matches on the aft edge. The high currents stay in this half. Each firing channel sits right above its own two pins, numbered 1 to 4 from the left.</li></ul>
{v2_board.figure()}
<p class="cap">To scale. The back is drawn as you see it when you turn the board over. Orange: radio parts. Dark: connectors, all at the edges. Dashed: no copper under the Bluetooth antenna. Point at a part to see its name. The layout is edited with the drag-and-drop tool in hardware/SpaceNav_V2, and this drawing follows it.</p>
<div class="cols">
<div><h3>Why 6 layers</h3><ul>
<li>Order from the top: parts, ground, signals, power, ground, parts, 1.6 mm in all like V1.</li>
<li>Both outer layers sit next to solid ground, so the 50 Ω antenna traces stay short and narrow.</li>
<li>Two ground layers stand between the 1 W transmitter on the back and the GPS receivers and sensors on the front.</li>
<li>The inner layers carry power and slow signals, which is what lets parts sit on both sides. On 4 layers this board would have to grow.</li></ul></div>
<div><h3>What already made it smaller</h3><ul>
<li>Three 2.54 mm terminal blocks instead of plug-in connectors: 40 × 97 mm became 38 × 82 mm. This arrangement can't get shorter: the servo pins come through the board just behind the radio, and the terminal block and mounting hole fill the rest of that edge.</li>
<li>Three large capacitors instead of five, two of them smaller, and both servo plugs on one stacked header: 82 mm became {h:.0f} mm.</li>
<li>One backup cell for both GPS receivers and a smaller pin expander: that made room for the expansion port without making the board longer.</li>
<li>One 4 × 4 mm chip does all the battery measuring.</li>
<li>Flash inside the processor, and Bluetooth with its antenna inside.</li></ul></div>
<div><h3>Ways to go smaller still</h3><ul>
<li><b>Two stacked boards</b>, about 38 × 50 mm each: radio and power on one, the rest on the other. Costs a board-to-board connector, one more thing that can shake loose.</li>
<li><b>Narrower, not smaller:</b> at V1's 32 mm width it would be about {w * h / v2_board.V1_W:.0f} mm long.</li></ul></div>
</div></div></section>"""


def build_html():
    nav = "".join(f'<a href="#{c["id"]}">{E(c["name"])}</a>' for c in CATS) + '<a href="#board">Board</a><a href="#prices">Prices</a>'
    unpriced = ", ".join(p["mpn"] for p in UNPRICED) or "nothing"
    swapped = "".join(
        f'<li><b class="mono">{E(p["mpn"])}</b> → <a href="{anchor(p)}" class="mono">{E(p["alt"]["mpn"])}</a> '
        f'<span class="fit f-{p["alt"]["fit"].split()[0].lower()}">{E(p["alt"]["fit"])}</span></li>' for p in SWAPPED)
    back = "".join(f'<li><a href="{anchor(p)}" class="mono">{E(p["mpn"])}</a> × {p["qty"]}: '
                   f'{E(PICKS[p["key"]]["seller"])}, {E(PICKS[p["key"]]["eta"])}</li>' for p in BACKORDER)
    fitted = len(FITTED)
    mem = sum(line_total(p) for p in ROWS if p["key"] in ("nand", "fram")) / TOTAL
    five, five_nw = (sum(totals(s, boards=5)[:3]) / 5 for s in (PLAN, PLAN + ("Newark",)))
    sections = "".join(section(c) for c in CATS)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SpaceNav V2 parts</title>
<meta name="claude:search" content="A parts explainer for version 2 of a rocket flight computer board, priced for buying in the United States. It shows every part in a hierarchy, from category to chip to the supporting parts each chip needs, with the reasoning behind each choice, in-stock alternatives for parts that are out of stock in the US, power and pyro circuit diagrams, current limits and efficiency, a GPIO pin map, a floor plan with the estimated board size, and prices. Laid out like an engineering design note on a deep navy and orange theme; also called a bill of materials or BOM explainer.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<style>{CSS}</style>{STACK_JS}</head><body>
<header class="band hero"><div class="wrap hgrid">
<div class="htext"><h1>SpaceNav V2 parts</h1>
<p>An RP2354B flight computer for two-stage flights to about 100 km: two IMUs from different makers, two barometers, a magnetometer, two GPS receivers, a 1 W LoRa radio, Bluetooth for setup, FRAM beside the NAND log, a 1S–3S buck-boost supply, and four pyro channels that each need three independent switches to fire. Priced and stock-checked for building in the United States.</p></div>
<div class="hmap">{hero_map()}</div>
<div class="hmore"><ul class="figs"><li><b>{usd(TOTAL)}</b><span>parts for one board, with about ${DUTY:,.0f} of tariffs</span></li>
<li><b>{usd(SHIP)}</b><span>shipping for one DigiKey and one Mouser order</span></li>
<li><b>{v2_board.W:.0f} × {v2_board.H:.0f} mm</b><span>board size with every part placed, 6 layers</span></li>
<li><b>{fitted}</b><span>fitted part lines</span></li>
<li><b>{len(SWAPPED)}</b><span>lines bought as an in-stock alternative</span></li></ul>
<div><p><b>Do first:</b></p><ol class="todo">
<li>Order the ICM-42686-P from Mouser. It has 44, and no other seller checked has any.</li>
<li>To get the first-choice second IMU, order the LSM6DSV320XTR from Newark, which quotes deliveries from 26 Dec. If that slips, the in-stock LSM6DSV32X fits the same footprint.</li>
<li>Find an apogee GPS. No US seller has the S1216F8-BD, so use V1 stock or ask SkyTraq, and prove on a GPS signal simulator that it keeps a fix and a height above 80 km.</li>
<li>Order the rest from DigiKey and Mouser. The ARM eFuse is a back-order, due 28 Dec.</li>
<li>To fly the 1 W 434 MHz radio in the US, get an amateur radio licence, or switch to the 915 MHz E22-900M30S.</li>
<li>Check every GPIO number against the RP2350 datasheet before layout.</li></ol>
<p><a href="{SHEET_URL}">Open the parts spreadsheet</a>: every seller, price and stock for each part, with totals that follow the number of boards and the sellers you allow.</p></div></div>
</div></header>
<nav class="scroll" aria-label="Sections">{nav}</nav>
{sections}
{board_section()}
<section class="band cat" id="prices"><div class="wrap">
<h2>About ${TOTAL + SHIP:,.0f} for one board's parts, delivered</h2>
<p class="lede">That is {usd(PARTS)} in parts, about {usd(DUTY)} in tariffs and {usd(SHIP)} in shipping, before sales tax, the PCB and assembly. Prices and US stock were read {CHECKED}. Not counted: {E(unpriced)}, which no US seller has, and RobotShop's shipping for the radio. The NAND and FRAM are {mem:.0%} of the parts.</p>
<h3>Which sellers to use</h3>
<div class="scroll"><table class="stack"><thead><tr><th>Order from</th><th>Parts</th><th>Tariffs</th><th>Shipping</th><th>Total</th><th>What changes</th></tr></thead><tbody>{scenario_rows()}</tbody></table></div>
<p class="cap">Mouser shows a tariff rate on each part. DigiKey only says a tariff may apply, so these totals assume Mouser's rate for the same part. For five boards the cost falls to about ${five:,.0f} each from DigiKey and Mouser, and adding Newark then saves roughly ${five - five_nw:,.0f} more per board, before its UK handling fee. {E(one_seller_note())}</p>
<h3>What goes in each order</h3>
<div class="scroll"><table class="stack"><thead><tr><th>Seller</th><th>Lines</th><th>Cost</th><th>Order codes and quantities for one board</th></tr></thead><tbody>{cart_rows()}</tbody></table></div>
<h3>Where the money goes</h3>
<div class="bars">{cost_bars()}</div>
<div class="cols">
<div><h3>Swapped because the first choice is out</h3><ul>{swapped}</ul><h3>Back-orders</h3><ul>{back}</ul></div>
<div><h3>Buying in the US</h3><ul>
<li><b>DigiKey</b> ships from Minnesota: $4.99 by USPS or $8.49 by UPS or FedEx Ground, with no free-shipping threshold stated for US orders.</li>
<li><b>Mouser</b> ships from Texas: 2-day delivery from $9.99. Ground rates only appear in the cart.</li>
<li><b>Newark</b> charges $9.99 on orders under $150 and nothing above, but only from its US stock. The parts checked here mostly ship from the UK, with a separate handling fee and 4–6 business days. It is the backup for the H3LIS331DL, the FRAM and the original 22 µF capacitor.</li>
<li><b>Brokers</b> on Octopart (Worldway, Win Source, Weyland, UnikeyIC, Chipsmall, Bettlink and similar) claim thousands of both missing IMUs. They aren't authorized by the makers, so relabelled, used or badly stored chips can't be ruled out, and a bad IMU can pass on the bench and fail in flight. The spreadsheet lists their offers, but the order plan never uses them. Use one on the bench only, if at all, and check its ID register and a six-position calibration. The makers' own evaluation boards carry genuine chips: $32.46 for the ICM-45686 and $18.66 for the LSM6DSV320X at Mouser.</li>
<li><b>Sales tax</b> depends on your state and is added at checkout.</li></ul></div>
</div>
<p><a class="btn" href="{SHEET_URL}">Open the parts spreadsheet</a></p>
<footer><p>How the offers were checked: Mouser and Newark on their own US pages on 23 Dec 2026; DigiKey on its US pages through an automated summary, most lines on 22 Dec and the terminal blocks, smaller capacitors, hold-up diode and servo header on 24 Dec. Octopart was used to find sellers; only the brokers' prices come from it. RobotShop's page blocks automated reading, so its price comes from a search listing. Specs for the alternatives come from the datasheets linked below, except the ICM-40609-D's, which come from TDK's product listings. Sources: <a href="https://www.digikey.com/en/help-support/delivery-information/delivery-time-and-cost">DigiKey US delivery</a>, <a href="https://www.digikey.com/resources/tariff-resources">DigiKey tariff updates</a>, <a href="https://www.mouser.com/en/best-2-day-shipping/">Mouser 2-day shipping</a>, <a href="https://www.mouser.com/en/section-301-tariff-updates/">Mouser tariff updates</a>, <a href="https://www.newark.com/help/delivery-information">Newark delivery</a>, <a href="https://www.ti.com/lit/ds/symlink/tps25947.pdf">TPS25947</a>, <a href="https://www.ti.com/lit/ds/symlink/tlv755p.pdf">TLV755P</a>, <a href="https://www.ti.com/lit/ds/symlink/tlv757p.pdf">TLV757P</a>, <a href="https://www.ti.com/lit/ds/symlink/tps7a20.pdf">TPS7A20</a>, <a href="https://www.ti.com/lit/ds/symlink/lp5907.pdf">LP5907</a>, <a href="https://invensense.tdk.com/documents/inertial-sensors/datasheet-product-brief/ds-000348-icm-42686-p-datasheet.pdf">ICM-42686-P</a>, <a href="https://invensense.tdk.com/documents/inertial-sensors/datasheet-product-brief/ds-000489-icm-45686-datasheet.pdf">ICM-45686</a>, <a href="https://www.st.com/resource/en/datasheet/lsm6dsv32x.pdf">LSM6DSV32X</a>, <a href="https://www.st.com/resource/en/datasheet/lsm6dsv320x.pdf">LSM6DSV320X</a>, <a href="https://navspark.mybigcommerce.com/content/S1216V8_v0.10.pdf">SkyTraq S1216</a>, <a href="https://navspark.mybigcommerce.com/px1120s-l1-gnss/">PX1120S</a>, <a href="https://www.quectel.com/product/gnss-lg290p/">LG290P</a>, <a href="https://www.st.com/resource/en/datasheet/h3lis331dl.pdf">H3LIS331DL</a>, <a href="https://invensense.tdk.com/wp-content/uploads/2022/07/DS-000330-ICM-40609-D-v1.2.pdf">ICM-40609-D</a>, <a href="https://www.ti.com/lit/ds/symlink/tps63070.pdf">TPS63070</a>, <a href="https://www.ti.com/lit/ds/symlink/ina3221.pdf">INA3221</a>, <a href="https://www.ti.com/lit/ds/symlink/tps62933.pdf">TPS62933</a>, <a href="https://content.u-blox.com/sites/default/files/ANNA-B412_DataSheet_UBX-21028698.pdf">ANNA-B412</a> and its <a href="https://content.u-blox.com/sites/default/files/ANNA-B4_SIM_UBX-21000517.pdf">integration manual</a>, <a href="https://www.hirose.com/product/series/U.FL">Hirose U.FL</a>, <a href="https://www.hirose.com/en/product/series/MMCX">Hirose MMCX</a>, <a href="https://www.infineon.com/dgdl/Infineon-CY15B104QN_CY15V104QN_Excelon(TM)_LP_4-Mbit_(512K_X_8)_Serial_(SPI)_F-RAM-DataSheet-v12_00-EN.pdf">CY15B104QN</a>, <a href="https://voltiq.ru/datasheets/ebyte/E22-400M30S-user-manual.pdf">E22-400M30S manual</a>.</p></footer>
</div></section>
</body></html>
"""


# ---------------------------------------------------------------- order list and spreadsheet
def build_csv(path):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Seller", "Order code", "Manufacturer", "Quantity for one board", "Reference", "Link"])
        for seller, lines in carts().items():
            for x in lines:
                w.writerow([seller, x["code"], x["maker"], x["n"], " ".join(x["keys"]), x["url"]])


def build_xlsx(path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as L
    from openpyxl.worksheet.table import Table, TableStyleInfo

    wb = Workbook()
    grey, bold = PatternFill("solid", fgColor="F3F3F3"), Font(bold=True)
    style = TableStyleInfo(name="TableStyleLight1", showRowStripes=False)
    wrap = Alignment(wrap_text=True, vertical="top")
    money, count, pct = '"$"#,##0.000', "#,##0", "0%"

    # Parts: one row per line, the cheapest allowed seller picked by formula
    ws = wb.active
    ws.title = "Parts"
    top = [("SpaceNav V2 parts list (US)", None), ("Boards to build", 1), ("Buy from DigiKey (1 = yes, 0 = no)", 1),
           ("Buy from Mouser (1 = yes, 0 = no)", 1), ("Buy from Newark (1 = yes, 0 = no)", 0)]
    for r, (a, b) in enumerate(top, 1):
        ws.cell(r, 1, a).font = bold
        if b is not None:
            ws.cell(r, 2, b)
    ws["A1"].font = Font(bold=True, size=14)
    H = 9
    first, last = H + 1, H + len(ROWS)
    cols = ["Category", "Part", "Buy", "Maker", "Qty per board", "Qty needed", "Order qty", "Best seller",
            "Unit $", "Line $ with tariff", "Buy link",
            "DigiKey $ (qty 1)", "DigiKey $ (qty 10)", "DigiKey stock or due by 31 Dec", "DigiKey tariff (assumed)", "DigiKey line $",
            "Mouser $ (qty 1)", "Mouser $ (qty 10)", "Mouser stock or due by 31 Dec", "Mouser tariff", "Mouser line $",
            "Newark $ (qty 1)", "Newark $ (qty 10)", "Newark stock", "Newark order multiple", "Newark line $",
            "Other seller", "Other seller $", "First choice, if this is a substitute", "Substitute fit", "What changes",
            "Description", "Supporting parts / for", "Notes", "DigiKey link", "Mouser link", "Newark link", "Other seller link"]
    c = {n: L(i) for i, n in enumerate(cols, 1)}
    ws["A6"], ws["B6"] = "Parts and tariffs for all boards, $", f"=SUM({c['Line $ with tariff']}{first}:{c['Line $ with tariff']}{last})"
    ws["A7"], ws["B7"] = "Fitted lines without a seller", f'=COUNTIF({c["Best seller"]}{first}:{c["Best seller"]}{last},"No seller")'
    ws["A8"] = (f"US prices in US dollars before sales tax, read {CHECKED}. DigiKey doesn't show its tariff rate, so "
                "Mouser's rate for the same part is assumed. Qty 0 = optional, not fitted. The Offers sheet lists every seller.")
    ws["A6"].font = ws["A7"].font = bold
    ws["B6"].number_format = '"$"#,##0.00'
    by_key = {p["key"]: p for p in ROWS}
    for i, h in enumerate(cols, 1):
        ws.cell(H, i, h).fill = grey
    for r, p in enumerate(ROWS, first):
        b = PICKS.get(p["key"])
        swapped = bool(b) and b["mpn"] != p["mpn"]
        x = p["alt"] if swapped else p
        have = dict(offers(x["mpn"]))
        other = next(iter(OTHER.get(x["mpn"], [])), None) if not set(have) & set(SELLERS) else None
        parent = by_key[p["parent"]]["mpn"] if p["parent"] else ""
        row = {"Category": p["cat"], "Part": p["role"], "Buy": x["mpn"], "Maker": x["maker"], "Qty per board": p["qty"],
               "First choice, if this is a substitute": p["mpn"] if swapped else None,
               "Substitute fit": p["alt"]["fit"] if swapped else None,
               "What changes": p["alt"]["change"] if swapped else None,
               "Description": p["desc"] + (". " + p["why"] if p["why"] else ""),
               "Supporting parts / for": "; ".join(([f"for {parent}"] if parent else []) + p["sup"]), "Notes": p["note"]}
        if other:
            row.update({"Other seller": other[0], "Other seller $": other[1]["p1"], "Other seller link": other[1]["url"]})
        for name in SELLERS:
            o = have.get(name)
            if not o:
                continue
            due = int(o["eta"].split()[0].replace(",", "")) if (name, x["mpn"]) in SOON else 0
            row.update({f"{name} $ (qty 1)": o["p1"], f"{name} $ (qty 10)": o["p10"], f"{name} link": o["url"],
                        ("Newark stock" if name == "Newark" else f"{name} stock or due by 31 Dec"): o["stock"] + due})
            if name == "Newark":
                row["Newark order multiple"] = o["mult"]
            else:
                row["DigiKey tariff (assumed)" if name == "DigiKey" else "Mouser tariff"] = tariff(x["mpn"], name, o)
        for n, v in row.items():
            if v is not None and v != "":
                ws[f"{c[n]}{r}"] = v
        need = f"{c['Qty needed']}{r}"
        ws[need] = f"={c['Qty per board']}{r}*$B$2"
        for name, use in (("DigiKey", "$B$3"), ("Mouser", "$B$4"), ("Newark", "$B$5")):
            p1, p10 = f"{c[name + ' $ (qty 1)']}{r}", f"{c[name + ' $ (qty 10)']}{r}"
            stock = f"{c['Newark stock' if name == 'Newark' else name + ' stock or due by 31 Dec']}{r}"
            if name == "Newark":
                m = f"{c['Newark order multiple']}{r}"
                n1, duty = f"ROUNDUP({need}/{m},0)*{m}", ""
            else:
                t = c["DigiKey tariff (assumed)" if name == "DigiKey" else "Mouser tariff"]
                n1, duty = need, f"*(1+{t}{r})"
            ws[f"{c[name + ' line $']}{r}"] = (
                f'=IF({use}<>1,"",IF({need}=0,"",IF(NOT(ISNUMBER({p1})),"",IF({stock}<{need},"",'
                f'IF(ISNUMBER({p10}),MIN({n1}*{p1},MAX({n1},10)*{p10}),{n1}*{p1}){duty}))))')
        dk, mo, nw = (f"{c[n + ' line $']}{r}" for n in SELLERS)
        best, qty_, unit, line = (f"{c[n]}{r}" for n in ("Best seller", "Order qty", "Unit $", "Line $ with tariff"))
        osell, oprice = f"{c['Other seller']}{r}", f"{c['Other seller $']}{r}"
        low = f"MIN({dk},{mo},{nw})"
        ws[best] = (f'=IF({need}=0,"Not fitted",IF(COUNT({dk},{mo},{nw})=0,IF(ISNUMBER({oprice}),{osell},"No seller"),'
                    f'IF(AND(ISNUMBER({dk}),{dk}={low}),"DigiKey",IF(AND(ISNUMBER({mo}),{mo}={low}),"Mouser","Newark"))))')

        def by_seller(d, m, n, o):
            return f'=IF({best}="DigiKey",{d},IF({best}="Mouser",{m},IF({best}="Newark",{n},IF({best}={osell},{o},""))))'
        q, u = {}, {}
        for name in SELLERS:
            p1, p10 = f"{c[name + ' $ (qty 1)']}{r}", f"{c[name + ' $ (qty 10)']}{r}"
            n1 = (f"ROUNDUP({need}/{c['Newark order multiple']}{r},0)*{c['Newark order multiple']}{r}" if name == "Newark" else need)
            q[name] = f"IF(AND(ISNUMBER({p10}),{n1}<10,10*{p10}<{n1}*{p1}),10,{n1})"
            u[name] = f"IF(AND(ISNUMBER({p10}),{qty_}>=10),{p10},{p1})"
        ws[qty_] = by_seller(*q.values(), need)
        ws[unit] = by_seller(*u.values(), oprice)
        ws[line] = by_seller(dk, mo, nw, f"{need}*{oprice}")
        ws[f"{c['Buy link']}{r}"] = by_seller(*(f'HYPERLINK({c[n + " link"]}{r},"{n}")' for n in SELLERS),
                                              f'HYPERLINK({c["Other seller link"]}{r},{osell})')
        for n in cols:
            cell = ws[f"{c[n]}{r}"]
            if "$" in n:
                cell.number_format = money
            elif "tariff" in n:
                cell.number_format = pct
            elif "stock" in n:
                cell.number_format = count
            if n in ("What changes", "Description", "Supporting parts / for", "Notes"):
                cell.alignment = wrap
    ws.add_table(Table(displayName="PartsList", ref=f"A{H}:{L(len(cols))}{last}", tableStyleInfo=style))
    wide = {"Category": 260, "Part": 210, "Buy": 170, "Maker": 130, "Best seller": 95, "Buy link": 95, "Other seller": 100,
            "First choice, if this is a substitute": 160, "Substitute fit": 110, "What changes": 380, "Description": 320,
            "Supporting parts / for": 300, "Notes": 300, "DigiKey link": 160, "Mouser link": 160, "Newark link": 160,
            "Other seller link": 160}
    for n in cols:
        ws.column_dimensions[c[n]].width = wide.get(n, 90) / 7
    ws.freeze_panes = f"D{first}"

    # Offers: every seller of every part number, bought or not
    of = wb.create_sheet("Offers")
    head = ["Part", "Part number", "Status", "Seller", "Order code", "$ (qty 1)", "$ (qty 10)", "In stock", "Next delivery",
            "Tariff", "Link", "Checked", "Maker, if different"]
    for i, h in enumerate(head, 1):
        of.cell(1, i, h).fill = grey
    lines, done = [], set()
    for p in ROWS:
        b = PICKS.get(p["key"])
        for x in filter(None, (p, p["alt"])):
            if x["mpn"] in done:
                continue
            done.add(x["mpn"])
            status = ("Optional" if not p["qty"] else "Buy" if b and b["mpn"] == x["mpn"] else
                      "First choice, out" if x is p else "Fallback")
            lines += [(p["role"], x["mpn"], status, s_, o) for s_, o in offers(x["mpn"])] or [(p["role"], x["mpn"], status, "No seller found", None)]
    for role, mpn in (("Primary IMU", "ICM-40609-D"), ("GPS, apogee", "LG290P03AAMD")):
        lines += [(role, mpn, "Fallback", s_, o) for s_, o in offers(mpn)]
    for r, (role, mpn, status, seller, o) in enumerate(lines, 2):
        o = o or O(None, None, None, seen=False)
        tar = "included" if o["incl"] else o["tariff"] if o["tariff"] is not None else ("rate not shown" if seller == "DigiKey" else "")
        chk = ("broker, Octopart listing only: don't fly" if o["broker"] else "Octopart listing only" if o["url"] and "octopart" in o["url"]
               else "" if o["p1"] is None else "search listing only" if not o["seen"] else
               f"DigiKey page, {'24' if mpn in CHECKED_24 else '22–23'} Dec 2026" if seller == "DigiKey" else
               f"seller's page, {'24' if mpn in CHECKED_24 else '23'} Dec 2026")
        vals = [role, mpn, status, seller, o["code"] or mpn, o["p1"], o["p10"], o["stock"], o["eta"], tar,
                f'=HYPERLINK("{o["url"]}","Open")' if o["url"] else "", chk, o["maker"]]
        for i, v in enumerate(vals, 1):
            if v is not None and v != "":
                of.cell(r, i, v)
        of.cell(r, 6).number_format = of.cell(r, 7).number_format = money
        of.cell(r, 8).number_format = count
        of.cell(r, 10).number_format = pct
    of.add_table(Table(displayName="OfferList", ref=f"A1:M{len(lines) + 1}", tableStyleInfo=style))
    for col, px in zip("ABCDEFGHIJKLM", (240, 190, 120, 120, 220, 80, 80, 90, 190, 100, 60, 200, 150)):
        of.column_dimensions[col].width = px / 7
    of.freeze_panes = "C2"

    # Order: totals per seller
    o = wb.create_sheet("Order")
    o["A1"] = "Order estimate (US)"
    o["A1"].font = Font(bold=True, size=14)
    for i, h in enumerate(["Seller", "Lines", "Parts and tariffs, $", "Shipping, $", "Total, $", "Shipping and terms", "Source"], 1):
        o.cell(3, i, h).fill = grey
    bs, ln = (f"Parts!${c[n]}${first}:${c[n]}${last}" for n in ("Best seller", "Line $ with tariff"))
    sellers = [
        ("DigiKey", 8.49, "Ships from Minnesota. USPS $4.99, UPS or FedEx Ground $8.49, 2-day $13.99. Tariffs may be added at checkout.",
         "https://www.digikey.com/en/help-support/delivery-information/delivery-time-and-cost"),
        ("Mouser", 9.99, "Ships from Texas. 2-day from $9.99; ground rates only show in the cart. Tariff rate shown on each part.",
         "https://www.mouser.com/en/best-2-day-shipping/"),
        ("Newark", 9.99, "$9.99 under $150, free above, for US stock. UK stock adds a handling fee it doesn't publish and takes 4–6 business days. Prices include tariffs.",
         "https://www.newark.com/help/delivery-information"),
        ("RobotShop", 0, "Radio only. Shipping is shown at checkout: type it here.",
         OTHER["E22-400M30S"][0][1]["url"]),
    ]
    for r, (name, ship, terms, src) in enumerate(sellers, 4):
        o.cell(r, 1, name).font = bold
        o.cell(r, 2, f'=COUNTIF({bs},A{r})')
        o.cell(r, 3, f'=SUMIF({bs},A{r},{ln})')
        o.cell(r, 4, ship)
        o.cell(r, 5, f"=IF(B{r}=0,0,C{r}+D{r})")
        o.cell(r, 6, terms).alignment = wrap
        o.cell(r, 7, src).alignment = wrap
    tail = [("Sales tax rate (enter your state's)", 0, "0.0%"),
            ("Total for all boards, $", "=SUM(E4:E7)*(1+B9)", '"$"#,##0.00'),
            ("Total per board, $", "=B10/Parts!B2", '"$"#,##0.00'),
            ("Fitted lines still without a seller", "=Parts!B7", "0")]
    for r, (a, b, fmt) in enumerate(tail, 9):
        o.cell(r, 1, a).font = bold
        o.cell(r, 2, b).number_format = fmt
    for r in range(4, 8):
        for col in (3, 4, 5):
            o.cell(r, col).number_format = '"$"#,##0.00'
    for col, px in dict(A=260, B=90, C=140, D=90, E=90, F=420, G=380).items():
        o.column_dimensions[col].width = px / 7
    wb.save(path)


if __name__ == "__main__":
    here = Path(__file__)
    here.with_name("v2-parts.html").write_text(build_html(), encoding="utf-8")
    build_csv(here.with_name("v2-bom.csv"))
    if len(sys.argv) > 1:
        build_xlsx(Path(sys.argv[1]))
    print(f"rows {len(ROWS)}  parts {usd(PARTS)} + tariffs {usd(DUTY)} + shipping {usd(SHIP)} = {usd(TOTAL + SHIP)}"
          f"  no seller {[p['mpn'] for p in UNPRICED]}  back-order {[p['key'] for p in BACKORDER]}")
