"""Phase 4 immutable transition log tests (schema v12)."""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_state import Store  # noqa: E402


class TransitionLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def seed_job(self):
        result = self.store.save_job({
            "company": "Acme Care", "title": "Nurse",
            "canonical_url": "https://example.com/j/1",
            "source": "ats:greenhouse", "ring": "ring1",
            "fit_score": 82})
        return int(result)

    def test_job_status_change_is_logged(self):
        job_id = self.seed_job()
        self.store.set_job_status(job_id, "approved", decided_by="user")
        rows = self.store.list_transitions(entity="job",
                                           entity_id=job_id)
        self.assertTrue(rows)
        last = rows[0]
        self.assertEqual(last["to_status"], "approved")
        self.assertEqual(last["actor"], "user")

    def test_discard_is_logged_with_reason(self):
        job_id = self.seed_job()
        self.store.discard_job(job_id, reason="portal only")
        rows = self.store.list_transitions(entity="job",
                                           entity_id=job_id)
        self.assertEqual(rows[0]["to_status"], "discarded")
        self.assertIn("portal only", rows[0]["reason"])

    def test_log_is_immutable(self):
        job_id = self.seed_job()
        self.store.set_job_status(job_id, "skipped", decided_by="user")
        conn = sqlite3.connect(self.store.path)
        try:
            with self.assertRaises(sqlite3.Error):
                conn.execute(
                    "UPDATE transition_log SET to_status = 'approved'")
                conn.commit()
            with self.assertRaises(sqlite3.Error):
                conn.execute("DELETE FROM transition_log")
                conn.commit()
        finally:
            conn.close()

    def test_packet_and_dispatch_transitions_logged(self):
        job_id = self.seed_job()
        packet_id = self.store.save_packet(
            {"job_id": job_id, "status": "ready"})
        self.store.set_packet_status(packet_id, "approved",
                                     decided_by="user")
        rows = self.store.list_transitions(entity="packet",
                                           entity_id=packet_id)
        self.assertEqual(rows[0]["to_status"], "approved")
        self.store.create_dispatch(job_id, packet_id=packet_id)
        self.store.update_dispatch(job_id, "running")
        rows = self.store.list_transitions(entity="dispatch")
        self.assertTrue(any(r["to_status"] == "running" for r in rows))

    def test_schema_version_at_least_12_and_idempotent(self):
        self.assertGreaterEqual(self.store.init_db(), 12)
        self.assertGreaterEqual(self.store.init_db(), 12)


if __name__ == "__main__":
    unittest.main()
