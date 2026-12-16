"""A closed role cannot be approved through any store path."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jaw_state import Store  # noqa: E402


class ClosedApprovalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "t.db"))
        self.store.seed_defaults()
        self.job_id = int(self.store.save_job({
            "company": "Acme", "title": "PM", "status": "pending",
            "workflow_stage": "awaiting_approval",
            "job_url": "https://acme.example/jobs/1",
            "apply_url": "https://acme.example/jobs/1/apply",
            "eligibility": "worldwide"}))
        self.store.update_job(
            self.job_id, closed_at="2026-12-16T00:00:00Z",
            closed_evidence="positive evidence: HTTP 404")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_user_approval_refused_and_status_unchanged(self):
        with self.assertRaises(PermissionError):
            self.store.set_job_status(self.job_id, "approved", "user")
        self.assertEqual(self.store.get_job(self.job_id)["status"],
                         "pending")

    def test_update_job_approval_refused(self):
        with self.assertRaises(PermissionError):
            self.store.update_job(self.job_id, status="approved",
                                  decided_by="user")
        self.assertEqual(self.store.get_job(self.job_id)["status"],
                         "pending")

    def test_automatic_approval_refused(self):
        self.store.set_setting("automatic_applications",
                               {"enabled": True})
        with self.assertRaises(PermissionError):
            self.store.approve_job_automatic(
                self.job_id,
                {"parameter_match": [{"name": "fit", "passed": True}]})
        self.assertEqual(self.store.get_job(self.job_id)["status"],
                         "pending")

    def test_save_merge_approval_refused(self):
        with self.assertRaises(PermissionError):
            self.store.save_job({
                "id": self.job_id, "company": "Acme", "title": "PM",
                "status": "approved", "decided_by": "user",
                "job_url": "https://acme.example/jobs/1"})
        self.assertEqual(self.store.get_job(self.job_id)["status"],
                         "pending")

    def test_new_closed_approved_role_refused(self):
        with self.assertRaises(PermissionError):
            self.store.save_job({
                "company": "Beta", "title": "PM", "status": "approved",
                "decided_by": "user",
                "closed_at": "2026-12-16T00:00:00Z",
                "job_url": "https://beta.example/jobs/1"})

    def test_reopen_then_approve_works(self):
        self.store.update_job(self.job_id, closed_at=None,
                              closed_evidence=None, missed_sweeps=0)
        row = self.store.set_job_status(self.job_id, "approved", "user")
        self.assertEqual(row["status"], "approved")


if __name__ == "__main__":
    unittest.main()
