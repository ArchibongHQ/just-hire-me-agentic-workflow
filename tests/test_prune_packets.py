"""Prune packet working files over 90 days (proposal Item 8).

Evidence rows are permanent: pruning touches only working files on
disk, never the database evidence. Every prune is logged, and a size
warning fires when the folder grows past its threshold.
"""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "state"))

from tools.prune_packets import packet_dir_size, prune_packet_files
from jaw_state.store import Store


def make_packet(base, name, age_days, size=100):
    folder = base / name
    folder.mkdir(parents=True)
    (folder / "Resume.pdf").write_bytes(b"x" * size)
    old = time.time() - age_days * 86400
    os.utime(folder / "Resume.pdf", (old, old))
    os.utime(folder, (old, old))
    return folder


class PruneTest(unittest.TestCase):
    def test_old_pruned_young_kept_evidence_untouched(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp) / "packet-files"
            make_packet(base, "job-1-packet-1", age_days=120)
            make_packet(base, "job-2-packet-2", age_days=10)
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            result = prune_packet_files(base, store=store)
            self.assertEqual(result["pruned"], ["job-1-packet-1"])
            self.assertFalse((base / "job-1-packet-1").exists())
            self.assertTrue((base / "job-2-packet-2").exists())
            events = [e for e in store.list_events()
                      if e["type"] == "packet_prune"]
            self.assertEqual(len(events), 1)

    def test_only_packet_folders_pruned(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp) / "packet-files"
            make_packet(base, "keep-me", age_days=365)
            result = prune_packet_files(base)
            self.assertEqual(result["pruned"], [])
            self.assertTrue((base / "keep-me").exists())

    def test_size_warning(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            base = Path(tmp) / "packet-files"
            make_packet(base, "job-1-packet-1", age_days=1, size=5000)
            self.assertGreater(packet_dir_size(base), 4000)
            result = prune_packet_files(base, size_warn_bytes=1000)
            self.assertTrue(result["size_warning"])
            quiet = prune_packet_files(base, size_warn_bytes=10**9)
            self.assertFalse(quiet["size_warning"])


if __name__ == "__main__":
    unittest.main()
