"""Size estimate for the SpaceNav V2 board: a floor plan to scale, checked for overlaps.

Every block is a real outline in millimetres. Big parts use the courtyard (body, pads and
clearance) of their KiCad 9 library footprint; parts without one use the datasheet's outline plus
0.5 mm. A group of small parts is one block: the sum of its courtyards plus 10-30% for routing.
The plan proves the parts fit. It is not a layout: positions will move once traces are drawn.

x runs across the board from the left, y down from the LoRa end, both sides seen from the front.
"""

W, H = 40.0, 95.0
V1_W, V1_H = 32.0, 61.5   # SpaceNav_V1/SpaceNav_FC.kicad_pcb, board edge

# name, x, y, width, height, kind, label lines
BOTH = [  # through-hole or edge parts that use the board's full thickness
    ("hole", 0, 0, 5.9, 5.9, "hole", ()), ("hole", 34.1, 0, 5.9, 5.9, "hole", ()),
    ("hole", 8, 89.1, 5.9, 5.9, "hole", ()), ("hole", 34.1, 89.1, 5.9, 5.9, "hole", ()),
    ("sma", 11.5, 0, 17, 6, "conn", ("LoRa SMA",)),
    ("pyro battery", 0, 44.5, 8.25, 18.3, "conn", ("Pyro", "battery")),
    ("main battery", 0, 64, 8.25, 18.3, "conn", ("Main", "battery")),
    ("pyro channels", 31.75, 48, 8.25, 39.3, "conn", ("E-match", "1–4,", "8 pins")),
]
FRONT = BOTH + [
    ("swd", 0, 7, 6.56, 6.8, "conn", ("SWD",)),
    ("i2c", 0, 14.3, 6.56, 7.8, "conn", ("I2C",)),
    ("breakwire", 0, 22.6, 6.4, 9.46, "conn", ("Break", "wires")),
    ("mcu", 8, 7, 15, 15, "logic", ("RP2354B,", "crystal,", "core supply")),
    ("small", 23.5, 7, 5, 10.7, "logic", ("USB", "ESD")),
    ("usb", 29, 7, 11, 10.7, "conn", ("USB-C",)),
    ("memory", 24, 18.5, 11.5, 10, "logic", ("NAND log,", "FRAM")),
    ("button", 36, 18.5, 4, 5.6, "logic", ()), ("button", 36, 24.6, 4, 5.6, "logic", ()),
    ("sensors", 7.5, 23, 13, 12, "sense", ("IMUs, baros,", "magnetometer")),
    ("max-m10s", 22, 29.5, 11.8, 10.6, "rf", ("MAX-M10S", "GPS")),
    ("ufl", 34.5, 31, 5, 4.4, "rf", ("U.FL",)), ("ufl", 34.5, 36, 5, 4.4, "rf", ("U.FL",)),
    ("s1216", 8.5, 36.5, 13.2, 17, "rf", ("S1216F8", "apogee GPS")),
    ("buck-boosts", 22.2, 42.5, 9.3, 22.3, "power", ("3.6 V and", "5 V", "converters")),
    ("efuses", 8.75, 55.5, 11.25, 15.4, "power", ("Input and", "ARM eFuses,", "TVS, P-FET")),
    ("monitor", 8.75, 72.5, 11.25, 6.7, "power", ("Battery", "monitor")),
    ("ldos", 8.75, 81, 11.25, 4.1, "power", ("LDOs",)),
    ("firing", 20.5, 67, 11, 20.2, "pyro", ("4 firing", "FETs, shunt,", "amplifier")),
    ("bluetooth", 0, 84, 7.5, 11, "rf", ("Bluetooth",)),
]
BACK = BOTH + [
    ("e22", 14.5, 7, 25, 39.5, "rf", ("E22-400M30S", "1 W LoRa")),
    ("backup cell", 0, 7, 7.8, 8, "power", ("GPS cell",)),
    ("backup cell", 0, 15.5, 7.8, 8, "power", ("GPS cell",)),
    ("small", 8.3, 7, 5.7, 15.3, "logic", ("Small", "parts")),
    ("expander", 0, 24, 14, 12.3, "logic", ("Expander,", "outputs, LED")),
    ("cap", 8.75, 48.5, 10.5, 8.8, "power", ("220 µF",)), ("cap", 20.25, 48.5, 10.5, 8.8, "power", ("220 µF",)),
    ("cap", 8.75, 58.5, 10.5, 8.8, "power", ("220 µF",)), ("cap", 20.25, 58.5, 10.5, 8.8, "power", ("220 µF",)),
    ("cap", 8.75, 68.5, 10.5, 8.8, "power", ("220 µF",)),
    ("buzzer", 20.25, 68.5, 10, 11.8, "logic", ("Buzzer",)),
    ("no copper", 0, 84, 7.5, 11, "keep", ("No", "copper")),
]


def check(side, blocks):
    """Stop the build if two blocks overlap or one hangs off the board."""
    for i, (n, x, y, w, h, *_) in enumerate(blocks):
        assert 0 <= x and 0 <= y and x + w <= W + .01 and y + h <= H + .01, f"{side}: {n} is off the board"
        for m, x2, y2, w2, h2, *_ in blocks[:i]:
            assert x + w <= x2 or x2 + w2 <= x or y + h <= y2 or y2 + h2 <= y, f"{side}: {n} overlaps {m}"
    return sum(b[3] * b[4] for b in blocks)


FILL = (check("front", FRONT) + check("back", BACK)) / (2 * W * H)


def svg(title, blocks, aria):
    s, m = 8, 6   # drawing units per millimetre, margin
    out = [f'<svg viewBox="0 0 {W * s + 2 * m:.0f} {H * s + 2 * m:.0f}" role="img" aria-label="{aria}">'
           f'<rect class="pcb" x="{m}" y="{m}" width="{W * s:.0f}" height="{H * s:.0f}" rx="10"/>']
    for _, x, y, w, h, kind, label in blocks:
        X, Y, bw, bh = m + x * s, m + y * s, w * s, h * s
        if kind == "hole":
            out.append(f'<circle class="b-hole" cx="{X + bw / 2:.1f}" cy="{Y + bh / 2:.1f}" r="{2.7 * s / 2:.1f}"/>')
            continue
        out.append(f'<rect class="b-{kind}" x="{X:.1f}" y="{Y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3"/>')
        top = Y + bh / 2 - (len(label) - 1) * 8 + 5
        cls = "b-t b-tc" if kind == "conn" else "b-t"
        out += [f'<text class="{cls}" x="{X + bw / 2:.1f}" y="{top + i * 16:.1f}">{t}</text>' for i, t in enumerate(label)]
    return f'<figure class="side"><figcaption>{title}</figcaption>{"".join(out)}</svg></figure>'


def figure():
    return ('<div class="sides">'
            + svg("Front", FRONT, "Front of the board: processor, sensors, memory, two GPS receivers, converters, "
                                  "firing circuits and Bluetooth, with connectors along the edges.")
            + svg("Back, seen through the front", BACK, "Back of the board: the 1 W radio at the SMA end, five "
                                                        "large capacitors, the expander, two backup cells and the buzzer.")
            + "</div>")


if __name__ == "__main__":
    print(f"{W:g} x {H:g} mm, {FILL:.0%} of both sides covered; V1 was {V1_W:g} x {V1_H:g} mm")
