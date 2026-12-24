"""Every part on the SpaceNav V2 board, and where its footprint and 3D model come from.

Used by make_library.py (footprints), board.py (KiCad), placer.py and layout_tool.py.
Standard library only, and it must run on KiCad's Python 3.9.
"""

# footprint name in SpaceNav_V2.pretty: (footprint source, 3D model source, note)
#   "Lib:Name"   KiCad 10's own library
#   "C1234"      downloaded from EasyEDA/LCSC under that part number (downloads/)
#   "file"       another downloaded file (downloads/)
#   None         the model that comes with the KiCad footprint
FOOTPRINTS = {
    "RP2354B": ("C39843328", "C39843328", ""),
    "Crystal_3225": ("Crystal:Crystal_SMD_3225-4Pin_3.2x2.5mm", None, ""),
    "Inductor_AOTA-B201610S": ("C25914177", "C25914177", ""),
    "USB-C_USB4105": ("Connector_USB:USB_C_Receptacle_GCT_USB4105-xx-A_16P_TopMnt_Horizontal", None, ""),
    "SOT-23-6": ("Package_TO_SOT_SMD:SOT-23-6", None, ""),
    "SOT-23-5": ("Package_TO_SOT_SMD:SOT-23-5", None, ""),
    "SOT-23": ("Package_TO_SOT_SMD:SOT-23", None, ""),
    "SC-70-6": ("Package_TO_SOT_SMD:SOT-363_SC-70-6", None, ""),
    "Button_PTS815": ("C2689510", "C2689510", ""),
    "JST_SM03B-SRSS": ("Connector_JST:JST_SH_SM03B-SRSS-TB_1x03-1MP_P1.00mm_Horizontal", None, ""),
    "JST_SM04B-SRSS": ("Connector_JST:JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", None, ""),
    "JST_SM04B-GHS": ("Connector_JST:JST_GH_SM04B-GHS-TB_1x04-1MP_P1.25mm_Horizontal", None, ""),
    "JST_SM06B-GHS": ("Connector_JST:JST_GH_SM06B-GHS-TB_1x06-1MP_P1.25mm_Horizontal", None, ""),
    "ICM-45686": ("C1850418", "C1850418", "downloaded as ICM-42688-P, the same 2.5 x 3 mm LGA-14 outline"),
    "LSM6DSV320X": ("C22461202", "C22461202", "downloaded as LSM6DSV32X, which has the same footprint"),
    "H3LIS331DL": ("C2655074", "C2655074", ""),
    "MMC5983MA": ("C404329", "C404329", ""),
    "MS5611": ("C15639", "C15639", ""),
    "BMP581": ("C5362283", "C5362283", ""),
    "MAX-M10S": ("C4153167", "C4153167", ""),
    "S1216F8": ("v1", "neo-m8n.step", "footprint from the V1 board; the 3D model is a u-blox NEO-M8N, the same 12.2 x 16 mm outline"),
    "U.FL": ("Connector_Coaxial:U.FL_Hirose_U.FL-R-SMT-1_Vertical", None, ""),
    "MS621FE-FL11E": ("MS621FE-FL11E.kicad_mod", "MS621FE-FL11E.step", "from Antmicro's open hardware library, Apache-2.0"),
    "E22-400M30S": ("C411292", "C411292", ""),
    "SMA_73251-1153": ("Connector_Coaxial:SMA_Molex_73251-1153_EdgeMount_Horizontal", None, ""),
    "Capacitor_8x10_polymer": ("Capacitor_SMD:CP_Elec_8x10", None, ""),
    "Capacitor_6.3x5.8_polymer": ("Capacitor_SMD:CP_Elec_6.3x5.8", None, ""),
    "Capacitor_3528_polymer": ("Capacitor_Tantalum_SMD:CP_EIA-3528-21_Kemet-B", None, ""),
    "Diode_SOD-323F": ("Diode_SMD:D_SOD-323F", None, ""),
    "ANNA-B412": ("C6124130", "C6124130", "downloaded as ANNA-B402, the same module outline"),
    "W25N04KV": ("C5342170", "C5342170", ""),
    "SOIC-8": ("Package_SO:SOIC-8_3.9x4.9mm_P1.27mm", None, ""),
    "Phoenix_1725672": ("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MPT-0,5-4-2.54_1x04_P2.54mm_Horizontal", None, ""),
    "Phoenix_1725711": ("TerminalBlock_Phoenix:TerminalBlock_Phoenix_MPT-0,5-8-2.54_1x08_P2.54mm_Horizontal", None, ""),
    "TVS_SMB": ("Diode_SMD:D_SMB", None, ""),
    "TVS_SMF": ("Diode_SMD:D_SMF", None, ""),
    "TPS25947": ("C3662789", "C3662789", "downloaded as TPS259472A, the same RPW package"),
    "INA3221": ("C181255", "C181255", ""),
    "Shunt_2010": ("Resistor_SMD:R_2010_5025Metric", None, ""),
    "TPS63070": ("C109322", "C109322", ""),
    "Inductor_XFL4020": ("Inductor_SMD:L_Coilcraft_XxL4020", "Inductor_SMD:L_Coilcraft_XAL4020-XXX", "3D model of the XAL4020, the same 4 x 4 x 2.1 mm size"),
    "TPS62933": ("Package_TO_SOT_SMD:SOT-583-8", None, ""),
    "Inductor_4030": ("Inductor_SMD:L_Wuerth_MAPI-4030", None, ""),
    "Servo_header_2x3": ("Connector_PinHeader_2.54mm:PinHeader_2x03_P2.54mm_Horizontal", None, ""),
    "DMP3013SFV": ("C42412325", "C42412325", ""),
    "PCAL6524HE": ("C3000497", "C3000497", ""),
    "LED_APTF1616": ("C5360593", "C5360593", ""),
    "Buzzer_CMT-8540S": ("Buzzer_Beeper:MagneticBuzzer_CUI_CMT-8504-100-SMT", "C22359707", "land pattern equals the CMT-8540S datasheet's; 3D model of the CMT-8504"),
    "USON-10": ("Package_SON:USON-10_2.5x1.0mm_P0.5mm", None, ""),
    "C_0402": ("Capacitor_SMD:C_0402_1005Metric", None, ""),
    "C_0603": ("Capacitor_SMD:C_0603_1608Metric", None, ""),
    "C_0805": ("Capacitor_SMD:C_0805_2012Metric", None, ""),
    "R_0402": ("Resistor_SMD:R_0402_1005Metric", None, ""),
    "Hole_M2.5": ("MountingHole:MountingHole_2.7mm_M2.5", None, ""),
}

