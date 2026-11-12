#!/usr/bin/env bash
# Flashes a SpaceNav board plugged into the ground station Pi:
#   tools/gs_flash.sh tracker|flight|modem|handheld [ssh-host] [uf2]
# Reboots the board into its bootloader over its device link (or uses one
# already sitting in the bootloader as the RPI-RP2 drive), copies the
# firmware from build/firmware/<type>/spacenav_<type>.uf2 onto it, and waits
# for it to come back. The station service is paused while the modem is
# flashed. Build first:  cmake --build build
set -euo pipefail
TYPE="${1:?usage: tools/gs_flash.sh tracker|flight|modem|handheld [ssh-host] [uf2]}"
HOST="${2:-spacenav-gs}"
UF2="${3:-$(cd "$(dirname "$0")/.." && pwd)/build/firmware/$TYPE/spacenav_$TYPE.uf2}"
[ -f "$UF2" ] || { echo "no $UF2 - build first" >&2; exit 1; }
scp -q "$UF2" "$HOST:/tmp/flash.uf2"
ssh "$HOST" "TYPE=$TYPE bash -s" <<'EOS'
set -e
    LINK=/dev/spacenav/$TYPE-link
    paused=0
    if [ "$TYPE" = modem ] && systemctl is-active --quiet spacenav-station; then
        sudo systemctl stop spacenav-station; paused=1
    fi
    if [ -e "$LINK" ]; then
        spacenav bootloader --port "$LINK" || true
    fi
    DEV=""
    for i in $(seq 1 40); do
        DEV=$(lsblk -nro NAME,LABEL | awk "\$2==\"RPI-RP2\"{print \$1}" | head -1)
        [ -n "$DEV" ] && break
        sleep 0.25
    done
    if [ -z "$DEV" ]; then
        echo "no RPI-RP2 drive: the $TYPE is not on the Pi's USB (or hold BOOTSEL while plugging it in)" >&2
        [ $paused = 1 ] && sudo systemctl start spacenav-station
        exit 1
    fi
    sudo mkdir -p /mnt/rp2
    sudo mount "/dev/$DEV" /mnt/rp2
    sudo cp /tmp/flash.uf2 /mnt/rp2/
    sudo sync
    sudo umount /mnt/rp2 2>/dev/null || true
    for i in $(seq 1 60); do [ -e "$LINK" ] && break; sleep 0.25; done
    [ $paused = 1 ] && sudo systemctl start spacenav-station
    ls -l "$LINK" >/dev/null && echo "$TYPE flashed"
EOS
