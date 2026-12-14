#!/bin/sh
# Just Hire Me installer for macOS, version __VERSION__.
# Status: script-only, unverified on a Mac in this build. It mirrors
# the Linux installer, which is built and tested. Installs into your
# home folder. No admin rights, no network calls, no secrets asked
# for. Your existing database is kept and backed up.
set -eu

APP_DIR="${JAW_INSTALL_DIR:-$HOME/Library/Application Support/JustHireMe}"
BIN_DIR="$HOME/.local/bin"
SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"

command -v python3 >/dev/null 2>&1 || {
  echo "Python 3.11 or newer is required. Install it, then re-run."
  exit 1
}

mkdir -p "$APP_DIR" "$BIN_DIR"
if [ -f "$APP_DIR/jaw.db" ]; then
  cp "$APP_DIR/jaw.db" "$APP_DIR/jaw.db.backup-$(date +%Y%m%d%H%M%S)"
  echo "Existing database backed up; it is never overwritten."
fi

for item in ui mcp-server state pipeline discovery scoring writing \
            providers jaw_platform tools export conformance skills \
            autostart packaging README.md LICENSE RULEBOOK.md \
            AGENT-MANUAL.md ACTION-API.md writing_gate.py; do
  if [ -e "$SOURCE_DIR/$item" ]; then
    cp -R "$SOURCE_DIR/$item" "$APP_DIR/"
  fi
done

cat > "$BIN_DIR/just-hire-me" <<EOF
#!/bin/sh
exec python3 "$APP_DIR/ui/server.py" "\$@"
EOF
chmod +x "$BIN_DIR/just-hire-me"

python3 "$APP_DIR/tools/doctor.py" || true
echo "Installed to $APP_DIR"
echo "Start the board with: just-hire-me"
echo "Then open http://127.0.0.1:8766/review"
echo "Set JAW_USER_TOKEN in your environment to unlock changes."