GROUPS = {   # key: (name, colour in the tool)
    "mcu": ("Processor and USB", "#4f8ef7"),
    "mem": ("Memory", "#8f7bf0"),
    "sense": ("Sensors", "#2fb58a"),
    "gps": ("GPS", "#22a7c4"),
    "radio": ("LoRa radio", "#d9568f"),
    "bt": ("Bluetooth", "#b36be0"),
    "power": ("Main power", "#e0912f"),
    "pyro": ("Pyro", "#e2574c"),
    "io": ("Expansion and alerts", "#7d8fa5"),
    "servo": ("Servos (option)", "#a08a5b"),
    "mech": ("Mounting", "#9aa3ad"),
}

# ref, footprint, order code, plain name, group, partners it must sit close to (ref: millimetres between outlines)
MAIN = [
    ("U1", "RP2354B", "RP2354B", "Processor", "mcu", {}),
    ("Y1", "Crystal_3225", "ABM8-272-T3", "12 MHz crystal", "mcu", {"U1": 4}),
    ("L1", "Inductor_AOTA-B201610S", "AOTA-B201610S3R3-101-T", "Core supply inductor", "mcu", {"U1": 4}),
    ("J1", "USB-C_USB4105", "USB4105-GF-A", "USB-C", "mcu", {"U1": 15}),
    ("D1", "SOT-23-6", "USBLC6-2SC6", "USB ESD protection", "mcu", {"J1": 3}),
    ("SW1", "Button_PTS815", "PTS815 BOOT", "BOOTSEL button", "mcu", {"J1": 12}),
    ("SW2", "Button_PTS815", "PTS815 USER", "User button", "mcu", {"J1": 12}),
    ("J2", "JST_SM03B-SRSS", "SM03B-SRSS-TB", "SWD debug", "mcu", {"U1": 12}),
    ("D2", "LED_APTF1616", "APTF1616SEEZGQBDC", "RGB status LED", "io", {}),
    ("U2", "W25N04KV", "W25N04KVZEIR", "NAND flight log", "mem", {"U1": 12}),
    ("U3", "SOIC-8", "CY15B104QN-50SXI", "FRAM", "mem", {"U1": 12}),
    ("U4", "ICM-45686", "ICM-45686", "Primary IMU", "sense", {"U1": 15}),
    ("U5", "LSM6DSV320X", "LSM6DSV320XTR", "High-g IMU", "sense", {"U4": 6}),
    ("U6", "H3LIS331DL", "H3LIS331DLTR", "High-g accelerometer", "sense", {"U4": 10}),
    ("U7", "MMC5983MA", "MMC5983MA", "Magnetometer", "sense", {}),
    ("U8", "MS5611", "MS561101BA03-50", "Baro, full range", "sense", {}),
    ("U9", "BMP581", "BMP581", "Baro, low noise", "sense", {"U8": 6}),
    ("U10", "SOT-23-5", "TPS7A2033PDBVR", "Sensor 3.3 V LDO", "sense", {"U4": 12}),
    ("U11", "MAX-M10S", "MAX-M10S-00B", "u-blox GPS", "gps", {"J3": 5}),
    ("U12", "S1216F8", "S1216F8-BD", "Apogee GPS", "gps", {"J4": 5}),
    ("J3", "U.FL", "U.FL-R-SMT-1(10)", "GPS antenna, u-blox", "gps", {}),
    ("J4", "U.FL", "U.FL-R-SMT-1(10)", "GPS antenna, apogee", "gps", {}),
    ("BT1", "MS621FE-FL11E", "MS621FE-FL11E", "Backup cell, both GPS", "gps", {"U11": 12}),
    ("U13", "E22-400M30S", "E22-400M30S", "1 W LoRa radio", "radio", {"J5": 6}),
    ("J5", "SMA_73251-1153", "73251-1153", "LoRa antenna SMA", "radio", {}),
    ("R4", "R_0402", "0R", "Antenna tuning, link", "radio", {"J5": 4, "U13": 4}),
    ("C6", "C_0402", "empty", "Antenna tuning, radio side", "radio", {"R4": 1}),
    ("C7", "C_0402", "empty", "Antenna tuning, antenna side", "radio", {"R4": 1}),
    ("U14", "SOT-23-5", "SN74LVC1G04DBVR", "RXEN inverter", "radio", {"U13": 4}),
    ("C1", "Capacitor_3528_polymer", "6TPE220MAZB", "Radio 220 µF", "radio", {"U13": 6}),
    ("U15", "ANNA-B412", "ANNA-B412-00B", "Bluetooth", "bt", {}),
    ("J6", "Phoenix_1725672", "1725672", "Main battery and switch", "power", {}),
    ("D3", "TVS_SMB", "SMBJ14CA", "Input TVS", "power", {"J6": 10}),
    ("U16", "TPS25947", "TPS259470ARPWR", "Input eFuse", "power", {"D3": 6}),
    ("R1", "Shunt_2010", "WSL2010R0100FEA", "Battery shunt", "power", {"U16": 6}),
    ("U17", "INA3221", "INA3221AIRGVR", "Battery monitor", "power", {"R1": 6}),
    ("D12", "Diode_SOD-323F", "PMEG3010EJ-QX", "Hold-up diode", "power", {"C2": 6}),
    ("C2", "Capacitor_8x10_polymer", "EEH-ZC1E221P", "Hold-up 220 µF", "power", {"U18": 8}),
    ("U18", "TPS63070", "TPS63070RNMR", "3.6 V converter", "power", {"L2": 2}),
    ("L2", "Inductor_XFL4020", "XFL4020-152MEC", "3.6 V inductor", "power", {}),
    ("U19", "TPS63070", "TPS63070RNMR", "5 V converter", "power", {"L3": 2}),
    ("L3", "Inductor_XFL4020", "XFL4020-152MEC", "5 V inductor", "power", {}),
    ("U20", "SOT-23-5", "TLV75533PDBVR", "Digital 3.3 V LDO", "power", {"U1": 12, "U18": 18}),
    ("U21", "SC-70-6", "LM66100DCKR", "USB ideal diode", "power", {"J1": 16}),
    ("U22", "TPS62933", "TPS62933DRLR", "Servo converter", "servo", {"L4": 2}),
    ("L4", "Inductor_4030", "74438357047", "Servo inductor", "servo", {}),
    ("R2", "Shunt_2010", "WSL2010R0100FEA", "Servo shunt", "servo", {"L4": 8}),
    ("J7", "Servo_header_2x3", "HTSW-103-08-G-D-RA", "Servos 1 and 2", "servo", {"L4": 16}),
    ("J9", "Phoenix_1725672", "1725672", "Pyro battery and 5 V out", "pyro", {}),
    ("D4", "TVS_SMB", "SMBJ14CA", "Pyro TVS", "pyro", {"J9": 10}),
    ("Q1", "DMP3013SFV", "DMP3013SFV-13", "Pyro reverse-battery FET", "pyro", {"D4": 6}),
    ("C3", "Capacitor_6.3x5.8_polymer", "EEH-ZK1E101UP", "Pyro 100 µF", "pyro", {"U23": 8}),
    ("U23", "TPS25947", "TPS259470LRPWR", "ARM eFuse", "pyro", {"Q1": 12}),
    ("D5", "SOT-23", "BAT54S,215", "ARM heartbeat pump", "pyro", {"U23": 6}),
    ("J10", "Phoenix_1725711", "1725711", "E-matches 1–4", "pyro", {}),
    ("Q2", "SOT-23", "AO3400A", "Fire 1", "pyro", {"J10": 5}),
    ("Q3", "SOT-23", "AO3400A", "Fire 2", "pyro", {"J10": 5}),
    ("Q4", "SOT-23", "AO3400A", "Fire 3", "pyro", {"J10": 5}),
    ("Q5", "SOT-23", "AO3400A", "Fire 4", "pyro", {"J10": 5}),
    ("D6", "TVS_SMF", "SMF15A", "Channel 1 TVS", "pyro", {"J10": 5}),
    ("D7", "TVS_SMF", "SMF15A", "Channel 2 TVS", "pyro", {"J10": 5}),
    ("D8", "TVS_SMF", "SMF15A", "Channel 3 TVS", "pyro", {"J10": 5}),
    ("D9", "TVS_SMF", "SMF15A", "Channel 4 TVS", "pyro", {"J10": 5}),
    ("R3", "Shunt_2010", "WSL2010R0100FEA", "Firing shunt", "pyro", {"Q3": 8}),
    ("U24", "SOT-23-5", "INA180A2IDBVR", "Firing-current amplifier", "pyro", {"R3": 4}),
    ("U25", "PCAL6524HE", "PCAL6524HEAZ", "Pin expander", "io", {"U1": 20}),
    ("BZ1", "Buzzer_CMT-8540S", "CMT-8540S-SMT-TR", "Buzzer", "io", {}),
    ("Q6", "SOT-23", "AO3400A", "Buzzer FET", "io", {"BZ1": 5}),
    ("U26", "SOT-23-6", "AP22653W6-7", "5 V switch, terminal block", "io", {}),
    ("U27", "SOT-23-6", "AP22653W6-7", "5 V switch, expansion port", "io", {"U26": 4}),
    ("J11", "JST_SM04B-SRSS", "SM04B-SRSS-TB", "I2C (Qwiic)", "io", {}),
    ("J12", "JST_SM04B-GHS", "SM04B-GHS-TB", "Breakwires", "io", {}),
    ("D10", "USON-10", "TPD4E05U06DQAR", "I2C ESD array", "io", {"J11": 4}),
    ("D11", "USON-10", "TPD4E05U06DQAR", "Breakwire ESD array", "io", {"J12": 4}),
    ("J13", "JST_SM06B-GHS", "SM06B-GHS-TB", "Expansion port", "io", {}),
    ("D13", "USON-10", "TPD4E05U06DQAR", "Expansion port ESD array", "io", {"J13": 4}),
    ("H1", "Hole_M2.5", "", "Mounting hole", "mech", {}),
    ("H2", "Hole_M2.5", "", "Mounting hole", "mech", {}),
    ("H3", "Hole_M2.5", "", "Mounting hole", "mech", {}),
    ("H4", "Hole_M2.5", "", "Mounting hole", "mech", {}),
]

