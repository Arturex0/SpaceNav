#!/bin/zsh
# Double-click to start the layout tool. Uses the Python that comes with KiCad, so nothing else is needed.
cd "$(dirname "$0")"
exec "${KICAD_APP:-/Applications/KiCad/KiCad.app}/Contents/Frameworks/Python.framework/Versions/Current/bin/python3" tool/layout_tool.py
