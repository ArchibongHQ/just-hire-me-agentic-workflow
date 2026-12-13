"""Visa checklist and negotiation one-pager (Items 23, 24)."""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from pipeline.visa_checklist import visa_checklist
from pipeline.negotiation import negotiation_one_pager


class VisaTest(unittest.TestCase):
    def test_locations_status_only_no_copies(self):
        items = visa_checklist({
            "passport": {"status": "ready", "location": "desk drawer"},
            "degree": {"status": "missing"},
        })
        by_name = {i["document"]: i for i in items}
        self.assertEqual(by_name["passport"]["status"], "ready")
        self.assertEqual(by_name["passport"]["location"], "desk drawer")
        self.assertEqual(by_name["degree"]["status"], "missing")
        for item in items:
            self.assertNotIn("content", item)
            self.assertNotIn("data", item)
        self.assertIn("transcript", by_name)
        self.assertIn("police_report", by_name)


class NegotiationTest(unittest.TestCase):
    def test_one_pager_sources_shown(self):
        page = negotiation_one_pager(
            offer={"company": "Acme", "base": 150000,
                   "currency": "USD"},
            benchmark={"floor": 165000, "target": 190000,
                       "stretch": 220000, "source": "benchmark table"},
            corpus={"median": 185000, "n": 42,
                    "source": "own corpus"})
        self.assertIn("165000", page)
        self.assertIn("190000", page)
        self.assertIn("benchmark table", page)
        self.assertIn("own corpus", page)
        self.assertIn("walk-away", page.lower())
        self.assertIn("tradeable", page.lower())


if __name__ == "__main__":
    unittest.main()