# Reference names that earlier versions used. board.py takes these off an existing board.
RETIRED = {"C4", "C5", "J8", "BT2"}

# Pads that stay empty until the antenna is measured. KiCad marks them "do not populate".
EMPTY = {"C6", "C7"}

# Parts that must stay apart: ref, ref, millimetres between outlines, why
APART = [
    ("U7", "BZ1", 15, "the buzzer's magnet disturbs the magnetometer"),
    ("U7", "L2", 12, "converter current disturbs the magnetometer"),
    ("U7", "L3", 12, "converter current disturbs the magnetometer"),
    ("U7", "L4", 10, "servo current disturbs the magnetometer"),
    ("U7", "J10", 15, "firing current disturbs the magnetometer"),
    ("U11", "L2", 20, "converter noise reaches the GPS receiver"),
    ("U12", "L3", 20, "converter noise reaches the GPS receiver"),
    ("U15", "J5", 5, "metal near the Bluetooth antenna"),
    ("U15", "J1", 5, "metal near the Bluetooth antenna"),
]

# Connectors that belong on a board edge: which way they face in the footprint's own coordinates,
# and how far their origin sits from the edge when they are flush with it
EDGE = {
    "J1": (0, 1, 3.675), "J2": (0, 1, 3.0), "J11": (0, 1, 3.0), "J12": (0, 1, 2.95), "J13": (0, 1, 2.95), "J5": (-1, 0, 4.75),
    "J7": (1, 0, 6.64), "J6": (0, 1, 3.125), "J9": (0, 1, 3.125), "J10": (0, 1, 3.125),
}

