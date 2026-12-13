"""YC badge only when verified in directory (proposal Item 20)."""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from discovery.yc import yc_badge

DIRECTORY = [{"name": "Acme AI", "slug": "acme-ai", "batch": "W24"},
             {"name": "Beta", "slug": "beta", "batch": "S23"}]


class YcBadgeTest(unittest.TestCase):
    def test_verified_company_gets_badge_with_source(self):
        badge = yc_badge("Acme AI", DIRECTORY,
                         fetched_at="2026-12-13")
        self.assertEqual(badge["label"], "YC W24")
        self.assertIn("ycombinator.com/companies/acme-ai",
                      badge["source_url"])
        self.assertEqual(badge["verified_at"], "2026-12-13")

    def test_unverified_no_badge(self):
        self.assertIsNone(yc_badge("Gamma", DIRECTORY))
        self.assertIsNone(yc_badge("Acme", DIRECTORY))  # partial no
        self.assertIsNone(yc_badge("", DIRECTORY))
        self.assertIsNone(yc_badge("Acme AI", []))


if __name__ == "__main__":
    unittest.main()
