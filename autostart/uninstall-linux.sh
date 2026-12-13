#!/bin/sh
set -eu
systemctl --user disable --now just-hire-me-board.service || true
rm -f "$HOME/.config/systemd/user/just-hire-me-board.service"
systemctl --user daemon-reload
echo "Autostart off: just-hire-me-board removed."
