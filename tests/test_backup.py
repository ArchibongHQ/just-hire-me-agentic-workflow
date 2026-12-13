"""Nightly backup, keep 14, weekly vacuum, restore tested (Item 3).

Local only: backups sit beside the database, owner-readable only,
nothing uploads anywhere.
"""
import sqlite3
import stat
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "state"))

from tools.backup import (backup_if_due, make_backup, restore_backup,
                          rotate, vacuum_if_due)
from jaw_state.store import Store


def make_store(tmp):
    store = Store(str(Path(tmp) / "jaw.db"))
    store.seed_defaults()
    store.set_setting("profile", {"name": "Test Person"})
    return store


class BackupTest(unittest.TestCase):
    def test_backup_is_restorable_copy(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = make_store(tmp)
            backup = make_backup(store.path, Path(tmp) / "backups")
            self.assertTrue(backup.exists())
            restored = Path(tmp) / "restored.db"
            result = restore_backup(backup, restored)
            self.assertTrue(result["ok"])
            check = Store(str(restored))
            self.assertEqual(check.get_setting("profile")["name"],
                             "Test Person")

    @unittest.skipIf(sys.platform == "win32",
                     "POSIX mode; Windows uses ACL lock-down")
    def test_backup_file_owner_only(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = make_store(tmp)
            backup = make_backup(store.path, Path(tmp) / "backups")
            mode = stat.S_IMODE(backup.stat().st_mode)
            self.assertEqual(mode & 0o077, 0)

    def test_rotate_keeps_newest_14(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            folder = Path(tmp)
            for i in range(20):
                (folder / f"jaw-backup-2026-12-{i + 1:02d}.db").write_bytes(b"x")
            removed = rotate(folder, keep=14)
            self.assertEqual(len(removed), 6)
            left = sorted(p.name for p in folder.glob("*.db"))
            self.assertEqual(len(left), 14)
            self.assertEqual(left[0], "jaw-backup-2026-12-07.db")

    def test_backup_if_due_once_per_day(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = make_store(tmp)
            now = datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc)
            first = backup_if_due(store, now=now)
            self.assertTrue(first["ran"])
            second = backup_if_due(store, now=now + timedelta(hours=1))
            self.assertFalse(second["ran"])
            third = backup_if_due(store, now=now + timedelta(days=1))
            self.assertTrue(third["ran"])

    def test_vacuum_weekly(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = make_store(tmp)
            now = datetime(2026, 12, 13, tzinfo=timezone.utc)
            self.assertTrue(vacuum_if_due(store, now=now)["ran"])
            self.assertFalse(
                vacuum_if_due(store, now=now + timedelta(days=3))["ran"])
            self.assertTrue(
                vacuum_if_due(store, now=now + timedelta(days=8))["ran"])
            conn = sqlite3.connect(store.path)
            self.assertEqual(
                conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            conn.close()


if __name__ == "__main__":
    unittest.main()
