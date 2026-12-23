"""Seller offers for the SpaceNav V2 parts, keyed by the part number used in make_v2_parts.py.

Every offer is US stock or US delivery, in US dollars before sales tax, for exact order codes.
Read 23 Dec 2026 unless noted: Mouser and Newark on their own US product pages, DigiKey on its
US product and search pages (most lines 22 Dec). Octopart's BOM Tool export was only used to
find sellers; an offer that the seller's own site did not confirm is left out.

O(price at 1, price at 10, stock, ...):
  tariff  Mouser's "a tariff of N% may be applied" notice, as a fraction; 0 = page shows none;
          None = not shown or not read
  incl    True when the seller's price already includes duties and tariffs (Newark)
  code    the seller's exact order code when it differs from the part number
  eta     next delivery when out of stock
  mult    order in multiples of this many
  maker   the maker, when this seller's part comes from a different one
  seen    False when the seller's own page could not be read
  broker  True for a seller the maker hasn't authorized, seen only in Octopart's listing: shown
          for completeness, never bought from
"""


def O(p1, p10=None, stock=0, tariff=None, code=None, eta="", incl=False, mult=1, url=None, seen=True,
      maker=None, broker=False):
    return dict(p1=p1, p10=p10, stock=stock, tariff=tariff, code=code, eta=eta, incl=incl,
                mult=mult, url=url, seen=seen, maker=maker, broker=broker)


NW = "https://www.newark.com/"