# Small parts per chip: 100 nF, 1 µF, 4.7 µF, 10 µF, 22 µF, 15 pF, resistors.
# The totals match the order list (docs/hardware/make_v2_parts.py) except the servo option's.
SMALL = {
    "U1": (12, 0, 3, 0, 0, 0, 3), "Y1": (0, 0, 0, 0, 0, 2, 1), "J1": (0, 0, 0, 0, 0, 0, 2),
    "D1": (1, 0, 0, 0, 0, 0, 2), "SW1": (0, 0, 0, 0, 0, 0, 1), "SW2": (0, 0, 0, 0, 0, 0, 1),
    "D2": (0, 0, 0, 0, 0, 0, 3), "U2": (1, 0, 0, 0, 0, 0, 1), "U3": (1, 0, 0, 0, 0, 0, 1),
    "U4": (1, 1, 0, 0, 0, 0, 0), "U5": (2, 1, 0, 0, 0, 0, 0), "U6": (1, 1, 0, 0, 0, 0, 0),
    "U7": (1, 0, 1, 0, 0, 0, 0), "U8": (1, 0, 0, 0, 0, 0, 0), "U9": (2, 0, 0, 0, 0, 0, 0),
    "U10": (0, 2, 0, 0, 0, 0, 0), "U11": (1, 1, 1, 0, 0, 0, 0), "U12": (1, 0, 0, 1, 0, 0, 0),
    "BT1": (0, 0, 0, 0, 0, 0, 1),
    "U13": (1, 0, 0, 2, 0, 0, 2), "U14": (1, 0, 0, 0, 0, 0, 0), "U15": (1, 0, 1, 0, 0, 0, 1),
    "U16": (1, 1, 0, 0, 0, 0, 3), "U17": (1, 0, 0, 0, 0, 0, 2),
    "U18": (1, 0, 0, 2, 3, 0, 3), "U19": (1, 0, 0, 2, 3, 0, 3), "U20": (0, 2, 1, 0, 0, 0, 0),
    "U21": (1, 0, 0, 1, 0, 0, 0),
    "U23": (1, 1, 0, 0, 0, 0, 3), "Q1": (0, 0, 0, 0, 0, 0, 1), "D5": (2, 0, 0, 0, 0, 0, 2),
    "Q2": (0, 0, 0, 0, 0, 0, 4), "Q3": (0, 0, 0, 0, 0, 0, 4), "Q4": (0, 0, 0, 0, 0, 0, 4), "Q5": (0, 0, 0, 0, 0, 0, 4),
    "U24": (1, 0, 0, 0, 0, 0, 0), "U25": (2, 0, 1, 0, 0, 0, 2), "Q6": (0, 0, 0, 0, 0, 0, 2),
    "U26": (1, 1, 0, 1, 0, 0, 2), "U27": (1, 1, 0, 1, 0, 0, 2), "J12": (0, 0, 0, 0, 0, 0, 2),
    "J13": (0, 0, 0, 0, 0, 0, 4),
    "U22": (1, 0, 0, 2, 2, 0, 3),
}
KINDS = [("C", "C_0402", "100n"), ("C", "C_0402", "1u"), ("C", "C_0603", "4.7u"), ("C", "C_0805", "10u"),
         ("C", "C_0805", "22u"), ("C", "C_0402", "15p"), ("R", "R_0402", "R")]
ORDERED = (41, 12, 8, 10, 6, 2, 66)


def build():
    """All parts as dictionaries. Small parts carry `parent`, the chip they belong to."""
    main = {r: dict(ref=r, fp=f, value=v, name=n, group=g, near=near, parent=None, optional=g == "servo")
            for r, f, v, n, g, near in MAIN}
    parts, count = dict(main), {"C": 20, "R": 20}
    for parent, counts in SMALL.items():
        for (letter, fp, value), n in zip(KINDS, counts):
            for _ in range(n):
                ref = f"{letter}{count[letter]}"
                count[letter] += 1
                parts[ref] = dict(ref=ref, fp=fp, value=value, name=f"{value} for {main[parent]['name']}",
                                  group=main[parent]["group"], near={}, parent=parent,
                                  optional=main[parent]["optional"])
    return parts


if __name__ == "__main__":
    fitted = [sum(c[i] for p, c in SMALL.items() if p != "U22") for i in range(len(KINDS))]
    for (_, _, value), have, want in zip(KINDS, fitted, ORDERED):
        print(f"{value:5} on the board {have:3}, ordered {want:3}{'' if have == want else '  <- differs'}")
    print(len(build()), "parts in all")
