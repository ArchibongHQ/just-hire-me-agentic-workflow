"""YC no-date exception evidence persists on the job row."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jaw_state import Store  # noqa: E402

EVIDENCE = {
    "applied": True,
    "label": "YC no-date exception",
    "source": "yc_work_at_a_startup",
    "title": "Senior Product Manager",
    "preferred_title": "Product Manager",
    "posting_date": None,
    "ring": "unknown",
    "duplicate_guard": "company+title+location and URL",
}


class YcExceptionStoreTest(unittest.TestCase):
    def test_evidence_round_trips_and_defaults_empty(self):
        store = Store(":memory:")
        job_id = store.save_job({
            "title": "Senior Product Manager", "company": "Acme",
            "location": "Remote", "source": "yc_work_at_a_startup",
            "url": "https://www.workatastartup.com/jobs/11",
            "ring": "unknown", "status": "pending",
            "workflow_stage": "awaiting_approval",
            "yc_no_date_exception": EVIDENCE})
        self.assertEqual(store.get_job(int(job_id))[
            "yc_no_date_exception"], EVIDENCE)
        other_id = store.save_job({
            "title": "Designer", "company": "Beta",
            "url": "https://example.com/jobs/2", "ring": "ring1",
            "status": "pending"})
        self.assertEqual(store.get_job(int(other_id))[
            "yc_no_date_exception"], {})


if __name__ == "__main__":
    unittest.main()
