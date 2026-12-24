# SpaceNav V2 board

The V2 flight computer board in KiCad 10, with every part placed at its real size: 222 parts on 38 × 73 mm, both sides used. There is no schematic and there are no traces yet. The point of this stage is to agree on where things go.

![Front of the board](../../docs/hardware/v2-board-front.webp)

What each part is and why it was chosen: [docs/hardware/v2-parts.html](../../docs/hardware/v2-parts.html).

## Move parts around

Double-click **Layout tool.command**. A page opens in your browser with the front and back of the board side by side. You need a Mac with KiCad 10 and nothing else.

- Drag a part and its small parts (capacitors, resistors) come along. Drag it onto the other side to flip it.
- Connectors snap to the nearest board edge and turn to face outwards.
- Press R to turn, F to flip, T to rearrange a chip's small parts around it, Cmd+Z to undo.
- The checks list overlaps, parts over the edge, and parts that should be closer together or further apart. Click one to select the parts.
- **Save** writes `layout.json` and updates the KiCad board. **3D view** saves first, then shows KiCad's 3D picture.
- Use the notes to say what you want and why. They are saved in `layout.json` with the positions.

The tool runs only on your computer, at http://127.0.0.1:8642. Close its Terminal window to stop it.

## Terminal blocks

Every battery, power and e-match wire goes into a Phoenix MPT 0,5 screw terminal block with 2.54 mm between wires. There are three:

| Where | Part | Order code | Wires, starting from the antenna end |
| --- | --- | --- | --- |
| Left edge | J6 | 1725672 (4-way) | Switch, switch, main battery −, main battery + |
| Right edge | J9 | 1725672 (4-way) | 5 V output, ground, pyro battery −, pyro battery + |
| Aft edge | J10 | 1725711 (8-way) | E-matches 1 to 4 from the left, two wires each |

They take wire from AWG 30 to AWG 20 and carry up to 6 A per wire. Tighten the screws to 0.12–0.15 Nm.

