#!/usr/bin/env bash
# Installs or updates the ground station service on the Pi. Safe to run again.
# tools/gs_sync.sh runs it after copying the code; by hand:
#   sudo /opt/spacenav/src/ground/deploy/install.sh
#
# Expects the code in /opt/spacenav/src and its virtual environment in
# /opt/spacenav/venv (both owned by the login user, so updates need no root).
# Never overwrites /etc/spacenav/station.toml or the key once they exist.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "run with sudo" >&2
    exit 1
fi
HERE="$(cd "$(dirname "$0")" && pwd)"
VENV=/opt/spacenav/venv

# A system account for the service: no login, no home, may use serial ports.
if ! id spacenav >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /var/lib/spacenav --shell /usr/sbin/nologin spacenav
fi
usermod -aG dialout spacenav
# The person deploying may read the recordings.
if [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ]; then
    usermod -aG spacenav "$SUDO_USER"
fi

install -d -m 750 -o root -g spacenav /etc/spacenav
if [ ! -f /etc/spacenav/station.toml ]; then
    install -m 640 -o root -g spacenav "$HERE/station.toml" /etc/spacenav/station.toml
fi
if [ -f /etc/spacenav/vehicle1.key ]; then
    chown root:spacenav /etc/spacenav/vehicle1.key
    chmod 640 /etc/spacenav/vehicle1.key
fi

# Fixed /dev/spacenav/<device>-<console|link> names; ModemManager kept away.
install -m 644 "$HERE/60-spacenav.rules" /etc/udev/rules.d/60-spacenav.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=tty

install -m 644 "$HERE/spacenav-station.service" /etc/systemd/system/spacenav-station.service
install -d /etc/avahi/services
install -m 644 "$HERE/spacenav-station.avahi" /etc/avahi/services/spacenav-station.service

# The tools on the PATH for everyone.
ln -sf "$VENV/bin/spacenav" /usr/local/bin/spacenav
ln -sf "$VENV/bin/spacenav-station" /usr/local/bin/spacenav-station

systemctl daemon-reload
systemctl enable --quiet spacenav-station
systemctl restart spacenav-station
sleep 2
systemctl --no-pager --lines=8 status spacenav-station | sed -n '1,3p;/Main PID/p'
journalctl -u spacenav-station --no-pager -n 6 -o cat