MOUSER = {
    "SC1512(13)-A4": O(1.10, None, 298, 0, eta="2,424 due 13 Jan 2027"),
    "ABM8-272-T3": O(0.69, 0.601, 5566, .30),
    "AOTA-B201610S3R3-101-T": O(0.21, 0.177, 7927, .30),
    "USB4105-GF-A": O(0.80, 0.676, 331356, .30),
    "USBLC6-2SC6": O(0.67, 0.425, 0, 0, eta="850,620 on order"),
    "PTS815 SJM 250 SMTR LFS": O(0.23, 0.206, 141987, 0, code="PTS815SJM250SMTR LFS"),
    "SM03B-SRSS-TB": O(0.45, 0.381, 34780, .30, code="SM03B-SRSS-TB(LF)(SN)"),
    "APS6404L-3SQR-SN": O(3.04, 2.85, 83656, 0),
    "ICM-45686": O(5.26, 4.29, 0, 0, eta="33,324 due 26 Mar 2027"),
    "ICM-42686-P": O(6.24, 5.09, 44, 0),
    "LSM6DSV320XTR": O(10.06, 7.88, 0, 0, eta="4,452 due 19 Feb 2027"),
    "LSM6DSV32XTR": O(6.18, 5.04, 3637, 0),
    "EV_ICM-45686": O(32.46, None, 80, .08),
    "STEVAL-MKI251A": O(18.66, None, 74, .08),
    "H3LIS331DLTR": O(12.57, 10.48, 0, None, eta="17,868 due 25 Jan 2027"),
    "MMC5983MA": O(3.32, 2.68, 56569, 0),
    "MS561101BA03-50": O(12.25, 10.17, 26294, .30),
    "BMP581": O(3.35, 2.70, 252703, 0),
    "MAX-M10S-00B": O(11.16, None, 0, .08, eta="35,722 on order"),
    "LG290P03AAMD": O(81.66, 71.69, 0, .30, eta="200 due 19 Jan 2027"),
    "U.FL-R-SMT-1(10)": O(1.67, 1.42, 281269, .11),
    "2065600100": O(4.16, 2.39, 2804, .30, code="206560-0100"),
    "MS621FE-FL11E": O(2.58, 2.15, 1750, .11),
    "73251-1153": O(4.02, 3.69, 3951, .08),
    "ANNA-B412-00B": O(8.42, None, 7293, 0),
    "SN74LVC1G04DBVR": O(0.21, 0.131, 68956, 0),
    "EEH-ZC1E221P": O(2.07, 1.46, 877, 0),
    "W25N04KVZEIR": O(34.50, None, 1910, 0),
    "CY15B104QN-50SXI": O(21.16, 19.62, 0, 0, eta="1,409 due 28 Jan 2027"),
    "1843606": O(0.82, None, 5680, .35),
    "1847055": O(2.37, None, 0, .04, eta="2,424 due 31 Dec 2026"),
    "1843664": O(3.25, None, 109, .04),
    "1847181": O(11.90, None, 1888, .04),
    "SMBJ14CA": O(0.60, 0.268, 16957, 0),
    "DMP3013SFV-13": O(1.13, 0.519, 693, 0),
    "INA3221AIRGVR": O(4.12, 3.11, 19325, 0),
    "TPS62933DRLR": O(1.83, 1.34, 26534, 0),
    "74438357047": O(1.69, 1.61, 22482, 0),
    "HTSW-103-08-G-S-RA": O(0.43, None, 4232, .11),
    "TPS259470ARPWR": O(2.02, 1.49, 0, None, eta="50,816 due 31 Jan 2028"),
    "TPS259472ARPWR": O(1.95, 1.44, 13556, 0),
    "TPS259470LRPWR": O(1.95, 1.44, 0, None, eta="8,891 due 13 Aug 2027"),
    "TPS259474LRPWR": O(1.95, 1.44, 11289, 0),
    "LM66100DCKR": O(0.36, 0.251, 23875, 0),
    "TPS63070RNMR": O(3.37, 2.53, 8117, 0),
    "XFL4020-152MEC": O(2.30, 1.96, 0, .08, eta="43,642 due 4 Mar 2027"),
    "74438357015": O(1.69, 1.61, 2579, 0),
    "TLV75533PDBVR": O(0.54, 0.373, 0, 0, eta="181,857 on order"),
    "TLV75733PDBVR": O(0.36, 0.244, 0, 0, eta="16,293 due 8 Jan 2027"),
    "TPS7A2033PDBVR": O(0.42, 0.286, 0, 0, eta="286,535 on order"),
    "LP5907MFX-3.3/NOPB": O(0.87, 0.612, 105092, 0),
    "BAT54S,215": O(0.28, 0.119, 0, 0, eta="due 3 Dec 2027"),
    "BAT54SLT1G": O(0.16, 0.071, 0, 0, eta="1,189,948 on order"),
    "IRLML6344TRPBF": O(0.67, 0.466, 0, 0, eta="255,742 on order"),
    "SMF15A-TP": O(0.55, 0.386, 18358, .38, code="SMF15A", maker="Taiwan Semiconductor"),
    "INA180A2IDBVR": O(0.60, 0.418, 564, 0),
    "WSL2010R0100FEA": O(0.75, 0.454, 46740, .10),
    "TCA9555PWR": O(2.48, 1.83, 113, 0),
    "APTF1616SEEZGQBDC": O(1.11, 0.791, 0, .22, eta="115,279 on order"),
    "CMT-8540S-SMT-TR": O(4.25, 3.25, 4005, .10),
    "TPS22918DBVR": O(0.51, 0.408, 35176, 0),
    "SM04B-SRSS-TB": O(0.51, 0.433, 59205, .30, code="SM04B-SRSS-TB(LF)(SN)"),
    "SM04B-GHS-TB": O(0.39, 0.33, 0, .11, code="SM04B-GHS-TB(LF)(SN)", eta="490,968 on order"),
    "TPD4E05U06DQAR": O(0.91, 0.468, 478060, .38),
    "GRM155R71C104KA88D": O(0.50, 0.036, 49950, .11),
    "CL05A105KA5NQNC": O(0.31, 0.185, 289593, .12),
    "CL10A475KA8NQNC": O(0.63, 0.389, 158860, .12),
    "GRM21BR61E106KA73L": O(0.17, 0.095, 7250555, .11),
    "GRM21BR61A226ME44L": O(0.62, 0.383, 0, .11, eta="299,536 due 5 Feb 2029"),
    "GRM1555C1H150JA01D": O(0.45, 0.033, 144696, .11),
    "RC0402FR-0710KL": O(0.10, 0.011, 14059662, .08),
}