To compare other types, press **Choose screw terminals** in the layout tool (or open http://127.0.0.1:8642/terminals). It shows 17 types in 3D and puts any of them on this board.

- **All sizes** shows every type next to the board, each as a 4-way and an 8-way block. Click one for its size, current, wire range, order code and price.
- **On your board** puts your choice in place. The text under each connector says whether it fits, or which part is in the way and by how many millimetres.
- **Save my choice** writes the choice to `layout.json`. It doesn't change the KiCad board: for that, the new footprint has to be added to `tool/parts.py`.

The first time, and after each change to the board, KiCad needs about half a minute to make the 3D files. They go in `view3d/`, which isn't in this repository.

`Terminal blocks.kicad_pcb` shows the same blocks in KiCad (View > 3D Viewer). All of them come from KiCad's own library.

## Open it in KiCad

Open `SpaceNav_V2.kicad_pro`, then the PCB editor. View > 3D Viewer shows the board in 3D.

You can move parts in KiCad too. Save there, then press **Load from KiCad** in the layout tool. If the tool saves while the board is open in KiCad, use File > Revert in KiCad to see the change. Don't save in KiCad before that, or it overwrites the tool's version. The tool only moves the parts and redraws the board outline and its labels, so anything else you draw in KiCad stays.

To use these parts in other KiCad projects, quit KiCad and double-click **Add library to KiCad.command**.

## Why the parts are where they are

- **Antenna end:** the LoRa connector is on the edge with the radio right behind it on the back. Each GPS receiver sits right below its own antenna socket on the front.
- **Left edge, the laptop side:** Bluetooth, debug port with the status light beside it, USB-C and the two buttons. The Bluetooth antenna must be at an edge.
- **Right edge, the wiring side:** I2C, breakwires, one optional header for two servo plugs (one above the other), the 5 V output and the pyro battery.
- **Middle:** the processor, with its crystal and flight log beside it. The sensors are together on the centre line, away from the converters, the buzzer and the high currents.
- **Aft end:** the three terminal blocks around the two tall capacitors, so the high currents stay in this half. Each firing channel sits above its own two pins, 1 to 4 from the left.
- The tall parts are all on the front, so the back stays low.
- 73 mm is the shortest this arrangement allows. The servo pins come through the board just behind the radio, which covers most of the back, and the terminal block and mounting hole fill the rest of that edge.
- **Three large capacitors, not more:** C2 (220 µF) keeps the logic running through a short battery dropout, and the diode D12 stops the radio from draining it. C3 (100 µF) takes the first spike when an e-match fires. C1 (220 µF, flat) feeds the radio's transmit bursts and sits right over its supply pins.
- The converters' ceramic capacitors stand in two rows on the back (`ROWS` in `tool/placer.py`).
- The mounting holes are 32 × 67 mm apart, centre to centre.

## Where the parts come from

No footprint or 3D model was drawn by hand. Common parts come from KiCad 10's own library. The rest were downloaded from EasyEDA/LCSC, except the two noted below. The only changes are the courtyards (the rectangles used to find overlaps) and offsets that seat the 3D models on their pads. `FOOTPRINTS` in [tool/parts.py](tool/parts.py) lists the source of each one.

Some parts had no download of their own, so a part with the same outline stands in:

| Part | Stand-in |
| --- | --- |
| ICM-45686 | ICM-42688-P |
| LSM6DSV320X | LSM6DSV32X |
| ANNA-B412 | ANNA-B402 |
| TPS259470 | TPS259472A |
| S1216F8 | Footprint from the V1 board, 3D model of a u-blox NEO-M8N |
| CMT-8540S buzzer | Footprint and 3D model of the CMT-8504. The pads match the CMT-8540S datasheet |
| XFL4020 inductor | Its own footprint, 3D model of the XAL4020 |

Compare these with the maker's datasheet before ordering boards.

**The downloaded 3D models are not in this repository**, because their licences are unclear. Without them the board still opens and works, but 21 kinds of part show no body in 3D. To get one, download its STEP file with [easyeda2kicad](https://pypi.org/project/easyeda2kicad/) and save it as `3dmodels/<footprint name>.step`. The LCSC number is in `FOOTPRINTS`:

```
pip install easyeda2kicad
easyeda2kicad --lcsc_id C39843328 --footprint --3d --output downloads/RP2354B
```

EasyEDA stops answering after about 20 parts in a row, so spread them out. The backup cell (MS621FE-FL11E) comes from Antmicro's open hardware library instead, and the NEO-M8N from a public GitHub project.

## Files

| File | What it is |
| --- | --- |
| `SpaceNav_V2.kicad_pro`, `.kicad_pcb` | The KiCad project and board |
| `layout.json` | Position, rotation and side of each part, plus your notes. The layout tool reads and writes it |
| `SpaceNav_V2.pretty/` | The 50 footprints |
| `tool/parts.py` | The list of parts: footprint, value, which chip each small part belongs to, and what should sit near what |
| `tool/placer.py` | The starting layout and the checks. `python3 tool/placer.py --check` runs the checks. Without `--check` it replaces `layout.json` with the starting layout |
| `tool/layout_tool.py`, `.html` | The layout tool |
| `tool/terminals.py`, `.html`, `.json` | The terminal blocks: list, fit check, 3D page and measured outlines. Run `terminals.py` with KiCad's Python after changing the list |
| `Terminal blocks.kicad_pcb`, `.kicad_pro` | The comparison board, made by `terminals.py` |
| `tool/three.min.js` | three.js, the 3D library for that page (MIT licence) |
| `tool/board.py` | Moves positions between `layout.json` and the KiCad board |
| `tool/make_library.py` | Builds the footprint library from KiCad's library and `downloads/`. Add footprint names to build only those |
| `tool/install_library.py` | Adds the library to KiCad for all projects |

## Not done yet

- Schematic, traces, copper areas and the 6-layer stack-up details.
- KiCad's design check still reports 8 errors, all on the USB-C connector, where two pads of the same net share one spot. They go away once a schematic names the nets. The remaining warnings are about printed lines near pads and edges.
