# SpaceNav logo

**Chosen (2026-11-12): Pure · Midnight**, a white rocket sending an orange signal, on deep navy. It's the iPhone app's icon: `ios/SpaceNav/Assets.xcassets/AppIcon.appiconset/AppIcon.png` (1024 px, square, no transparency: iOS rounds the corners itself), exported from `appicon.svg`. To export it again after a change:

```bash
qlmanage -t -s 1024 -o /tmp docs/brand/appicon.svg && sips -s format jpeg /tmp/appicon.svg.png --out /tmp/appicon.jpg && sips -s format png /tmp/appicon.jpg --out ios/SpaceNav/Assets.xcassets/AppIcon.appiconset/AppIcon.png
```

(The detour through JPEG removes the transparency channel, which App Store icons mustn't have.)

## How it was chosen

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

## Beacon family (second round)

`beacons.png`: six minimal variants of B, the direction picked from the first round (`beacon-*.svg`, drawn by `make_beacons.py`).

| Variant | Idea |
|---|---|
| 1 · Pure | B reduced to the rocket and its signal: no window, no flame |
| 2 · Broadcast | Upright and symmetric, the rocket as a radio mast |
| 3 · Ping | The rocket inside a radar ping: tracked, located, found |
| 4 · Daylight | A light icon: orange rocket, blue signal on white |
| 5 · Fan | The signal as a bold fan, rocket in front (too close to the RSS feed icon) |
| 6 · Glass | Pure with an iOS 26 Liquid Glass feel: light from above, glass-like waves |

## Other styles (third round)

`styles.png`: eight directions that aren't based on Beacon (`style-*.svg`, drawn by `make_styles.py`): Orbit, North Star, Horizon, Monogram, Pin, Scope, Dish, Constellation.

## Palettes (fourth round)

`palettes.png`: the three favourites (Pure, Glass, Ping) in six palettes: Midnight, Indigo, Teal, Sunset, Graphite, Rocket Red (`palette-*.svg`, drawn by `make_palettes.py`). Next step: pick one, then refine it (inset the waves, continuous corners), make the dark and tinted versions, export the 1024 px icon into `ios/SpaceNav/Assets.xcassets/AppIcon.appiconset`.