NEWARK = {
    "1847055": O(2.68, 2.21, 938, incl=True, code="69R9644",
                 url=NW + "phoenix-contact/1847055/tb-pluggable-mc-1-5-2-stf-3-5/dp/69R9644"),
    "1843606": O(0.774, 0.774, 7552, incl=True, code="71C4258", mult=10,
                 url=NW + "phoenix-contact/1843606/connector-header-tht-3-5mm-2way/dp/71C4258"),
    "H3LIS331DLTR": O(12.15, 12.15, 617, incl=True, code="52AC4473",
                      url=NW + "stmicroelectronics/h3lis331dltr/mems-accelerometer-100-200-400g/dp/52AC4473"),
    "MS561101BA03-50": O(13.96, 13.96, 4617, incl=True, code="20X0212",
                         url=NW + "te-connectivity/ms561101ba03-50/press-sens-barometric-10mbar-1/dp/20X0212"),
    "CY15B104QN-50SXI": O(20.61, 19.11, 562, incl=True, code="33AH3884",
                          url=NW + "search?st=CY15B104QN-50SXI"),
    "U.FL-R-SMT-1(10)": O(1.03, 0.717, 86498, incl=True, code="50P8856",
                          url=NW + "search?st=U.FL-R-SMT-1(10)"),
    "GRM21BR61A226ME44L": O(0.602, 0.602, 10798, incl=True, code="92AH5162",
                            url=NW + "murata/grm21br61a226me44l/cap-22uf-10v-mlcc-0805/dp/92AH5162"),
    "USB4105-GF-A": O(0.979, 0.865, 235, incl=True, url=NW + "search?st=USB4105-GF-A"),
    "ICM-45686": O(5.26, 4.53, 0, incl=True, eta="deliveries from 17 Apr 2027",
                   url=NW + "c/sensors-transducers/sensors?st=ICM-45686"),
    "LSM6DSV320XTR": O(8.78, 8.78, 0, incl=True, code="26AM8664", eta="taking orders, deliveries from 26 Dec 2026",
                       url=NW + "stmicroelectronics/lsm6dsv320xtr/mems-module-imu-6-axis-lga-14/dp/26AM8664"),
    "LSM6DSV32XTR": O(6.18, 6.18, 5016, incl=True, code="07AM7489",
                      url=NW + "stmicroelectronics/lsm6dsv32xtr/mems-mod-gyroscope-accelero-lga/dp/07AM7489"),
    "73251-1153": O(4.69, 4.69, 499, incl=True, code="81AK9294", url=NW + "search?st=73251-1153"),
    "1843664": O(3.64, 3.03, 3723, incl=True, code="71C4263",
                 url=NW + "phoenix-contact/1843664/header-vertical-3-5mm-8way/dp/71C4263"),
    "1847181": O(10.68, 8.80, 253, incl=True, code="69R9663",
                 url=NW + "phoenix-contact/1847181/terminal-block-pluggable-8pos/dp/69R9663"),
    "SMBJ14CA": O(0.573, 0.369, 647, incl=True, mult=5, maker="Littelfuse", url=NW + "search?st=SMBJ14CA"),
}
MOUSER["GXT21BR61C226ME13L"] = O(0.79, 0.48, 1583, .11, eta="9,000 due 29 Jan 2027")
MOUSER["ICM-40609-D"] = O(5.54, 4.52, 35406, 0)

# Parts kept only as fallbacks; everything else at DigiKey is priced in make_v2_parts.py.
DIGIKEY_EXTRA = {
    "ICM-40609-D": O(5.54, 4.769, 1920),
}

