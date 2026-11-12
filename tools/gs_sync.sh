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

ssh "$HOST" 'set -e
    [ -x /opt/spacenav/venv/bin/python ] || python3 -m venv /opt/spacenav/venv
    /opt/spacenav/venv/bin/pip install -q -e "/opt/spacenav/src/ground[station]" 2>&1 | grep -v -e "^\s*$" -e "!!" -e "\*\*\*" -e "Please be careful" -e "name as your package" -e "BuildBackendWarning" -e "Editable installation" || true
    sudo /opt/spacenav/src/ground/deploy/install.sh'
