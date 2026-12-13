"""Keep the board alive: start it, ping /health, restart on failure.

Registered at logon by the install scripts beside this file (Windows
Task Scheduler, macOS launchd, Linux systemd user unit). The off switch
is the autostart_enabled setting in Settings: when OFF this supervisor
exits and restarts nothing. Restart delay doubles from 2 seconds and
caps at 60, so a board that cannot start does not spin the machine.
Standard library only.
"""
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
MAX_BACKOFF = 60


def backoff(restart_number):
    """Seconds to wait before restart number N (0-based), capped."""
    return min(2 ** (restart_number + 1), MAX_BACKOFF)


def health_ok(url, timeout=3.0):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            return json.loads(resp.read().decode("utf-8")).get("ok") is True
    except Exception:
        return False


def autostart_enabled(db_path):
    """Settings off switch. Missing database or setting means enabled:
    installing autostart was itself the opt-in."""
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?",
                ("autostart_enabled",)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return True
    if row is None:
        return True
    try:
        return json.loads(row[0]) is not False
    except (ValueError, TypeError):
        return str(row[0]).lower() not in ("false", "0", "off")


def supervise(start, health, sleep=time.sleep, enabled=lambda: True,
              max_restarts=None, poll_seconds=15, unhealthy_limit=3,
              max_polls=None):
    """Run start() and keep it alive. Returns why supervision ended."""
    if not enabled():
        return "disabled"
    restarts = 0
    polls = 0
    while True:
        proc = start()
        unhealthy = 0
        since_health = poll_seconds
        while True:
            if proc.poll() is not None:
                break
            if poll_seconds:
                sleep(1)
                since_health += 1
                if since_health < poll_seconds:
                    continue
                since_health = 0
            polls += 1
            if max_polls is not None and polls >= max_polls:
                return "poll_limit"
            if not enabled():
                proc.terminate()
                return "disabled"
            if health():
                unhealthy = 0
                restarts = 0
            else:
                unhealthy += 1
                if unhealthy >= unhealthy_limit:
                    proc.terminate()
                    try:
                        proc.wait(timeout=10)
                    except Exception:
                        pass
                    break
        if max_restarts is not None and restarts >= max_restarts:
            return "restart_cap"
        sleep(backoff(restarts))
        restarts += 1
        if not enabled():
            return "disabled"


def main():
    port = int(os.environ.get("JAW_UI_PORT", "8766"))
    host = os.environ.get("JAW_UI_HOST", "127.0.0.1")
    db_path = Path(os.environ.get("JAW_DB_PATH")
                   or PACKAGE / "jaw.db").expanduser()

    def start():
        print(f"Starting board on http://{host}:{port}", flush=True)
        return subprocess.Popen(
            [sys.executable, str(PACKAGE / "ui" / "server.py")],
            cwd=str(PACKAGE))

    # One missed-hunt catch-up check per start (Item 2). Records a
    # requested scan run for the agent; never invents results.
    try:
        sys.path.insert(0, str(PACKAGE))
        sys.path.insert(0, str(PACKAGE / "state"))
        from discovery.catchup import catchup_check
        from jaw_state.store import Store
        store = Store(str(db_path))
        from tools.backup import backup_if_due, vacuum_if_due
        print(backup_if_due(store), flush=True)
        print(vacuum_if_due(store), flush=True)
        from tools.prune_packets import (default_packet_dir,
                                         prune_packet_files)
        print(prune_packet_files(default_packet_dir(), store=store),
              flush=True)
        decision = catchup_check(store)
        if decision.get("missed"):
            print(decision["gap_line"], flush=True)
    except Exception as exc:
        print(f"Catch-up check skipped: {exc}", flush=True)

    result = supervise(
        start=start,
        health=lambda: health_ok(f"http://{host}:{port}/health"),
        enabled=lambda: autostart_enabled(db_path))
    print(f"Supervisor stopped: {result}. "
          "Turn autostart back on in Settings to resume.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
