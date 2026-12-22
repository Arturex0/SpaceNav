#!/usr/bin/env python3
"""Build the SpaceNav V2 parts explainer (HTML) and parts list (.xlsx) from one table.

    python3 docs/hardware/make_v2_parts.py              # writes docs/hardware/v2-parts.html
    python3 docs/hardware/make_v2_parts.py parts.xlsx   # also writes the spreadsheet (needs openpyxl)

Built for buying in the United States. Prices: DigiKey US (digikey.com), US dollars before
sales tax, and US stock, read 22 Dec 2026 through search and product pages. Mouser blocks
automated lookups, so its column is left for the reader to fill in. A part that is out of
stock in the US, or not sold by DigiKey, carries an in-stock alternative (alt=) with a
spec check; totals use the alternative unless you switch that off in the sheet.
"""
import html
import sys
from pathlib import Path
from urllib.parse import quote

E = html.escape
DK_SEARCH = "https://www.digikey.com/en/products/result?keywords={}"
DK = "https://www.digikey.com/en/products/detail/"
MOUSER = "https://www.mouser.com/c/?q={}"
SHEET_URL = "https://claude.ai/artifact/1H6v2j9supbd36t16NUgY9"
CHECKED = "22 Dec 2026"


def A(mpn, maker, dk1, dk10, stock, fit, change, url=None, q=None):
    """An in-stock alternative. fit: Drop-in, Same function, Board change or Compromise."""
    return dict(mpn=mpn, maker=maker, dk1=dk1, dk10=dk10, stock=stock, fit=fit, change=change,
                url=url or DK_SEARCH.format(quote(q or mpn)))


def P(key, role, mpn, maker, qty, dk1=None, dk10=None, stock=None, dk=None, q=None,
      parent=None, desc="", why="", sup=(), note="", usd=None, other=None,
      other_name=None, short=None, alt=None, alt_only=False):
    q = q or mpn
    return dict(key=key, role=role, mpn=mpn, maker=maker, qty=qty, dk1=dk1, dk10=dk10,
                stock=stock, dk=dk or DK_SEARCH.format(quote(q)),
                mouser=MOUSER.format(quote(q)), q=q, parent=parent, desc=desc, why=why,
                sup=list(sup), note=note, usd=usd, other=other, other_name=other_name,
                short=short or mpn, alt=alt, alt_only=alt_only)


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
        P("mcu", "Microcontroller", "RP2354B", "Raspberry Pi", 1, 1.3, None, 4873,
          DK + "raspberry-pi/SC1512-13-A4/28172155", short="RP2354B",
          desc="QFN-80, 2 × Cortex-M33 at 150 MHz, 520 KB SRAM, 2 MB flash in package, 48 GPIO, A4 stepping",
          why="Two cores let one run the sensor and navigation loop while the other handles "
              "radio, logging and the pyro state machine.",
          sup=["100 nF at every IOVDD and DVDD pin, 4.7 µF at the core regulator's input and output",
               "27 Ω series resistors on USB D+ and D−, 2 × 5.1 kΩ pull-downs on the USB-C CC pins",
               "BOOTSEL button pulls the flash chip-select low through 1 kΩ"],
          note="DigiKey lists it as SC1512(13)-A4, described as RP2354B0A4, cut tape from a 13-inch reel. Confirm before ordering."),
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
          other="https://www.lcsc.com/search?q=APS6404L-3SQR-SN", other_name="LCSC",
          desc="QSPI PSRAM, SOP-8, on the flash bus's second chip-select",
          why="Only if a large in-memory buffer is ever needed.",
          sup=["Needs a free chip-select pin (GPIO 0, 8, 19 or 47); all four are used in the pin map below"],
          note="DigiKey sells it only on a MikroE board. LCSC stocks the chip."),
    ])

cat("inertial", "Inertial sensors",
    "Inertial sensors: two IMUs from different makers, so one flaw can't take out both",
    "The ICM-45686 is the navigation IMU: the lowest gyro noise in its class (3.8 mdps/√Hz), "
    "±4000 dps for spin, ±32 g, an 8 KB FIFO and a clock input, so its samples line up with "
    "the processor's clock. The LSM6DSV320X is the cross-check and the high-g channel: its "
    "second accelerometer reads up to ±320 g, which covers motor ignition and ejection shocks. "
    "Different makers means different MEMS processes and firmware. The gyro's sensitivity to g "
    "matters on a 15 g boost, so measure gyro bias at +1 g and −1 g during the six-position "
    "calibration. Neither IMU is in stock in the US, and DigiKey gives no restock date for "
    "either; nor are their close relatives (ICM-42686-P, ICM-42688-P, LSM6DSV16X, "
    "ISM6HG256X). The in-stock set below, ICM-40609-D plus ASM330LHHX plus H3LIS331DL, "
    "covers the same ranges between them, with the compromises listed on each card.",
    [
        P("icm", "Primary IMU", "ICM-45686", "TDK InvenSense", 1, 5.26, 4.525, 0,
          DK + "tdk-invensense/ICM-45686/24374985",
          desc="6-axis, ±32 g, ±4000 dps, 8 KB FIFO, 20-bit FIFO data, clock input",
          why="Low gyro noise and bias drift decide how well attitude holds through coast, when nothing else corrects it.",
          sup=["100 nF on VDD and on VDDIO", "CLKIN from a 32.768 kHz PWM on GPIO25",
               "INT1 to GPIO27; chip-select GPIO9 on the SPI1 sensor bus"],
          note="0 in stock in the US; no restock date (45-week lead time).",
          alt=A("ICM-40609-D", "TDK InvenSense", 5.54, 4.769, 1920, "Compromise",
                "Same maker and the same ±32 g. Its gyro tops out at ±2000 dps instead of ±4000, and "
                "TDK quotes 4.5 mdps/√Hz gyro noise against 3.8, and 100 µg/√Hz for the accelerometer. "
                "It comes in a 3 × 3 mm LGA, not 2.5 × 3 mm, so it needs its own footprint. Check its "
                "clock-input pin in datasheet DS-000330 before relying on the 32.768 kHz clock. With the "
                "ASM330LHHX below, ±4000 dps is still covered, by one sensor instead of two. TDK's "
                "ICM-42686-P would match exactly (±32 g, ±4000 dps) but has none until Oct 2027.",
                url=DK + "tdk-invensense/ICM-40609-D/19200630")),
        P("lsm", "Second IMU, high-g", "LSM6DSV320XTR", "STMicroelectronics", 1, 8.78, 7.602, 0,
          short="LSM6DSV320X",
          desc="6-axis, ±16 g plus ±320 g accelerometers, ±4000 dps gyro, 2.5 × 3 mm LGA-14",
          why="A second, different IMU lets the filter catch one that saturates, sticks or drifts.",
          sup=["100 nF on VDD and on VDDIO", "INT1 to GPIO28; chip-select GPIO15 on SPI1"],
          note="0 in stock in the US; no restock date.",
          alt=A("ASM330LHHXTR", "STMicroelectronics", 10.40, 9.023, 576, "Compromise",
                "Same maker and package size (2.5 × 3 mm LGA-14; compare the pinouts before reusing the "
                "footprint). Same ±16 g and ±4000 dps, 5 mdps/√Hz gyro noise, 3 °/h bias instability, "
                "automotive grade to 105 °C. It has no second high-g accelerometer, so the H3LIS331DL "
                "below takes over above 32 g. ST's ISM6HG256X (±256 g high-g channel) is closer but "
                "has none until Jun 2027.")),
        P("hg", "High-g accelerometer (with the ASM330LHHX)", "H3LIS331DLTR", "STMicroelectronics", 1,
          12.88, 11.214, 3593, short="H3LIS331DL", alt_only=True,
          desc="3-axis ±100/200/400 g, 12-bit, up to 1 kHz, 3 × 3 mm LGA-16",
          why="Only needed while the LSM6DSV320X is unavailable. It reads the ignition and ejection "
              "shocks above the ICM-40609-D's ±32 g. Coarser than the LSM's high-g channel: 49 mg per "
              "count at ±100 g, 15 mg/√Hz noise and up to ±1 g offset, which is fine for peaks but not "
              "for integrating velocity. Takes the place of the ADXL375 option (none until Feb 2027).",
          sup=["100 nF on Vdd and on Vdd_IO",
               "On I2C1 at 400 kHz beside the pin expander, since no chip-select pin is left; CS tied high selects I2C",
               "Polled at up to 1 kHz"],
          note="Counted only when the alternatives are used."),
        P("mmc", "Magnetometer", "MMC5983MA", "Memsic", 1, 3.32, 2.829, 70231,
          DK + "memsic-inc/MMC5983MA/10452795",
          desc="3-axis, 18-bit, SET/RESET, 3 × 3 mm LGA-16",
          why="SET/RESET removes its own offset, so heading doesn't drift with temperature. It sets attitude on the pad and tracks roll in coast.",
          sup=["Decoupling and the SET/RESET capacitor per the datasheet",
               "INT to GPIO29; chip-select GPIO31 on SPI1",
               "At least 10 mm from pyro traces, battery wires and the buzzer"]),
        P("sch", "Navigation-grade gyro (optional)", "SCH16T-K10", "Murata", 0, short="SCH16T (option)",
          desc="±2000 dps gyro (bias about 2 °/h) and ±16 g accelerometer, SafeSPI, SOIC-24, about $100",
          why="The upgrade if attitude through a long coast needs to be better than any consumer IMU allows.",
          sup=["Supply and decoupling per the Murata datasheet"],
          note="Not sold by DigiKey. Check Mouser or ask Murata."),
    ])

