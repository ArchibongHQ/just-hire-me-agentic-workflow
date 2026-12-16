"""Closed roles show a Closed chip with evidence, no approve button."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "state"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_state import Store  # noqa: E402
from server import App  # noqa: E402


class ClosedChipTest(unittest.TestCase):
    def test_job_card_closed_chip(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "ui.db"))
            app = App(store, user_token="test-token")
            html = app.job_card(None, {
                "id": 7, "title": "Product Manager", "company": "Acme",
                "location": "Remote", "status": "pending",
                "workflow_stage": "awaiting_approval", "ring": "ring1",
                "closed_at": "2026-12-16T00:00:00Z",
                "closed_evidence": "positive evidence: HTTP 404"},
                actions=False)
            self.assertIn("Closed", html)
            self.assertIn("HTTP 404", html)
            self.assertNotIn("/jobs/7/approve", html)
            store.close()


if __name__ == "__main__":
    unittest.main()
