"""Secret file lock-down, option A (proposal Item 4).

User-only permissions on install, plus a token rotation procedure in
Settings. Windows ACL command is checked by content; not run on a
real Windows machine here.
"""
import stat
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))

from tools.lock_secrets import (check_secret_files, lock_secret_file,
                                windows_acl_command)


class LockTest(unittest.TestCase):
    def test_lock_sets_owner_only(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            secret = Path(tmp) / "jaw.env"
            secret.write_text("JAW_USER_TOKEN=x\n", encoding="utf-8")
            secret.chmod(0o644)
            result = lock_secret_file(secret)
            self.assertTrue(result["locked"])
            if sys.platform != "win32":
                self.assertEqual(
                    stat.S_IMODE(secret.stat().st_mode) & 0o077, 0)

    def test_check_flags_permissive_and_missing(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            secret = Path(tmp) / "jaw.env"
            secret.write_text("x", encoding="utf-8")
            secret.chmod(0o644)
            report = check_secret_files([secret, Path(tmp) / "none.env"])
            self.assertFalse(report[0]["owner_only"])
            self.assertFalse(report[1]["exists"])

    def test_windows_acl_command_is_user_only(self):
        cmd = windows_acl_command(r"C:\Users\me\jaw.env", "me")
        self.assertIn("icacls", cmd)
        self.assertIn("/inheritance:r", cmd)
        self.assertIn("me:F", cmd)


class SettingsRotationTest(unittest.TestCase):
    def test_settings_shows_rotation_procedure(self):
        sys.path.insert(0, str(PACKAGE / "ui"))
        sys.path.insert(0, str(PACKAGE / "state"))
        import server as ui_server
        from jaw_state.store import Store
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            app = ui_server.App(store, "test-token")
            handler = type("H", (), {"headers": {},
                                     "path": "/settings"})()
            html = app.settings(handler)
            self.assertIn("Rotate your user token", html)
            self.assertIn("jaw.env", html)
            self.assertNotIn("test-token", html)


class InstallHookTest(unittest.TestCase):
    def test_installers_lock_secret_files(self):
        for name in ("install-windows.ps1", "install-macos.sh",
                     "install-linux.sh"):
            text = (PACKAGE / "autostart" / name).read_text(
                encoding="utf-8")
            self.assertIn("lock_secrets", text, name)


if __name__ == "__main__":
    unittest.main()
