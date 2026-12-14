"""Store: handoff discard, automatic preset default OFF, audit."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jaw_state import Store  # noqa: E402

PROOF = [{"parameter": "fit_threshold", "required": ">= 80",
          "actual": 90, "passed": True}]


class DiscardAutoApplyStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "test.db"))
        self.store.seed_defaults()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def make_job(self, **overrides):
        job = {"company": "Acme", "title": "Product Manager",
               "job_url": "https://boards.greenhouse.io/acme/jobs/1",
               "ring": "ring1", "fit_score": 90}
        job.update(overrides)
        return int(self.store.save_job(job))

    def test_automatic_applications_seed_off_and_never_overwritten(self):
        settings = self.store.get_automatic_applications()
        self.assertFalse(settings["enabled"])
        self.store.set_automatic_applications(
            {**settings, "enabled": True, "enabled_by": "user"})
        self.store.seed_defaults()
        self.assertTrue(
            self.store.get_automatic_applications()["enabled"])

    def test_discard_keeps_record_reason_and_history(self):
        job_id = self.make_job()
        gone = self.store.discard_job(job_id, "CAPTCHA stop")
        self.assertEqual(gone["status"], "discarded")
        self.assertEqual(gone["workflow_stage"], "discarded")
        self.assertEqual(gone["discard_reason"], "CAPTCHA stop")
        self.assertIn("CAPTCHA stop", gone["latest_word"])
        events = self.store.list_events(10, job_id=job_id)
        self.assertEqual(events[0]["type"], "handoff_discarded")
        self.assertIn("CAPTCHA stop", events[0]["message"])
        again = self.store.discard_job(job_id, "other reason")
        self.assertEqual(again["discard_reason"], "CAPTCHA stop")

    def test_discarded_never_resurrects(self):
        job_id = self.make_job()
        self.store.discard_job(job_id, "needs human login")
        with self.assertRaises(PermissionError):
            self.store.set_job_status(job_id, "approved",
                                      decided_by="user")
        with self.assertRaises(PermissionError):
            self.store.update_job(job_id, workflow_stage="approved")
        # A later hunt finding the same role merges, never revives.
        merged = self.store.save_job({
            "company": "Acme", "title": "Product Manager",
            "job_url": "https://boards.greenhouse.io/acme/jobs/1",
            "status": "pending", "workflow_stage": "awaiting_approval"})
        self.assertEqual(int(merged), job_id)
        self.assertEqual(self.store.get_job(job_id)["status"],
                         "discarded")

    def test_automatic_approval_needs_toggle_and_proof(self):
        job_id = self.make_job()
        audit = {"parameter_match": PROOF, "message": "auto approved"}
        with self.assertRaises(PermissionError):
            self.store.approve_job_automatic(job_id, audit)
        settings = self.store.get_automatic_applications()
        self.store.set_automatic_applications(
            {**settings, "enabled": True, "enabled_by": "user"})
        with self.assertRaises(PermissionError):
            self.store.approve_job_automatic(
                job_id, {"parameter_match": [
                    {"parameter": "fit", "passed": False}]})
        approved = self.store.approve_job_automatic(job_id, audit)
        self.assertEqual(approved["status"], "approved")
        events = self.store.list_events(10, job_id=job_id)
        kinds = [e["type"] for e in events]
        self.assertIn("automatic_application_approved", kinds)
        audit_event = next(
            e for e in events
            if e["type"] == "automatic_application_approved")
        metadata = audit_event.get("metadata") or {}
        if isinstance(metadata, str):
            import json
            metadata = json.loads(metadata)
        self.assertEqual(metadata["parameter_match"], PROOF)

    def test_manual_approval_guard_unchanged_when_off(self):
        job_id = self.make_job()
        with self.assertRaises(PermissionError):
            self.store.set_job_status(job_id, "approved",
                                      decided_by="automation")
        ok = self.store.set_job_status(job_id, "approved",
                                       decided_by="user")
        self.assertEqual(ok["status"], "approved")

    def test_import_never_enables_toggle(self):
        job_id = self.make_job()
        self.store.discard_job(job_id, "captcha")
        bundle_path = str(Path(self.tmp.name) / "bundle.json")
        settings = self.store.get_automatic_applications()
        self.store.set_automatic_applications(
            {**settings, "enabled": True, "enabled_by": "user"})
        self.store.export_json(bundle_path)
        other = Store(str(Path(self.tmp.name) / "other.db"))
        try:
            other.import_json(bundle_path)
            self.assertFalse(
                other.get_automatic_applications()["enabled"])
            jobs = other.list_jobs()
            self.assertEqual(jobs[0]["status"], "discarded")
            self.assertEqual(jobs[0]["discard_reason"], "captcha")
        finally:
            other.close()

    def test_old_database_rebuild_widens_status_check(self):
        path = str(Path(self.tmp.name) / "old.db")
        conn = sqlite3.connect(path)
        conn.executescript("""
        CREATE TABLE schema_migrations (
            version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);
        INSERT INTO schema_migrations VALUES (1, 'x'), (2, 'x'),
            (3, 'x');
        CREATE TABLE jobs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company TEXT, title TEXT, canonical_url TEXT UNIQUE,
            ring TEXT NOT NULL DEFAULT 'unknown'
                CHECK (ring IN ('ring1','ring2','ring3','unknown',
                                'stale')),
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending','approved','skipped',
                                  'filtered','applied')),
            workflow_stage TEXT, decided_by TEXT
                CHECK (decided_by IS NULL OR decided_by IN
                       ('user','automation')),
            decided_at TEXT, yc_badge INTEGER NOT NULL DEFAULT 0,
            funded_badge INTEGER NOT NULL DEFAULT 0,
            promoted_from_manual INTEGER NOT NULL DEFAULT 0,
            whitelist_match TEXT, blacklist_match TEXT,
            funding_evidence TEXT, submission_outcome TEXT,
            blocked_reason TEXT, latest_word TEXT,
            latest_word_date TEXT,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL, message TEXT NOT NULL,
            job_id INTEGER, metadata TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL);
        INSERT INTO jobs(company, title, status, created_at,
                         updated_at)
            VALUES ('Acme', 'PM', 'approved', 'x', 'x');
        """)
        conn.commit()
        conn.close()
        store = Store(path)
        try:
            self.assertGreaterEqual(store.init_db(), 13)
            self.assertGreaterEqual(store.init_db(), 13)
            gone = store.discard_job(1, "human verification")
            self.assertEqual(gone["status"], "discarded")
            self.assertEqual(gone["company"], "Acme")
        finally:
            store.close()


if __name__ == "__main__":
    unittest.main()