cat("baro", "Barometers",
    "Barometers: MS5611 for the full range, BMP581 for low noise near the ground",
    "Two sensors of different kinds (piezo-resistive MS5611, capacitive BMP581) cross-check "
    "apogee and the main-chute altitude. Above about 31 km the air is below the MS5611's "
    "10 mbar floor, and GPS and the inertial sensors take over. V1 had the MS5611's PS pin on "
    "3V3, which selects I2C; V2 ties it low for SPI, and gives each baro its own chip-select "
    "on the sensor bus instead of sharing the radio's.",
    [
        P("ms5611", "Baro, full range", "MS561101BA03-50", "TE Connectivity", 1, 12.25, 10.675, 7719,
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
          desc="Same receiver as V1; datasheets disagree on AND or OR logic",
          why="Prove it keeps a fix above 18 km at under 515 m/s with a GPS signal simulator, over coax with attenuators, never radiated. If it fails, try Quectel's LG290P with its high-altitude firmware.",
          sup=["UART1 on GPIO4/5, PPS to GPIO7, reset from the pin expander"],
          note="Not sold by DigiKey or Mouser; V1 stock or SkyTraq direct."),
        P("ufl", "U.FL connectors", "U.FL-R-SMT-1(10)", "Hirose", 3, 1.67, 1.417, 421218,
          parent="maxm10", desc="One per GPS and one for the radio"),
        P("gnssant", "GNSS antennas", "2065600100", "Molex", 2, 4.16, None, 2025,
          parent="maxm10", desc="Passive flexible patch, 1575 MHz, 100 mm U.FL cable, adhesive",
          why="Stuck inside a non-conductive section; the receivers' built-in LNA drives it directly.",
          note="Sold in bags; no qty-10 price listed."),
        P("bkp", "GPS backup cells", "MS621FE-FL11E", "Seiko", 2, 2.66, 2.215, 30876, parent="maxm10",
          desc="3 V rechargeable lithium coin, 6.8 mm",
          why="Keeps the time and satellite data between power-ups, for fixes in seconds instead of minutes.",
          sup=["Charged from 3V3 through a resistor and a Schottky diode"],
          note="Sold as a tray part at DigiKey US."),
    ])