DIGIKEY_DUE = {
    "1847055": "250 due 24 Dec 2026",
    "1843664": "100 due 8 Feb 2027",
    "TPS259470LRPWR": "2,864 due 28 Dec 2026",
    "TPS259470ARPWR": "3,000 due 8 Jul 2027",
    "TLV75533PDBVR": "3,000 due 27 May 2027",
    "TPS7A2033PDBVR": "3,000 due 13 May 2027",
    "GRM21BR61A226ME44L": "3,000 due 23 Mar 2027",
    "BAT54S,215": "3,000 due 20 Dec 2027",
    "GXT21BR61C226ME13L": "2,995 due 2 Mar 2027",
}

DIGIKEY_CODE = {"73251-1153": ("0732511153", None)}

# Due within about a week of the check, in quantity: worth a back-order instead of a substitute.
SOON = {("DigiKey", "1847055"), ("Mouser", "1847055"), ("DigiKey", "TPS259470LRPWR")}

# Sellers beyond the big three. seen=False: the seller's own page could not be read.
OTHER = {
    "E22-400M30S": [
        ("RobotShop", O(6.71, None, 36, incl=True, seen=False,
                        url="https://www.robotshop.com/products/ebyte-e22-400m30s-sx1262-30dbm-spi-12km-ebyte-400mhz-lora-smd-sx1268")),
        ("Ebyte store", O(7.14, None, 0, eta="pre-order, ships from China",
                          url="https://ebyteiot.com/products/ebyte-e22-400m30s-sx1268-433mhz-lora-module-12km-long-range-spi-iot")),
        ("Tindie (Ebyte)", O(7.03, None, None, eta="stock not shown, ships from China",
                             url="https://www.tindie.com/products/ebyteiot/e22-400m30s-lora-smd-sx1268-wireless-module/")),
    ],
    "LSM6DSV320XTR": [
        ("LCSC", O(15.99, None, 1, eta="ships from China, duty extra",
                   url="https://www.lcsc.com/product-detail/C26633007.html")),
    ],
    "ICM-45686": [
        ("Braemac", O(6.40, None, 0, url="https://americas.braemac.com/products/invensense/icm-45686")),
        ("LCSC", O(8.15, None, 0, eta="ships from China, duty extra",
                   url="https://www.lcsc.com/search?q=ICM-45686")),
    ],
}

# Every other seller in the Octopart listings of the two IMUs, 23 Dec 2026, prices as listed there.
# (seller, price at 1 or at the minimum order, stock, minimum order, authorized distributor?)
OCTOPART = {
    "ICM-45686": [
        ("Avnet", 3.929, 0, "5,000", True), ("Component Distributors", 4.40, 0, "", True),
        ("Worldway", 4.144, 92596, "7", False), ("Weyland", 4.563, 15886, "", False),
        ("Win Source", 7.116, 30000, "8", False), ("UnikeyIC", 7.971, 796, "", False),
        ("Chipsmall", 10.332, 31075, "", False), ("Bettlink", 15.716, 10180, "", False),
        ("iodParts", None, 8007, "", False)],
    "LSM6DSV320XTR": [
        ("Arrow", 4.888, 0, "5,000", True), ("Avnet", 6.172, 0, "5,000", True), ("Future", 6.18, 0, "5,000", True),
        ("Worldway", 5.445, 20407, "7", False), ("Advanced Electronics", 5.54, 9272, "", False),
        ("ICSuperman", 6.316, 3748, "", False), ("UnikeyIC", 8.543, 10000, "5,000", False),
        ("Chipsmall", 14.167, 100630, "", False), ("iodParts", None, 8033, "", False),
        ("Onzuu", None, 2, "", False)],
}
for _mpn, _rows in OCTOPART.items():
    OTHER[_mpn] += [(_n, O(_p, None, _s, eta=f"minimum order {_m}" if _m else "", seen=False, broker=not _auth,
                           url="https://octopart.com/search?q=" + _mpn)) for _n, _p, _s, _m, _auth in _rows]

# Cheapest published US rate per order. Newark ships most of these from the UK and adds a
# handling and freight fee it doesn't publish, so its figure is a minimum.
SHIPPING = {"DigiKey": 8.49, "Mouser": 9.99, "Newark": 9.99}
