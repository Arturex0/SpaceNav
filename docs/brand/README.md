# SpaceNav logo (drafts)

`drafts.png` shows the three directions, each at app-icon size and at 120, 60 and 29 pt, plus direction A in the iOS light, dark and tinted appearances and as a lockup with the name. The single icons are SVG files in this folder.

| Draft | Idea |
|---|---|
| **A · Apogee** (`a-apogee*.svg`) | The flight itself: a solid ascent, warm orange at launch; apogee as a beacon sending two telemetry waves; a dotted descent, because that part is still to be found. Launch, link and recovery in one line. |
| **B · Beacon** (`b-beacon.svg`) | A rocket that is itself the transmitter. The most literal of the three. |
| **C · Seeker** (`c-seeker.svg`) | The recovery arrow, with a trail: "SpaceNav takes you to the rocket". |

To change them, edit `make_drafts.py` (every shape is on the 1024 × 1024 app-icon grid) and run it:

```bash
python3 docs/brand/make_drafts.py
```

To see the gallery as an image (macOS):

```bash
qlmanage -t -s 2000 -o /tmp docs/brand/drafts.svg
```
