"""Interview packs sourced and dated; zero budget (Items 28, budget)."""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from pipeline.interview import generate_interview_pack
from discovery.budget import BudgetGuard, BudgetExceeded


class InterviewTest(unittest.TestCase):
    def test_sources_and_date_in_pack(self):
        result = generate_interview_pack(
            {"title": "PM", "company": "Acme"},
            sources=[{"label": "Job posting",
                      "url": "https://example.com/job",
                      "date": "2026-12-13"}],
            prepared_at="2026-12-13")
        self.assertIn("2026-12-13", result["markdown"])
        self.assertIn("example.com/job", result["markdown"])
        self.assertEqual(result["pack"]["prepared_at"], "2026-12-13")


class BudgetTest(unittest.TestCase):
    def test_zero_budget_blocks_paid(self):
        guard = BudgetGuard()
        with self.assertRaises(BudgetExceeded):
            guard.require(1)


if __name__ == "__main__":
    unittest.main()
