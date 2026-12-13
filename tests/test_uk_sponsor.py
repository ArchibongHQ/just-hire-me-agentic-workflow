"""UK sponsor register matcher (proposal Item 18)."""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from discovery.uk_sponsor import parse_register, sponsor_match

CSV = """Organisation Name,Town/City,County,Type & Rating,Route
Acme Technologies Ltd,London,,Worker (A rating),Skilled Worker
Beta Health,London,,Worker (B rating),Skilled Worker
Gamma Care,Leeds,,Temporary Worker (A rating),Creative Worker
"""


class SponsorTest(unittest.TestCase):
    def test_exact_match_confidence_and_source_date(self):
        records = parse_register(CSV)
        match = sponsor_match("Acme Technologies", records,
                              register_date="2026-12-11")
        self.assertTrue(match["sponsor"])
        self.assertEqual(match["confidence"], "exact")
        self.assertEqual(match["source_date"], "2026-12-11")
        self.assertIn("gov.uk", match["source_url"])

    def test_b_rating_and_wrong_route_not_clean_sponsor(self):
        records = parse_register(CSV)
        beta = sponsor_match("Beta Health", records)
        self.assertEqual(beta["confidence"], "listed_b_rating")
        gamma = sponsor_match("Gamma Care", records)
        self.assertFalse(gamma["sponsor"])

    def test_absent_company_no_match(self):
        records = parse_register(CSV)
        match = sponsor_match("Delta Unknown", records)
        self.assertFalse(match["sponsor"])
        self.assertEqual(match["confidence"], "not_listed")


if __name__ == "__main__":
    unittest.main()
