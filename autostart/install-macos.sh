#!/bin/sh
# Register the board supervisor at login (launchd user agent).
set -eu
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
LABEL="com.justhireme.board"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<PLISTEOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$LABEL</string>
<key>ProgramArguments</key><array>
<string>$(command -v python3)</string>
<string>$ROOT/autostart/supervisor.py</string>
</array>
<key>WorkingDirectory</key><string>$ROOT</string>
<key>RunAtLoad</key><true/>
<key>KeepAlive</key><false/>
</dict></plist>
PLISTEOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Autostart on: board supervisor runs at login ($LABEL)."
echo "Board: http://127.0.0.1:8766  Off switch: Settings, or uninstall-macos.sh"
python3 "$ROOT/tools/lock_secrets.py" || true
