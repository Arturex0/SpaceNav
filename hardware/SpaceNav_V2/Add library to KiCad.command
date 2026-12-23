#!/bin/zsh
# Double-click, with KiCad closed, to make the SpaceNav V2 parts available in every KiCad project.
cd "$(dirname "$0")"
exec "${KICAD_APP:-/Applications/KiCad/KiCad.app}/Contents/Frameworks/Python.framework/Versions/Current/bin/python3" tool/install_library.py