cat("radio", "Radio",
    "Radio: 1 W LoRa on 434 MHz that still talks to the V1 ground station",
    "At 100 km the path loss on 434 MHz is about 125 dB, which leaves the 17 dBm SX1276 too "
    "little margin when the antenna points a null at the ground. The E22-400M30S transmits at "
    "30 dBm and hears better through its LNA. Its SX1268 interoperates over the air with the "
    "SX127x ground side (sync word 0x1424 matches 0x12). Its TCXO holds frequency through "
    "temperature swings, which matters at SF11 and 125 kHz. A fore and aft antenna through an "
    "RF switch rated for 1 W, and a circularly polarized ground antenna, fill the overhead null.",
    [
        P("e22", "LoRa module, 1 W", "E22-400M30S", "Ebyte", 1, usd=6.37,
          other="https://www.lcsc.com/product-detail/C411292.html", other_name="LCSC",
          desc="SX1268 + power amplifier + LNA + TCXO, 30 dBm, 410–493 MHz, 38.5 × 24 mm",
          why="It draws about 650 mA when transmitting and needs 5 V for full power, so it gets its own rail.",
          sup=["5 V from the second TPS63070", "Chip-select GPIO17 on SPI0; BUSY, RESET, DIO1 on GPIO23, 24, 26",
               "U.FL to an off-board antenna"],
          note="Not sold by DigiKey or Mouser. LCSC listed it at US$6.25–6.37 (search snapshot), before "
               "import duty. In the US, 1 W at 433 MHz needs an amateur radio licence (Technician or higher): "
               "434 MHz is in the 70 cm amateur band, and licence-free transmitters there are limited to very "
               "low power. Ebyte's 915 MHz E22-900M30S can run licence-free under the FCC's Part 15 rules, "
               "but won't talk to the 434 MHz V1 ground station."),
        P("inv", "RXEN inverter", "SN74LVC1G04DBVR", "Texas Instruments", 1, 0.19, 0.127, 368659,
          DK + "texas-instruments/SN74LVC1G04DBVR/385716", parent="e22", desc="Single inverter, SOT-23-5",
          why="DIO2 drives TXEN directly and RXEN through the inverter, so the RF switch follows the radio with no extra pin."),
        P("e22cap", "Radio bulk capacitor", "EEH-ZC1E221P", "Panasonic", 1, 1.19, 0.761, 5131,
          parent="e22", desc="220 µF 25 V hybrid polymer, at the module's supply pin"),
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
          note="DigiKey's price looked high; check before ordering."),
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
    <div class="box">SMBJ14A<small>TVS</small></div><i></i>
    <div class="box key">TPS259470A eFuse<small>reverse polarity, current limit, blocks backflow</small></div><i></i>
    <div class="box bus">VSYS<small>2 × 220 µF hold-up · VBAT divider → GPIO40</small></div>
  </div>
  <div class="row"><div class="box">USB 5 V<small>bench</small></div><i></i><div class="box">LM66100<small>ideal diode</small></div><i></i><div class="box bus">VSYS</div></div>
  <ul class="tree2">
    <li><div class="box key">TPS63070 → 3.6 V</div>
      <ul>
        <li><div class="box">TLV75533P → 3V3 digital<small>processor, NAND, FRAM, GPS, expander</small></div></li>
        <li><div class="box">TPS7A2033P → 3V3 sensors<small>IMUs, magnetometer, baros; EN power-cycles them</small></div></li>
      </ul></li>
    <li><div class="box key">TPS63070 → 5.0 V</div>
      <ul><li><div class="box">Radio, buzzer, switched outputs<small>servos get their own converter if fitted</small></div></li></ul></li>
  </ul>
</div>
<p class="cap">A buck can't make 3.6 V from a 3.3 V cell and a boost can't take 12.6 V, so the converter is a buck-boost. Hold-up needed for 10 ms at 0.5 W: C = 2·P·t / (V₁² − V₂²), about 1 mF on 1S but only 85 µF on 3S.</p>
"""

cat("power", "Power",
    "Power: a buck-boost from 1S to 3S, then two quiet LDOs",
    "The TPS63070 takes 2–16 V, so a full 3S pack has headroom, and gives 2 A in both buck and "
    "boost. The same part makes the radio's 5 V, so there is one layout to get right. Making "
    "3.6 V and dropping it to 3.3 V with LDOs costs about 8% efficiency and buys clean supplies "
    "for the IMUs, plus an enable pin that fully power-cycles a stuck sensor. The eFuse "
    "replaces V1's P-FET, which had no gate pull-down and no clear reverse-polarity protection.",
    [
        P("pwr_hdr", "Battery connector, header", "1843606", "Phoenix Contact", 1, 0.82, 0.676, 6662,
          short="MCV 1,5/2-GF-3,5", desc="MCV 1,5/2-GF-3,5: 2-pin 3.5 mm pluggable header with screw flange, 8 A",
          why="The plug screws to the header, so it can't shake loose at ejection."),
        P("pwr_plug", "Battery connector, plug", "1847055", "Phoenix Contact", 1, 2.37, 1.927, 0,
          DK + "phoenix-contact/1847055/2527924", parent="pwr_hdr",
          desc="MC 1,5/2-STF-3,5: plug with screw flange",
          note="0 in stock in the US; 250 due 24 Dec 2026.",
          alt=A("1966091", "Phoenix Contact", 3.34, 2.714, 160, "Same function",
                "FMC 1,5/2-STF-3,5: Phoenix's push-in-spring plug in the same 3.5 mm COMBICON MC family, with "
                "a mating flange; wires push in instead of being screwed down (0.2–1.5 mm², 8 A). DigiKey "
                "doesn't list which headers it mates with, so confirm the MCV 1,5/2-GF-3,5 header in "
                "Phoenix's matching-products list first. Or back-order the original: 250 are due 24 Dec 2026.",
                url=DK + "phoenix-contact/1966091/2526242")),
        P("pwr_tvs", "Input TVS", "SMBJ14A", "Littelfuse", 1, 0.5, None, 0,
          DK + "littelfuse-inc/SMBJ14A/285978", desc="14 V standoff, 23.2 V clamp, SMB",
          why="Clamps spikes from long battery leads before they reach the eFuse.",
          note="0 in stock in the US; no restock date.",
          alt=A("SMBJ14A-E3/52", "Vishay", 0.56, 0.348, 7549, "Drop-in",
                "The same JEDEC SMBJ14A from another maker, in the same SMB package: 14 V standoff, "
                "23.2 V clamp at 25.9 A.")),
        P("efuse", "Input eFuse (auto-retry)", "TPS259470ARPWR", "Texas Instruments", 1, 1.95, 1.434, 0,
          DK + "texas-instruments/TPS259470ARPWR/14123984", short="TPS259470A",
          desc="2.7–23 V, 5.5 A, 28 mΩ, survives −15 V reversed input, blocks reverse current, 2 × 2 mm",
          why="Its enable pin turns the board on, so the screw switch carries almost no current, and an RC on it rides out switch chatter at ejection.",
          sup=["Current-limit resistor; dV/dt capacitor", "Enable from the screw switch through an RC"],
          note="0 in stock in the US; 3,000 due 8 Jul 2027. TI's comparison table confirms A is auto-retry, L latch-off.",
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
        P("buckboost", "Buck-boost converters", "TPS63070RNMR", "Texas Instruments", 2, 3.37, 2.526, 39399,
          short="TPS63070 × 2", desc="2–16 V in, 2.5–9 V out, 2 A, 15-pin VQFN",
          why="One makes 3.6 V for the LDOs, one makes 5 V for the radio.",
          sup=["2 × 10 µF 25 V in, 3 × 22 µF out, feedback divider per converter"]),
        P("bbl", "Buck-boost inductors", "XFL4020-152MEC", "Coilcraft", 2, parent="buckboost",
          desc="1.5 µH, 4 × 4 × 2.1 mm; saturation current must clear the converter's ~4 A switch limit",
          note="Not sold by DigiKey. Coilcraft and Mouser sell it.",
          alt=A("74438357015", "Würth Elektronik", 1.69, 1.607, 2705, "Board change",
                "1.5 µH, 8.5 A saturation, 6.2 A rated, 20 mΩ maximum: well clear of the converter's ~4 A "
                "switch limit. It measures 4.1 × 4.1 mm and is 3.1 mm tall against the XFL4020's 2.1 mm, so it "
                "needs its own footprint and the extra height.")),
        P("ldo_d", "LDO, 3.3 V digital", "TLV75533PDBVR", "Texas Instruments", 1, 0.42, 0.293, 0,
          short="TLV75533P", desc="500 mA, SOT-23-5",
          sup=["1 µF in and out"], note="0 in stock in the US; 3,000 due 27 May 2027.",
          alt=A("TLV75733PDBVR", "Texas Instruments", 0.34, 0.236, 22033, "Drop-in",
                "The 1 A part of the same family: identical SOT-23-5 pinout (IN 1, GND 2, EN 3, NC 4, OUT 5), "
                "active output discharge, 1.45–5.5 V input, 25 µA quiescent current. Dropout per amp is the "
                "same, about 0.3 Ω (150 mV at 500 mA for the TLV755P, 300 mV at 1 A for this one), so the "
                "3.6 V rail leaves the same headroom.")),
        P("ldo_s", "LDO, 3.3 V sensors (low noise)", "TPS7A2033PDBVR", "Texas Instruments", 1, 0.35, 0.245, 0,
          short="TPS7A2033P", desc="300 mA, ultra-low noise, SOT-23-5",
          sup=["1 µF in and out; enable from the pin expander"], note="0 in stock in the US; 3,000 due 13 May 2027.",
          alt=A("LP5907MFX-3.3/NOPB", "Texas Instruments", 0.66, 0.471, 203484, "Drop-in",
                "Same SOT-23-5 pinout (IN 1, GND 2, EN 3, NC 4, OUT 5) and output discharge when disabled. "
                "Noise is slightly lower (under 6.5 against 7 µVrms); supply rejection at 1 kHz is lower (82 "
                "against 95 dB); it gives 250 mA instead of 300 and needs at least 2.2 V in. The sensors draw "
                "far less than 250 mA from the 3.6 V rail, so none of that limits it.")),
        P("holdup", "Hold-up capacitors", "EEH-ZC1E221P", "Panasonic", 2, 1.19, 0.761, 5131,
          desc="220 µF 25 V hybrid polymer, 27 mΩ",
          why="Carry the logic through a voltage dip or a connector bounce.",
          sup=["Fit about 1 mF in total (5 of these) if you fly 1S",
               "VBAT divider 100 kΩ / 22 kΩ with 100 nF into GPIO40"]),
    ], extra=POWER_FLOW)

PYRO_FLOW = """
<div class="flow" role="img" aria-label="Pyro chain: pyro battery, physical arm switch, TVS and reservoir capacitors, ARM eFuse, pyro rail, e-match, firing FET, shunt to pyro ground.">
  <div class="row">
    <div class="box">Pyro battery<small>2S recommended · VPYRO → GPIO41</small></div><i></i>
    <div class="box key">Arm switch<small>off-board, switch 1</small></div><i></i>
    <div class="box">SMBJ14A + 2 × 220 µF<small>reservoir, 10 kΩ bleed</small></div><i></i>
    <div class="box key">TPS259470L ARM<small>switch 2 · ≈5 A latch-off · EN from heartbeat</small></div>
  </div>
  <div class="row">
    <div class="box bus">PYRO_RAIL<small>from the ARM eFuse · → GPIO42</small></div><i></i>
    <div class="box">E-match 1–4<small>3.5 mm screw terminals, SMF15A each · CONT divider → GPIO43–46</small></div><i></i>
    <div class="box key">AO3400A FIRE 1–4<small>switch 3 · GPIO34–37</small></div><i></i>
    <div class="box">10 mΩ shunt → pyro ground<small>INA180 → GPIO47 confirms the fire</small></div>
  </div>
</div>
<p class="cap">A 10 kΩ resistor across the ARM eFuse lets about 1 mA through for the continuity check before arming. Even with a firing FET failed short, that is orders of magnitude below what any e-match needs.</p>
<div class="scroll"><table class="stack">
<thead><tr><th>Setup</th><th>How</th><th>When</th></tr></thead>
<tbody>
<tr><td><b>Separate batteries (default)</b></td><td>The pyro battery feeds only pyro. Logic runs from the main battery or USB.</td><td>Two-stage flights, and anything that matters. A shorted match or a 2–5 A firing dip can't touch the logic, and the avionics can be powered with pyro physically dead.</td></tr>
<tr><td><b>Single battery</b></td><td>A solder jumper ties the main battery at its connector (before the logic eFuse) to the pyro input (before the arm switch). The logic eFuse blocks backflow and the hold-up capacitors carry the logic through the dip.</td><td>Simple flights.</td></tr>
<tr><td><b>Backup logic power (option)</b></td><td>A third TPS25947 as an ideal diode from the pyro side, before the ARM eFuse, into VSYS. The logic runs from whichever battery is higher.</td><td>Redundancy if the main connector pops at ejection. Needs the arm switch on, and drains the pyro battery.</td></tr>
</tbody></table></div>
<p class="cap">Never automatic: choose with jumpers. The board measures VBAT and VPYRO and refuses to arm if VPYRO is low.</p>
"""

cat("pyro", "Pyro",
    "Pyro: three independent switches between the battery and each e-match",
    "The physical arm switch cuts pyro power whatever the firmware does. The ARM eFuse limits "
    "current, so a shorted match can't collapse the battery, and its enable comes from a charge "
    "pump fed by a PWM heartbeat: if the processor crashes or its pin sticks high or low, ARM "
    "drops within milliseconds. The firing FETs sit on the low side, so once a pulse ends, a "
    "match that burned through to a short is disconnected. Reservoir capacitors go before the "
    "ARM eFuse, never after it: 200 µF at 12 V stores enough to fire a match after disarming.",
    [
        P("arm", "ARM eFuse (latch-off)", "TPS259470LRPWR", "Texas Instruments", 1, 1.95, 1.434, 0,
          short="TPS259470L",
          desc="Same eFuse family as the input, latch-off variant",
          why="Latches off after a fault and stays off until re-armed.",
          sup=["Current limit set to about 5 A", "100 kΩ pull-down on EN"],
          note="0 in stock in the US; 2,864 due 28 Dec 2026, so back-order it first.",
          alt=A("TPS259474LRPWR", "Texas Instruments", 1.95, 1.434, 40990, "Compromise",
                "Same family, package, adjustable overvoltage cut-off and latch-off. Its overcurrent response "
                "is a circuit breaker: current between the limit and twice the limit is allowed for the ITIMER "
                "blanking time, then the switch turns off and latches. The TPS259470L instead holds the current "
                "at the limit. Set the limit above the firing current and the blanking time longer than the "
                "firing pulse. Pins 3 and 4 become PG and PGTH, so there is no fault flag.")),
        P("hb", "Heartbeat charge pump", "BAT54S,215", "Nexperia", 1, 0.14, 0.087, 0,
          DK + "nexperia-usa-inc/BAT54S-215/763218", parent="arm",
          desc="Dual Schottky, SOT-23", note="0 in stock in the US; 3,000 due 20 Dec 2027.",
          alt=A("BAT54SLT1G", "onsemi", 0.16, 0.099, 4146272, "Drop-in",
                "The same BAT54S series pair from onsemi: two 30 V, 200 mA Schottky diodes in SOT-23.",
                url=DK + "onsemi/BAT54SLT1G/918317"),
          why="PWM on GPIO14 through two 100 nF capacitors and this diode pair makes the ARM enable; a steady pin makes nothing."),
        P("pyro_tvs", "Pyro TVS", "SMBJ14A", "Littelfuse", 1, 0.5, None, 0,
          DK + "littelfuse-inc/SMBJ14A/285978", parent="arm", desc="Across the pyro input",
          note="0 in stock in the US; no restock date.",
          alt=A("SMBJ14A-E3/52", "Vishay", 0.56, 0.348, 7549, "Drop-in",
                "The same JEDEC SMBJ14A from another maker, in the same SMB package: 14 V standoff, "
                "23.2 V clamp at 25.9 A.")),
        P("resv", "Reservoir capacitors", "EEH-ZC1E221P", "Panasonic", 2, 1.19, 0.761, 5131,
          parent="arm", desc="220 µF 25 V polymer, battery side of the ARM eFuse, with a 10 kΩ bleed",
          why="Supply the firing spike and hide the battery wire's resistance."),
        P("fet", "Firing FETs", "AO3400A", "Alpha & Omega", 5, 0.52, 0.322, 7553,
          DK + "alpha-omega-semiconductor-inc/AO3400A/1855772",
          desc="30 V, 5.7 A, logic-level N-channel, SOT-23",
          why="Fully on from a 3.3 V pin. Four fire the channels; the fifth drives the buzzer.",
          sup=["100 Ω gate resistor and 100 kΩ pull-down each",
               "Continuity divider from each channel node to GPIO43–46"],
          note="Stand-in for the IRLML6344 (30 V, 29 mΩ), which is out of stock with a 52-week lead time."),
        P("fet_alt", "Firing FETs (preferred, long lead)", "IRLML6344TRPBF", "Infineon", 0, 0.47, 0.291, 0,
          parent="fet", desc="30 V, 5 A, 29 mΩ at 4.5 V", note="0 in stock, 52-week lead time."),
        P("chtvs", "Channel TVS", "SMF15A", "Littelfuse", 4, 0.53, None, 0,
          DK + "littelfuse-inc/SMF15A/3672397", parent="fet", desc="15 V standoff, SOD-123FL, one per output",
          note="0 in stock in the US; no restock date.",
          alt=A("SMF15A-TP", "Micro Commercial (MCC)", 0.39, 0.238, 14594, "Drop-in",
                "The same SMF15A ratings in SOD-123FL: 15 V standoff, 24.4 V clamp at 8.2 A.")),
        P("ina", "Firing-current amplifier", "INA180A2IDBVR", "Texas Instruments", 1, 0.58, 0.412, 30979,
          short="INA180A2", desc="Gain 50, SOT-23-5",
          why="Logs each fire, for example 2.3 A for 18 ms then open, so you know the match fired and when.",
          sup=["Output to GPIO47 (ADC)"]),
        P("shunt", "Current shunt", "WSL2010R0100FEA", "Vishay Dale", 1, 0.75, 0.454, 204681,
          DK + "vishay-dale/WSL2010R0100FEA/712517", parent="ina", desc="10 mΩ, 1%, 0.5 W, 2010, in the pyro return"),
        P("py_hdr", "Pyro connectors, header", "1843606", "Phoenix Contact", 5, 0.82, 0.676, 6662,
          short="MCV 1,5/2-GF-3,5 × 5", desc="Pyro battery plus four channels",
          sup=["Pyro ground joins logic ground at one point, near the battery inputs"]),
        P("py_plug", "Pyro connectors, plug", "1847055", "Phoenix Contact", 5, 2.37, 1.927, 0,
          DK + "phoenix-contact/1847055/2527924", parent="py_hdr", desc="MC 1,5/2-STF-3,5",
          note="0 in stock in the US; 250 due 24 Dec 2026.",
          alt=A("1966091", "Phoenix Contact", 3.34, 2.714, 160, "Same function",
                "FMC 1,5/2-STF-3,5: Phoenix's push-in-spring plug in the same 3.5 mm COMBICON MC family, with "
                "a mating flange; wires push in instead of being screwed down (0.2–1.5 mm², 8 A). DigiKey "
                "doesn't list which headers it mates with, so confirm the MCV 1,5/2-GF-3,5 header in "
                "Phoenix's matching-products list first. Or back-order the original: 250 are due 24 Dec 2026.",
                url=DK + "phoenix-contact/1966091/2526242")),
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
    ("22", "FRAM chip-select", "cs"), ("23, 24", "Radio BUSY, RESET", "in"),
    ("25", "IMU clock, 32.768 kHz (PWM)", "time"), ("26", "Radio DIO1 interrupt", "in"),
    ("27, 28, 29", "ICM, LSM, MMC interrupts", "in"), ("30", "Pin expander interrupt", "in"),
    ("31, 32, 33", "MMC5983MA, MS5611, BMP581 chip-selects", "cs"), ("34–37", "FIRE 1–4", "pyro"),
    ("38, 39", "Breakwire 1, 2", "in"), ("40", "ADC: battery voltage", "adc"),
    ("41, 42", "ADC: pyro battery, pyro rail", "adc"), ("43–46", "ADC: continuity 1–4", "adc"),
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
<li><b>On the expander:</b> RGB LED, button, USB-present sense, both GPS resets, sensor-rail and radio-rail enables, two switched outputs, servo-rail enable, antenna switch. 13 of its 16 pins; 3 spare.</li>
<li><b>With the in-stock IMU alternatives:</b> the ICM-40609-D and ASM330LHHX take the ICM-45686 and LSM6DSV320X chip-selects and interrupts, and the H3LIS331DL goes on I2C1 beside the expander, because no chip-select pin is left.</li>
<li><b>Never on the expander:</b> firing pins, ARM, chip-selects, interrupts, PPS or breakwires. They need the processor's own pins.</li>
<li><b>Pull-downs and pull-ups:</b> 100 kΩ pull-downs on all firing pins and ARM; 10 kΩ pull-ups on every chip-select, so nothing fights over a bus during boot.</li>
<li><b>Off-board lines:</b> a series resistor and ESD protection on breakwires, servos and outputs. The A4's 5 V-tolerant pins tolerate 5 V only while the chip is powered.</li>
<li><b>Out of pins:</b> an RS-485 link between stages would take the two servo pins; six pyro channels would need an external ADC for continuity, since all 8 analog inputs are used.</li>
<li><b>Before layout:</b> check every number against the RP2350 datasheet's pin function table.</li>
</ul>
"""

cat("gpio", "GPIO and I/O",
    "GPIO: all 48 pins used, slow signals moved to an I2C expander",
    "Analog inputs exist only on GPIO40–47; SPI, UART and I2C appear only at fixed pins; PWM "
    "pins come in pairs that share one frequency. This map keeps every PWM function within "
    "GPIO0–29, where the mapping is the same as the RP2040's, and gives each sensor its own "
    "chip-select and interrupt on a bus the radio doesn't share.",
    [
        P("exp", "GPIO expander", "TCA9555PWR", "Texas Instruments", 1, 2.45, 1.815, 31911,
          DK + "texas-instruments/TCA9555PWR/2094642", short="TCA9555",
          desc="16-bit I2C expander with interrupt output, TSSOP-24",
          sup=["4.7 kΩ I2C pull-ups; interrupt to GPIO30"]),
        P("led", "RGB status LED", "APTF1616SEEZGQBDC", "Kingbright", 1, 1.18, 0.827, 50379,
          parent="exp", desc="1.6 × 1.6 mm, common anode", sup=["3 resistors, driven by the expander"]),
        P("buz", "Buzzer", "CMT-8540S-SMT-TR", "Same Sky (CUI)", 1, 4.25, 3.241, 23626,
          short="CMT-8540S", desc="Magnetic, 5 V, 150 mA, 4 kHz, 8.5 mm",
          why="On the board this time (V1 had it off-board), for arming beeps and the recovery search.",
          sup=["PWM on GPIO20 through an AO3400A, with a flyback diode, from the 5 V rail"]),
        P("lsw", "Switched outputs (camera and similar)", "TPS22918DBVR", "Texas Instruments", 2, 0.59, 0.414, 9402,
          short="TPS22918 × 2", desc="5.5 V, 2 A load switch, SOT-23-6",
          sup=["Enable from the expander"]),
        P("qwiic", "I2C expansion connector", "SM04B-SRSS-TB", "JST", 1, 0.51, 0.433, 176615,
          short="JST SH 4-pin", desc="4-pin JST SH, Qwiic / STEMMA QT pinout"),
        P("bwc", "Breakwire connector", "SM04B-GHS-TB", "JST", 1, 0.39, 0.33, 44505,
          short="JST GH 4-pin", desc="4-pin JST GH, locking",
          sup=["1 kΩ series resistor and pull-up per line"]),
        P("esd", "ESD arrays for off-board lines", "TPD4E05U06DQAR", "Texas Instruments", 2, 0.86, 0.531, 580511,
          DK + "texas-instruments/TPD4E05U06DQAR/3996774", short="TPD4E05U06 × 2",
          desc="4-channel, USON-10", why="Breakwires, servos and switched outputs."),
    ], extra=GPIO_EXTRA)

cat("passives", "Passives",
    "Passives across the board",
    "Counts are estimates for the whole board; the schematic will settle them. Any equivalent "
    "part with the same value, voltage and dielectric works.",
    [
        P("c100n", "100 nF 16 V X7R 0402", "GRM155R71C104KA88D", "Murata", 40, 0.1, 0.025, 11141182,
          desc="Decoupling at every IC supply pin"),
        P("c1u", "1 µF 25 V X5R 0402", "CL05A105KA5NQNC", "Samsung", 12, 0.19, 0.109, 1060395,
          desc="LDO inputs and outputs, sensor supplies"),
        P("c4u7", "4.7 µF 25 V X5R 0603", "CL10A475KA8NQNC", "Samsung", 8, 0.39, 0.23, 89652,
          desc="Processor core regulator, bulk on each rail", note="DigiKey marks it not for new designs."),
        P("c10u", "10 µF 25 V X5R 0805", "GRM21BR61E106KA73L", "Murata", 10, 0.17, 0.095, 1562284,
          desc="Converter inputs (VSYS reaches 12.6 V)"),
        P("c22u", "22 µF 10 V X5R 0805", "GRM21BR61A226ME44L", "Murata", 6, 0.32, 0.187, 0,
          desc="Converter outputs", note="0 in stock in the US; 3,000 due 23 Mar 2027.",
          alt=A("LMK212BJ226MG-T", "Taiyo Yuden", 0.46, 0.275, 103956, "Drop-in",
                "Same 22 µF, 10 V, X5R, 0805, ±20%. DigiKey marks it not for new designs. If the layout has "
                "room, a 22 µF 25 V 1206 (Samsung CL31A226KAHNNNE, 497 in stock) keeps more of its "
                "capacitance at 5 V.")),
        P("c15p", "15 pF 50 V C0G 0402", "GRM1555C1H150JA01D", "Murata", 2, 0.1, 0.023, 54395,
          desc="Crystal load capacitors"),
        P("res", "Resistors, 0402 1% (priced as 10 kΩ)", "RC0402FR-0710KL", "Yageo", 60, 0.1, 0.023, 11762561,
          desc="Pull-ups, dividers, gate resistors, CC resistors"),
    ])

ROWS = [p for c in CATS for p in c["parts"]]


# ---------------------------------------------------------------- prices
def qty_unit(price1, price10, qty):
    if price1 is None:
        return None
    return price10 if (qty >= 10 and price10 is not None) else price1


def uses_alt(p):
    """Buy the alternative when the part is out of stock in the US or not sold by DigiKey."""
    return bool(p["alt"]) and (p["dk1"] is None or p["stock"] == 0)


def qty(p, alts=True):
    return 0 if (p["alt_only"] and not alts) else p["qty"]


def best(p, alts=True):
    """(unit $, seller, url, what you buy) or None."""
    if alts and uses_alt(p):
        a = p["alt"]
        return (qty_unit(a["dk1"], a["dk10"], p["qty"]), "DigiKey", a["url"], a["mpn"])
    opts = []
    if p["dk1"] is not None:
        opts.append((qty_unit(p["dk1"], p["dk10"], p["qty"]), "DigiKey", p["dk"], p["mpn"]))
    if p["usd"] is not None:
        opts.append((p["usd"], p["other_name"], p["other"], p["mpn"]))
    return min(opts) if opts else None


def line_total(p, alts=True):
    b = best(p, alts)
    return b[0] * qty(p, alts) if b else 0.0


TOTAL = sum(line_total(p) for p in ROWS)
TOTAL_ORIG = sum(line_total(p, False) for p in ROWS)
UNPRICED = [p for p in ROWS if qty(p) and best(p) is None]
UNPRICED_ORIG = [p for p in ROWS if qty(p, False) and best(p, False) is None]
NO_STOCK = [p for p in ROWS if p["stock"] == 0 and p["qty"] and not p["alt_only"]]
NOT_AT_DK = [p for p in ROWS if p["dk1"] is None and p["alt"]]


def usd(x):
    return f"${x:,.2f}"


# ---------------------------------------------------------------- HTML
def price_tag(p):
    b = best(p)
    if b is None:
        where = p["other_name"] or "other sellers"
        return f'<span class="price none">no DigiKey price · {E(where)}</span>'
    v, src, url, what = b
    n = f"× {qty(p)}" if qty(p) else "not fitted"
    alt = f' · {E(what)}' if what != p["mpn"] else ""
    return f'<a class="price" href="{E(url)}">{usd(v)} {E(src)}{alt} <span>{n}</span></a>'


def alt_box(p):
    a = p["alt"]
    if not a:
        return ""
    head = "Not sold by DigiKey." if p["dk1"] is None else "Out of stock in the US."
    return (f'<div class="alt"><p class="ah">{head} In stock instead: <b class="mono">{E(a["mpn"])}</b> '
            f'({E(a["maker"])}), <a href="{E(a["url"])}">{usd(a["dk1"])} at DigiKey, {a["stock"]:,} in stock</a> '
            f'<span class="fit f-{a["fit"].split()[0].lower()}">{E(a["fit"])}</span></p>'
            f'<p>{E(a["change"])}</p></div>')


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
    return f'<li class="bom">{head} {price_tag(p)}<br><span class="d">{E(body)}</span>{warn}{alt_box(p)}</li>'


def part_card(p, kids):
    opt = " opt" if p["qty"] == 0 or p["alt_only"] else ""
    sup = "".join(support_li(k) for k in kids) + "".join(f"<li>{E(s)}</li>" for s in p["sup"])
    warn = f'<p class="warn">{E(p["note"])}</p>' if p["note"] else ""
    why = f"<p>{E(p['why'])}</p>" if p["why"] else ""
    support = (f'<div class="sup"><h4>Supporting parts</h4><ul>{sup}</ul></div>'
               if sup else '<div class="sup empty"></div>')
    return f"""<article class="part{opt}" id="p-{p['key']}">
<div class="main"><p class="role">{E(p['role'])}</p><h3 class="mono">{E(p['mpn'])}</h3>
<p class="mk">{E(p['maker'])} · {E(p['desc'])}</p>{why}{price_tag(p)}{warn}</div>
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
            f'<li class="{"opt" if p["qty"] == 0 or p["alt_only"] else ""}"><a href="#p-{p["key"]}">{E(p["short"])}</a></li>'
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


def short_note(p):
    """The restock part of a stock note, as one short clause."""
    n = p["note"].replace("0 in stock in the US; ", "").replace("0 in stock in the US", "").strip(" .")
    n = n.split(". ")[0].split(", so ")[0]
    return (n[:1].upper() + n[1:]) if n else "No restock date"


def build_html():
    nav = "".join(f'<a href="#{c["id"]}">{E(c["name"])}</a>' for c in CATS) + '<a href="#prices">Prices</a>'
    unpriced = ", ".join(p["mpn"] for p in UNPRICED) or "nothing"
    nostock = "".join(
        f'<li><b class="mono">{E(p["mpn"])}</b> · {E(p["role"])}: {E(short_note(p))}. '
        + (f'In stock instead: <a href="#p-{p["key"] if p["parent"] is None else p["parent"]}" class="mono">{E(p["alt"]["mpn"])}</a> '
           f'<span class="fit f-{p["alt"]["fit"].split()[0].lower()}">{E(p["alt"]["fit"])}</span>' if p["alt"] else "")
        + '</li>' for p in NO_STOCK)
    notdk = "".join(f'<li><b class="mono">{E(p["mpn"])}</b> · {E(p["role"])}: {E(p["note"].replace("Not sold by DigiKey. ", ""))} In stock instead: '
                    f'<span class="mono">{E(p["alt"]["mpn"])}</span> <span class="fit f-{p["alt"]["fit"].split()[0].lower()}">'
                    f'{E(p["alt"]["fit"])}</span></li>' for p in NOT_AT_DK)
    fitted = sum(1 for p in ROWS if p["qty"] and not p["alt_only"])
    mem = sum(line_total(p) for p in ROWS if p["key"] in ("nand", "fram")) / TOTAL
    gap = [p["mpn"] for p in UNPRICED_ORIG if p not in UNPRICED]
    orig_gap = f" without the {', '.join(gap)}, which DigiKey doesn't sell" if gap else ""
    sections = "".join(section(c) for c in CATS)
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SpaceNav V2 parts</title>
<meta name="claude:search" content="A parts explainer for version 2 of a rocket flight computer board, priced for buying in the United States. It shows every part in a hierarchy, from category to chip to the supporting parts each chip needs, with the reasoning behind each choice, in-stock alternatives for parts that are out of stock in the US, power and pyro circuit diagrams, a GPIO pin map and prices. Laid out like an engineering design note on a deep navy and orange theme; also called a bill of materials or BOM explainer.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<style>{CSS}</style>{STACK_JS}</head><body>
<header class="band hero"><div class="wrap hgrid">
<div class="htext"><h1>SpaceNav V2 parts</h1>
<p>An RP2354B flight computer for two-stage flights to about 100 km: two IMUs from different makers, two barometers, a magnetometer, two GPS receivers, a 1 W LoRa radio, FRAM beside the NAND log, a 1S–3S buck-boost supply, and four pyro channels that each need three independent switches to fire. Priced and stock-checked for building in the United States.</p></div>
<div class="hmap">{hero_map()}</div>
<div class="hmore"><ul class="figs"><li><b>{usd(TOTAL)}</b><span>parts per board at DigiKey US with the in-stock alternatives ({usd(TOTAL_ORIG)} with the original parts)</span></li>
<li><b>{fitted}</b><span>fitted part lines</span></li>
<li><b>48 of 48</b><span>GPIO used</span></li><li><b>{len(NO_STOCK)}</b><span>lines out of stock in the US, each with an in-stock alternative</span></li></ul>
<div><p><b>Do first:</b></p><ol class="todo">
<li>Prove the apogee GPS keeps a fix above 80 km with a GPS signal simulator before designing around it.</li>
<li>Choose the IMUs. Neither the ICM-45686 nor the LSM6DSV320X is in stock in the US, and neither has a restock date. The in-stock ICM-40609-D, ASM330LHHX and H3LIS331DL cover the same ranges with the compromises listed under <a href="#inertial">Inertial sensors</a>.</li>
<li>Order the rest. The LDO, TVS, diode and 22 µF alternatives drop straight in; the eFuse alternatives change a few pins, and the original ARM eFuse is due back 28 Dec.</li>
<li>To fly the 1 W 434 MHz radio in the US, get an amateur radio licence, or switch to the 915 MHz E22-900M30S.</li>
<li>Check every GPIO number against the RP2350 datasheet before layout.</li></ol>
<p><a href="{SHEET_URL}">Open the parts spreadsheet</a>: US prices and stock, the alternatives, links, and totals that update when you add Mouser prices.</p></div></div>
</div></header>
<nav class="scroll" aria-label="Sections">{nav}</nav>
{sections}
<section class="band cat" id="prices"><div class="wrap">
<h2>About {usd(TOTAL)} a board in parts, before the PCB and assembly</h2>
<p class="lede">DigiKey US prices in US dollars before sales tax, with US stock, read {CHECKED}. Wherever a part is out of stock or not sold by DigiKey, the total uses its in-stock alternative; with the original parts it would be {usd(TOTAL_ORIG)}{orig_gap}. The radio is at LCSC's price before import duty. Not counted: {E(unpriced)}. The NAND and FRAM are {mem:.0%} of the total.</p>
<div class="bars">{cost_bars()}</div>
<div class="cols">
<div><h3>Out of stock in the US</h3><ul>{nostock}</ul><h3>Not sold by DigiKey</h3><ul>{notdk}</ul></div>
<div><h3>Buying in the US</h3><ul>
<li><b>DigiKey</b> (ships from Minnesota): US shipping from $4.99 (USPS Ground Advantage) or $8.49 (UPS or FedEx Ground); its delivery page states no free-shipping threshold for US orders. Sales tax is charged by state. US orders can carry a tariff charge on what DigiKey calls Tariff products; its tariff page (updated 8 Sep 2026) lists Section 301 duties on Chinese-origin goods as still in force.</li>
<li><b>Mouser</b> (ships from Texas): its US shipping page timed out, and its other country sites quote free shipping from $60 to $100 in US dollars, so check the cart. Mouser also blocks automated price lookups, so its prices are left for you in the spreadsheet.</li>
<li><b>LCSC</b> (the radio; the PSRAM option): ships from China, and duty plus a broker's fee can be charged on delivery. Buyers in Dec 2025 reported that LCSC won't prepay duties (DDP), and charges that ranged from nothing to several times the parts' value.</li></ul></div>
</div>
<p><a class="btn" href="{SHEET_URL}">Open the parts spreadsheet</a></p>
<footer><p>Prices and stock were read from DigiKey's search and product pages through an automated summary, so check each on the live page before ordering. Specs for the alternatives come from the datasheets linked below, except the ICM-40609-D's, which come from TDK's product listings. Sources: <a href="https://www.digikey.com/en/help-support/delivery-information/delivery-time-and-cost">DigiKey US delivery</a>, <a href="https://www.digikey.com/resources/tariff-resources">DigiKey tariff updates</a>, <a href="https://www.eevblog.com/forum/manufacture/lcscglobal-direct-shipping-to-usa-tariff-question/">LCSC tariff reports (EEVblog)</a>, <a href="https://www.lcsc.com/product-detail/C411292.html">LCSC E22-400M30S</a>, <a href="https://www.ti.com/lit/ds/symlink/tps25947.pdf">TPS25947</a>, <a href="https://www.ti.com/lit/ds/symlink/tlv755p.pdf">TLV755P</a>, <a href="https://www.ti.com/lit/ds/symlink/tlv757p.pdf">TLV757P</a>, <a href="https://www.ti.com/lit/ds/symlink/tps7a20.pdf">TPS7A20</a>, <a href="https://www.ti.com/lit/ds/symlink/lp5907.pdf">LP5907</a>, <a href="https://www.st.com/resource/en/datasheet/asm330lhhx.pdf">ASM330LHHX</a>, <a href="https://www.st.com/resource/en/datasheet/h3lis331dl.pdf">H3LIS331DL</a>, <a href="https://invensense.tdk.com/wp-content/uploads/2022/07/DS-000330-ICM-40609-D-v1.2.pdf">ICM-40609-D</a>, <a href="https://www.ti.com/product/TPS63070">TPS63070</a>, <a href="https://www.infineon.com/dgdl/Infineon-CY15B104QN_CY15V104QN_Excelon(TM)_LP_4-Mbit_(512K_X_8)_Serial_(SPI)_F-RAM-DataSheet-v12_00-EN.pdf">CY15B104QN</a>, <a href="https://voltiq.ru/datasheets/ebyte/E22-400M30S-user-manual.pdf">E22-400M30S manual</a>.</p></footer>
</div></section>
</body></html>
"""


# ---------------------------------------------------------------- spreadsheet
def build_xlsx(path):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.table import Table, TableStyleInfo

    wb = Workbook()
    ws = wb.active
    ws.title = "Parts"
    H = 7  # header row
    first = H + 1
    last = H + len(ROWS)
    head = ["Category", "Part", "MPN", "Maker", "Qty per board", "Best $/unit", "Best at", "Buy link",
            "Line $", "DigiKey $ (qty 1)", "DigiKey $ (qty 10)", "DigiKey US stock", "Mouser $ (enter)",
            "Other seller $", "In-stock alternative", "Alternative maker", "Alternative DigiKey $ (qty 1)",
            "Alternative DigiKey $ (qty 10)", "Alternative stock", "Alternative fit", "What changes",
            "Description", "Supporting parts / for", "Notes", "DigiKey link", "Mouser link",
            "Other seller link", "Alternative link"]
    ws["A1"] = "SpaceNav V2 parts list (US)"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = "Parts cost per board, $ (fitted parts that have a price)"
    ws["B2"] = f"=SUM(I{first}:I{last})"
    ws["A3"] = "Fitted parts still without a price"
    ws["B3"] = f'=COUNTIFS(E{first}:E{last},">0",F{first}:F{last},"")'
    ws["A4"] = "Use the in-stock alternative where a part is out of stock or not sold by DigiKey (1 = yes, 0 = no)"
    ws["B4"] = 1
    ws["A5"] = (f"DigiKey US prices in US dollars before sales tax, and US stock, read {CHECKED}. Mouser blocks "
                "automated lookups: type its price in column M and that row uses Mouser if it is cheaper (and the "
                "original part instead of the alternative). Qty 0 = optional, not fitted.")
    for c in ("A2", "A3", "A4"):
        ws[c].font = Font(bold=True)
    ws["B2"].number_format = '"$"#,##0.00'
    by_key = {p["key"]: p for p in ROWS}
    lsm_row = first + ROWS.index(by_key["lsm"])
    for i, h in enumerate(head, 1):
        ws.cell(H, i, h)
    for r, p in enumerate(ROWS, first):
        parent = by_key[p["parent"]]["mpn"] if p["parent"] else ""
        sup = ("for " + parent + ("; " if p["sup"] else "")) if parent else ""
        sup += "; ".join(p["sup"])
        a = p["alt"] or {}
        qty_cell = (f"=IF(AND($B$4=1,ISNUMBER(L{lsm_row}),L{lsm_row}=0),{p['qty']},0)"
                    if p["alt_only"] else p["qty"])
        vals = [p["cat"], p["role"], p["mpn"], p["maker"], qty_cell, None, None, None, None,
                p["dk1"], p["dk10"], p["stock"], None, p["usd"],
                a.get("mpn"), a.get("maker"), a.get("dk1"), a.get("dk10"), a.get("stock"), a.get("fit"),
                a.get("change"), p["desc"] + (". " + p["why"] if p["why"] else ""), sup, p["note"],
                p["dk"], p["mouser"], p["other"] or "", a.get("url")]
        for i, v in enumerate(vals, 1):
            if v is not None and v != "":
                ws.cell(r, i, v)
        dk = f"IF(AND(E{r}>=10,ISNUMBER(K{r})),K{r},J{r})"
        alt = f"IF(AND(E{r}>=10,ISNUMBER(R{r})),R{r},Q{r})"
        use = (f"AND($B$4=1,ISNUMBER(Q{r}),NOT(ISNUMBER(M{r})),"
               f"OR(NOT(ISNUMBER(J{r})),AND(ISNUMBER(L{r}),L{r}=0)))")
        ws.cell(r, 6, f'=IF({use},{alt},IF(COUNT(J{r},M{r},N{r})=0,"",MIN(IF(ISNUMBER(J{r}),{dk},1E9),'
                      f'IF(ISNUMBER(M{r}),M{r},1E9),IF(ISNUMBER(N{r}),N{r},1E9))))')
        ws.cell(r, 7, f'=IF(F{r}="","No price yet",IF({use},"DigiKey (alternative)",'
                      f'IF(AND(ISNUMBER(J{r}),F{r}={dk}),"DigiKey",'
                      f'IF(AND(ISNUMBER(M{r}),F{r}=M{r}),"Mouser","Other seller"))))')
        ws.cell(r, 8, f'=IF(G{r}="DigiKey (alternative)",HYPERLINK(AB{r},"DigiKey: "&O{r}),'
                      f'IF(G{r}="DigiKey",HYPERLINK(Y{r},"DigiKey"),IF(G{r}="Mouser",HYPERLINK(Z{r},"Mouser"),'
                      f'IF(G{r}="Other seller",HYPERLINK(AA{r},"Other seller"),HYPERLINK(Z{r},"Search Mouser")))))')
        ws.cell(r, 9, f'=IF(OR(F{r}="",E{r}=0),"",E{r}*F{r})')
        for col in (6, 9, 10, 11, 13, 14, 17, 18):
            ws.cell(r, col).number_format = '"$"#,##0.000'
        for col in (12, 19):
            ws.cell(r, col).number_format = "#,##0"
        for col in (21, 22, 23, 24):
            ws.cell(r, col).alignment = Alignment(wrap_text=True, vertical="top")
    ncol = len(head)
    tab = Table(displayName="Parts", ref=f"A{H}:AB{last}")
    tab.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=False)
    ws.add_table(tab)
    for i in range(1, ncol + 1):
        ws.cell(H, i).fill = PatternFill("solid", fgColor="F3F3F3")
    widths = dict(A=120, B=210, C=170, D=120, E=70, F=90, G=130, H=150, I=80, J=95, K=95, L=95, M=95, N=95,
                  O=160, P=130, Q=95, R=95, S=90, T=110, U=380, V=320, W=300, X=260, Y=200, Z=200, AA=200,
                  AB=200)
    for col, px in widths.items():
        ws.column_dimensions[col].width = px / 7
    ws.freeze_panes = f"A{first}"

    o = wb.create_sheet("Order")
    o["A1"] = "Order estimate (US)"
    o["A1"].font = Font(bold=True, size=14)
    rows = [
        ("Boards to build", 1, "0"),
        ("Parts per board, $", "=Parts!B2", '"$"#,##0.00'),
        ("Parts for all boards, $ (ignores price breaks)", "=B2*B3", '"$"#,##0.00'),
        ("DigiKey shipping, $ (UPS or FedEx Ground $8.49; USPS Ground Advantage $4.99; no US free-shipping threshold stated)",
         8.49, '"$"#,##0.00'),
        ("Sales tax rate (enter your state's)", 0, "0.0%"),
        ("Estimated total, $ (tax on the whole order; states differ on shipping; tariff charges not included)",
         "=(B4+B5)*(1+B6)", '"$"#,##0.00'),
    ]
    for i, (a, b, fmt) in enumerate(rows, 2):
        o.cell(i, 1, a).font = Font(bold=True)
        o.cell(i, 2, b).number_format = fmt
    o["A9"] = "Buying in the US"
    o["A9"].font = Font(bold=True)
    terms = [("Seller", "Shipping", "Tax, duty and tariffs", "Source"),
             ("DigiKey (ships from Minnesota)",
              "USPS Ground Advantage $4.99; UPS or FedEx Ground $8.49; 2-day $13.99. No free-shipping threshold stated for US orders.",
              "Sales tax by state. US orders can carry a tariff charge on 'Tariff products'; DigiKey's tariff page (updated 8 Sep 2026) lists Section 301 duties on Chinese-origin goods as still in force.",
              "https://www.digikey.com/en/help-support/delivery-information/delivery-time-and-cost"),
             ("Mouser (ships from Texas)",
              "US page timed out; other Mouser country sites quote free shipping from $60–100 in US dollars. Check the cart.",
              "Sales tax by state. Check the cart for any tariff charge.",
              "https://www.mouser.com/en/help/orders-shipping/shipping-options-explained"),
             ("LCSC (ships from China)", "Depends on weight and carrier.",
              "Duty and a broker fee can be charged on delivery. Buyers in Dec 2025 reported LCSC won't prepay duties (DDP), with charges from none to several times the parts' value.",
              "https://www.eevblog.com/forum/manufacture/lcscglobal-direct-shipping-to-usa-tariff-question/")]
    for i, t in enumerate(terms, 10):
        for j, v in enumerate(t, 1):
            c = o.cell(i, j, v)
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for j in range(1, 5):
        o.cell(10, j).fill = PatternFill("solid", fgColor="F3F3F3")
    o.add_table(Table(displayName="Terms", ref="A10:D13", tableStyleInfo=TableStyleInfo(name="TableStyleLight1")))
    for col, px in dict(A=380, B=300, C=380, D=300).items():
        o.column_dimensions[col].width = px / 7
    wb.save(path)


if __name__ == "__main__":
    html_out = Path(__file__).with_name("v2-parts.html")
    html_out.write_text(build_html(), encoding="utf-8")
    if len(sys.argv) > 1:
        build_xlsx(Path(sys.argv[1]))
    print(f"rows {len(ROWS)}  total {usd(TOTAL)} (originals {usd(TOTAL_ORIG)})  unpriced {[p['mpn'] for p in UNPRICED]}"
          f"  unpriced-orig {[p['mpn'] for p in UNPRICED_ORIG]}  no-stock {[p['key'] for p in NO_STOCK]}")
