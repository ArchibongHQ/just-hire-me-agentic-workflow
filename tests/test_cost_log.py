"""Cost log plus weekly digest line (proposal Item 9).

Every run can log tokens and cost. Estimates are labelled estimates,
never presented as billed fact. The weekly line sums the last 7 days.
"""
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "state"))

from tools.cost_log import record_cost, weekly_cost_line
from jaw_state.store import Store


class CostLogTest(unittest.TestCase):
    def test_record_and_weekly_line_labelled_estimate(self):
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            now = datetime(2026, 12, 13, tzinfo=timezone.utc)
            record_cost(store, run="hunt", tokens=12000, cost_cents=9,
                        estimated=True, at=now - timedelta(days=1))
            record_cost(store, run="packet", tokens=30000, cost_cents=21,
                        estimated=True, at=now - timedelta(days=2))
            record_cost(store, run="old", tokens=99999, cost_cents=500,
                        estimated=False, at=now - timedelta(days=30))
            line = weekly_cost_line(store, now=now)
            self.assertIn("42,000", line)
            self.assertIn("$0.30", line)
            self.assertIn("estimate", line.lower())
            self.assertNotIn("500", line)
            store.close()

    def test_no_costs_no_line(self):
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            self.assertEqual(weekly_cost_line(store), "")
            store.close()

    def test_digest_carries_cost_line(self):
        from jaw_platform.digest import build_digest
        digest = build_digest(
            [], cost_line="This week: 42,000 tokens, about $0.30 "
                          "(estimate, not a bill).")
        self.assertIn("estimate", digest["text"].lower())


if __name__ == "__main__":
    unittest.main()
