"""Privacy delete path, typed confirmation (proposal Item 26)."""
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from tools.delete_my_data import CONFIRMATION, delete_my_data


class DeleteTest(unittest.TestCase):
    def _tree(self, tmp):
        root = Path(tmp)
        (root / "jaw.db").write_bytes(b"db")
        (root / "jaw.db-wal").write_bytes(b"wal")
        (root / "jaw.env").write_text("token", encoding="utf-8")
        (root / "backups").mkdir()
        (root / "backups" / "jaw-backup-2026-12-13.db").write_bytes(b"b")
        (root / "packet-files" / "job-1-packet-1").mkdir(parents=True)
        (root / "packet-files" / "job-1-packet-1" / "Resume.pdf") \
            .write_bytes(b"cv")
        (root / "keep.txt").write_text("keep", encoding="utf-8")
        return root

    def test_wrong_confirmation_deletes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            report = delete_my_data(root, confirmation="yes")
            self.assertFalse(report["deleted"])
            self.assertTrue((root / "jaw.db").exists())

    def test_typed_confirmation_deletes_and_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._tree(tmp)
            report = delete_my_data(root, confirmation=CONFIRMATION)
            self.assertTrue(report["deleted"])
            self.assertFalse((root / "jaw.db").exists())
            self.assertFalse((root / "backups").exists())
            self.assertFalse((root / "packet-files").exists())
            self.assertTrue((root / "keep.txt").exists())
            self.assertGreater(report["bytes_freed"], 0)
            self.assertTrue(report["removed"])


if __name__ == "__main__":
    unittest.main()
