"""Autostart plus health restart (proposal Item 1).

The board must start at logon and restart itself when it dies or stops
answering, with capped backoff, and the user must see an off switch in
Settings. Windows scripts are checked by content here; they are not run
on a real Windows machine in this suite.
"""
import importlib.util
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
SUPERVISOR = PACKAGE / "autostart" / "supervisor.py"


def load_supervisor():
    spec = importlib.util.spec_from_file_location("supervisor", SUPERVISOR)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class BackoffTest(unittest.TestCase):
    def test_backoff_doubles_and_caps(self):
        mod = load_supervisor()
        self.assertEqual([mod.backoff(n) for n in range(7)],
                         [2, 4, 8, 16, 32, 60, 60])


class HealthPingTest(unittest.TestCase):
    def _serve(self, body, status=200):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}/health"

    def test_healthy_board_answers_ok(self):
        mod = load_supervisor()
        self.assertTrue(mod.health_ok(self._serve('{"ok": true}')))

    def test_sick_or_dead_board_is_not_healthy(self):
        mod = load_supervisor()
        self.assertFalse(mod.health_ok(self._serve('{"ok": false}')))
        self.assertFalse(mod.health_ok(self._serve("nope", status=500)))
        self.assertFalse(mod.health_ok("http://127.0.0.1:9/health",
                                       timeout=0.2))


class FakeProc:
    def __init__(self, alive_polls):
        self.alive_polls = alive_polls
        self.killed = False

    def poll(self):
        if self.alive_polls > 0:
            self.alive_polls -= 1
            return None
        return 1

    def terminate(self):
        self.killed = True

    def wait(self, timeout=None):
        return 1


class SupervisorLoopTest(unittest.TestCase):
    def test_dead_board_restarts_with_backoff_then_stops_at_cap(self):
        mod = load_supervisor()
        starts, sleeps = [], []

        def start():
            starts.append(1)
            return FakeProc(alive_polls=0)

        result = mod.supervise(start=start, health=lambda: True,
                               sleep=sleeps.append, max_restarts=3,
                               poll_seconds=0)
        self.assertEqual(len(starts), 4)  # first start plus 3 restarts
        self.assertEqual(sleeps, [2, 4, 8])
        self.assertEqual(result, "restart_cap")

    def test_unhealthy_board_is_terminated_and_restarted(self):
        mod = load_supervisor()
        procs = []

        def start():
            proc = FakeProc(alive_polls=99)
            procs.append(proc)
            return proc

        health_answers = iter([True, False, True, True])
        result = mod.supervise(
            start=start, health=lambda: next(health_answers, True),
            sleep=lambda s: None, max_restarts=1, poll_seconds=0,
            unhealthy_limit=1, max_polls=4)
        self.assertTrue(procs[0].killed)
        self.assertEqual(len(procs), 2)
        self.assertEqual(result, "poll_limit")

    def test_off_switch_stops_supervisor_without_restart(self):
        mod = load_supervisor()
        starts = []
        result = mod.supervise(
            start=lambda: starts.append(1) or FakeProc(0),
            health=lambda: True, sleep=lambda s: None,
            enabled=lambda: False)
        self.assertEqual(starts, [])
        self.assertEqual(result, "disabled")


class OffSwitchStoreTest(unittest.TestCase):
    def test_setting_read_from_database(self):
        mod = load_supervisor()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db = Path(tmp) / "jaw.db"
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, "
                         "value TEXT, updated_at TEXT)")
            conn.execute("INSERT INTO settings VALUES "
                         "('autostart_enabled', 'false', 'now')")
            conn.commit()
            conn.close()
            self.assertFalse(mod.autostart_enabled(db))
            self.assertTrue(mod.autostart_enabled(Path(tmp) / "none.db"))


class InstallScriptsTest(unittest.TestCase):
    def test_platform_scripts_exist_and_register_supervisor(self):
        cases = {
            "install-windows.ps1": ("Register-ScheduledTask", "AtLogOn",
                                    "supervisor.py"),
            "uninstall-windows.ps1": ("Unregister-ScheduledTask",),
            "install-macos.sh": ("launchctl", "RunAtLoad", "supervisor.py"),
            "uninstall-macos.sh": ("launchctl", "bootout"),
            "install-linux.sh": ("systemctl", "--user", "supervisor.py"),
            "uninstall-linux.sh": ("systemctl", "--user", "disable"),
        }
        for name, needles in cases.items():
            path = PACKAGE / "autostart" / name
            self.assertTrue(path.exists(), name)
            text = path.read_text(encoding="utf-8")
            for needle in needles:
                self.assertIn(needle, text, f"{name}: {needle}")

    def test_no_banned_dash_in_autostart(self):
        for path in (PACKAGE / "autostart").rglob("*"):
            if path.is_file():
                self.assertNotIn("\u2014",
                                 path.read_text(encoding="utf-8",
                                                errors="replace"),
                                 str(path))


class UiHealthAndSettingsTest(unittest.TestCase):
    def test_health_route_and_settings_card(self):
        sys.path.insert(0, str(PACKAGE / "ui"))
        sys.path.insert(0, str(PACKAGE / "state"))
        import server as ui_server
        from jaw_state.store import Store
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            app = ui_server.App(store, "test-token")
            handler = type("H", (), {"headers": {}, "path": "/settings"})()
            html = app.settings(handler)
            self.assertIn("Autostart", html)
            self.assertIn("/settings/autostart", html)
            handler.headers["Cookie"] = (
                f"jaw_session={handler.new_session}")
            csrf = app.csrf(handler)
            app.handle_post(handler, "/unlock",
                            {"csrf": [csrf], "token": ["test-token"]})
            target = app.handle_post(
                handler, "/settings/autostart",
                {"enabled": ["1"], "csrf": [csrf]})
            self.assertIn("ok=", target)
            self.assertTrue(store.get_setting("autostart_enabled"))


if __name__ == "__main__":
    unittest.main()
