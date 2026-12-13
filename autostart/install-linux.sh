#!/bin/sh
# Register the board supervisor at login (systemd user unit).
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/just-hire-me-board.service" <<UNITEOF
[Unit]
Description=Just Hire Me board supervisor
After=network.target

[Service]
ExecStart=$(command -v python3) $ROOT/autostart/supervisor.py
WorkingDirectory=$ROOT
Restart=on-failure
RestartSec=30

[Install]
WantedBy=default.target
UNITEOF
systemctl --user daemon-reload
systemctl --user enable --now just-hire-me-board.service
echo "Autostart on: board supervisor runs at login (just-hire-me-board)."
echo "Board: http://127.0.0.1:8766  Off switch: Settings, or uninstall-linux.sh"
python3 "$ROOT/tools/lock_secrets.py" || true
