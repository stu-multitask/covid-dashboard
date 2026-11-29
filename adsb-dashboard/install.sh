#!/usr/bin/env bash
# Install the ADS-B dashboard as a systemd service that runs from this folder.
#   ./install.sh            install / update and start
#   ./install.sh uninstall  stop and remove the service (keeps this folder)
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
RUN_AS="${SUDO_USER:-$(id -un)}"
UNIT=/etc/systemd/system/adsb-dashboard.service
SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO="sudo"

if [ "${1:-}" = "uninstall" ]; then
  $SUDO systemctl disable --now adsb-dashboard 2>/dev/null || true
  $SUDO rm -f "$UNIT"; $SUDO systemctl daemon-reload
  echo "Removed adsb-dashboard service. Files in $DIR were left in place."; exit 0
fi

command -v python3 >/dev/null || { echo "python3 is required (sudo apt install python3)"; exit 1; }
mkdir -p "$DIR/data"; chown "$RUN_AS" "$DIR/data" 2>/dev/null || $SUDO chown "$RUN_AS" "$DIR/data"

if [ ! -f "$DIR/config.json" ]; then
  echo "No config.json yet - starting the setup wizard."
  if [ "$(id -un)" = "$RUN_AS" ]; then python3 "$DIR/setup.py"; else sudo -u "$RUN_AS" python3 "$DIR/setup.py"; fi
fi

GROUPS_LINE=""
getent group docker >/dev/null && GROUPS_LINE="SupplementaryGroups=docker"

$SUDO tee "$UNIT" >/dev/null <<UNIT
[Unit]
Description=ADS-B Pi feed dashboard
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_AS
$GROUPS_LINE
WorkingDirectory=$DIR
ExecStart=/usr/bin/env python3 $DIR/server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT

$SUDO systemctl daemon-reload
$SUDO systemctl enable adsb-dashboard >/dev/null 2>&1
$SUDO systemctl restart adsb-dashboard
PORT=$(python3 -c "import json;print(json.load(open('$DIR/config.json')).get('port',8099))" 2>/dev/null || echo 8099)
IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo "Dashboard running:  http://${IP:-<pi-address>}:$PORT/"
