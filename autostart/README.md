# Autostart and health restart

The board starts at logon and restarts itself if it dies or stops
answering its health ping. No silent stops.

Install, from this folder:

- Windows: `powershell -ExecutionPolicy Bypass -File .\install-windows.ps1`
  (Task Scheduler task `JustHireMeBoard`, at logon)
- macOS: `./install-macos.sh` (launchd user agent, at login)
- Linux: `./install-linux.sh` (systemd user unit, at login)

How it works: `supervisor.py` starts the board, pings
`http://127.0.0.1:8766/health` every 15 seconds, and restarts the
board after 3 failed pings or a crash. Restart delay doubles from
2 seconds and caps at 60 seconds, so a board that cannot start does
not spin the machine. A healthy ping resets the delay.

Off switch, visible: Settings on the board has an Autostart card.
Switch it OFF and the supervisor stops and restarts nothing. The
uninstall script for your platform removes the logon registration
entirely. Installing autostart is the opt-in; nothing registers
itself.

Note: the MCP server is not autostarted. Agent clients start it on
demand over stdio, which is the recommended single transport.
