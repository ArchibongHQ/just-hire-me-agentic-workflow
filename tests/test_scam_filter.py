"""Scam and MLM hard stop, quoted evidence (proposal Item 25)."""
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "state"))
from scoring.quality import quality_gate
from jaw_state.store import Store

BASE = {"title": "Product Manager", "company": "Acme",
        "apply_url": "https://example.com/job",
        "posted_at": "2026-12-13",
        "job_description": "Real role. " * 60}


class ScamTest(unittest.TestCase):
    def test_registration_fee_hard_stop_quoted(self):
        job = dict(BASE, job_description=BASE["job_description"]
                   + " Pay a registration fee of 5000 to start.")
        result = quality_gate(job)
        self.assertFalse(result["passed"])
        details = " ".join(r["detail"] for r in result["hard_reasons"])
        self.assertIn("registration fee", details.lower())

    def test_commission_only_hard_stop(self):
        job = dict(BASE, job_description=BASE["job_description"]
                   + " This is commission-only, no base salary.")
        self.assertFalse(quality_gate(job)["passed"])

    def test_user_override_labelled_not_silent(self):
        job = dict(BASE, job_description=BASE["job_description"]
                   + " Pay a registration fee to start.")
        result = quality_gate(job, profile={"scam_override": True})
        self.assertTrue(result["passed"])
        warnings = " ".join(r["detail"] for r in result["warnings"])
        self.assertIn("user override", warnings.lower())

    def test_blacklist_seeds(self):
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            blacklist = [b.lower() for b in store.get_blacklist()]
            for term in ("intern", "unpaid", "commission-only",
                         "sales representative"):
                self.assertIn(term, blacklist)
            store.close()


if __name__ == "__main__":
    unittest.main()
