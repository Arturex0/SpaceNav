#!/usr/bin/env python3
"""Add the SpaceNav_V2 footprints and 3D models to KiCad 10 for all projects (macOS).

    python3 tool/install_library.py

Copies them to ~/Documents/KiCad/10.0 and adds one line to KiCad's list of footprint libraries,
after saving a copy of that list. Run it again after changing the library. The SpaceNav_V2
project itself does not need this: it brings its own library.
"""
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = os.path.expanduser("~")
USER = os.environ.get("KICAD10_DOCUMENTS", HOME + "/Documents/KiCad/10.0")
TABLE = os.environ.get("KICAD_CONFIG_HOME", HOME + "/Library/Preferences/kicad") + "/10.0/fp-lib-table"
LIB, MODELS = USER + "/footprints/SpaceNav_V2.pretty", USER + "/3dmodels/SpaceNav_V2.3dshapes"


def copy():
    """Footprints and models, with the model paths pointing at the copies."""
    os.makedirs(LIB, exist_ok=True)
    os.makedirs(MODELS, exist_ok=True)
    models = [f for f in os.listdir(HERE + "/3dmodels") if f.endswith(".step")] if os.path.isdir(HERE + "/3dmodels") else []
    for f in models:
        shutil.copy(f"{HERE}/3dmodels/{f}", MODELS)
    names = [f for f in os.listdir(HERE + "/SpaceNav_V2.pretty") if f.endswith(".kicad_mod")]
    for f in names:
        with open(f"{HERE}/SpaceNav_V2.pretty/{f}", encoding="utf-8") as src:
            text = src.read().replace("${KIPRJMOD}/3dmodels", MODELS)
        with open(f"{LIB}/{f}", "w", encoding="utf-8") as dst:
            dst.write(text)
    print(f"Copied {len(names)} footprints and {len(models)} downloaded 3D models to {USER}")


def register():
    with open(TABLE, encoding="utf-8") as f:
        text = f.read()
    if re.search(r'\(name "?SpaceNav_V2"?\)', text):
        return print("KiCad already lists the SpaceNav_V2 library.")
    if subprocess.run(["pgrep", "-f", "KiCad.app/Contents/MacOS/kicad$"], capture_output=True).returncode == 0:
        sys.exit("KiCad is open, and it can overwrite its list of libraries when it closes.\nQuit KiCad, then run this again.")
    row = f'\t(lib (name "SpaceNav_V2") (type "KiCad") (uri "{LIB}") (options "") (descr "Parts of the SpaceNav V2 flight computer"))\n'
    end = text.rstrip().rfind(")")
    shutil.copy(TABLE, TABLE + ".before-SpaceNav_V2")
    with open(TABLE, "w", encoding="utf-8") as f:
        f.write(text[:end].rstrip() + "\n" + row + ")\n")
    print("Added the SpaceNav_V2 library. You will find it in KiCad's footprint list.")


if __name__ == "__main__":
    copy()
    register()
