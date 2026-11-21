#!/usr/bin/env bash
# Copies this repository to the ground station Pi, (re)installs the ground
# software there and restarts the station service. Run from anywhere:
#   tools/gs_sync.sh [ssh-host]
#
# The host defaults to "spacenav-gs" (an entry in ~/.ssh/config, see
# docs/ground-station.md). Build output, virtual environments, git data and
# flight-log data stay on this computer. On the Pi:
#   /opt/spacenav/src    the code          /opt/spacenav/venv   its Python environment
# both owned by the login user; ground/deploy/install.sh does the root part.
set -euo pipefail

HOST="${1:-spacenav-gs}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

ssh "$HOST" 'sudo install -d -o "$USER" -g "$USER" /opt/spacenav /opt/spacenav/src'

rsync -az --delete \
    --exclude .git --exclude build --exclude .venv --exclude '__pycache__' --exclude '*.egg-info' \
    --exclude .DS_Store --exclude 'log_analyzer/data' --exclude 'log_analyzer/output' \
    --exclude 'tests/host/build' --exclude .claude \
    "$REPO/" "$HOST:/opt/spacenav/src/"

# The station runs from /opt/spacenav/src (an editable install), so new code
# takes effect without reinstalling. pip runs only on the first install or
# when ground/pyproject.toml (the dependencies) changed - it needs internet,
# which the Pi doesn't have on its own SpaceNav-GS network.
ssh "$HOST" 'set -e
    VENV=/opt/spacenav/venv; SRC=/opt/spacenav/src/ground; MARK=/opt/spacenav/.installed-pyproject
    [ -x $VENV/bin/python ] || python3 -m venv $VENV
    where=$($VENV/bin/python -c "import os, spacenav_ground as m; print(os.path.dirname(m.__file__))" 2>/dev/null || true)
    sum=$(sha256sum $SRC/pyproject.toml | cut -d" " -f1)
    if [ "$where" = "$SRC/spacenav_ground" ] && [ ! -f $MARK ]; then
        echo "$sum" > $MARK                      # installed before this check existed
    fi
    if [ "$where" = "$SRC/spacenav_ground" ] && [ "$(cat $MARK)" = "$sum" ]; then
        echo "code updated (editable install, dependencies unchanged - no pip needed)"
    elif $VENV/bin/pip install -q -e "$SRC[station]" >/tmp/spacenav-pip.log 2>&1; then
        echo "$sum" > $MARK
        echo "installed / reinstalled the ground package"
    else
        echo "WARNING: pip install failed (no internet on the Pi?) - see /tmp/spacenav-pip.log on the Pi."
        echo "         The dependencies changed or the package was never installed: connect the Pi to the"
        echo "         internet once (Ethernet) and run this again."
    fi
    sudo /opt/spacenav/src/ground/deploy/install.sh'
