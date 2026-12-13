"""Adzuna key-gated, Nigeria verified unsupported (Item 16)."""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from providers.adapters.adzuna import (AdzunaAdapter, AdzunaError,
                                       SUPPORTED_COUNTRIES,
                                       parse_adzuna_jobs)


class AdzunaTest(unittest.TestCase):
    def test_nigeria_not_supported_live_verified(self):
        self.assertNotIn("ng", SUPPORTED_COUNTRIES)
        self.assertIn("za", SUPPORTED_COUNTRIES)
        adapter = AdzunaAdapter(env={"ADZUNA_APP_ID": "x",
                                     "ADZUNA_APP_KEY": "y"})
        with self.assertRaises(AdzunaError) as ctx:
            adapter.search(country="ng")
        self.assertIn("Nigeria", str(ctx.exception))

    def test_no_key_no_call(self):
        adapter = AdzunaAdapter(env={})
        self.assertFalse(adapter.is_connected())
        with self.assertRaises(AdzunaError):
            adapter.search(country="gb")

    def test_parse_attribution_and_predicted_label(self):
        rows = parse_adzuna_jobs({"results": [{
            "id": "1", "title": "Product Manager",
            "company": {"display_name": "Acme"},
            "location": {"display_name": "London"},
            "redirect_url": "https://adzuna.co.uk/jobs/1",
            "created": "2026-12-13T08:00:00Z",
            "salary_min": 80000, "salary_max": 100000,
            "salary_is_predicted": "1"}]})
        self.assertIn("Adzuna", rows[0].raw["attribution"])
        self.assertIn("predicted", rows[0].raw["salary_label"])


if __name__ == "__main__":
    unittest.main()
