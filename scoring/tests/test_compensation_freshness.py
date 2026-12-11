"""Compensation parsing/screening and true-age freshness tests.

Run from the package root or this directory:
    python3 -m unittest discover -s scoring/tests
    cd scoring/tests && python3 -m unittest discover
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scoring import (freshness_score, parse_compensation, ring_for_age,
                     screen_pay, true_age)

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


class ParseCompensationTests(unittest.TestCase):
    def test_k_range_annual(self):
        pay = parse_compensation("$120k-$150k per year")
        self.assertTrue(pay["parsed"])
        self.assertEqual((pay["annual_min"], pay["annual_max"]),
                         (120000, 150000))
        self.assertEqual(pay["currency"], "USD")
        self.assertEqual(pay["confidence"], "high")

    def test_hourly_annualised(self):
        pay = parse_compensation("USD 50/hr")
        self.assertEqual(pay["period"], "hour")
        self.assertEqual(pay["annual_min"], 50 * 2080)

    def test_monthly_code_and_decimal_k(self):
        pay = parse_compensation("EUR 3.5k per month")
        self.assertEqual(pay["annual_min"], 42000)
        self.assertEqual(pay["currency"], "EUR")

    def test_trailing_currency_and_inverted_range(self):
        pay = parse_compensation("120,000 - 90,000 USD")
        self.assertEqual(pay["currency"], "USD")
        self.assertEqual((pay["min"], pay["max"]), (90000, 120000))
        self.assertIn("inverted_range", pay["flags"])

    def test_symbol_only_assumes_annual_openly(self):
        pay = parse_compensation("£45k")
        self.assertEqual(pay["currency"], "GBP")
        self.assertIn("period_assumed_annual", pay["flags"])

    def test_vague_and_unpaid_not_invented(self):
        self.assertFalse(parse_compensation("competitive salary")["parsed"])
        unpaid = parse_compensation("unpaid internship, equity only")
        self.assertFalse(unpaid["parsed"])
        self.assertIn("unpaid", unpaid["flags"])
        self.assertIn("equity_only", unpaid["flags"])

    def test_bond_flag(self):
        pay = parse_compensation("$60k plus a training bond of $5k")
        self.assertIn("bond_or_fee", pay["flags"])

    def test_experience_years_are_not_pay(self):
        self.assertFalse(parse_compensation("5 years experience")["parsed"])


class ScreenPayTests(unittest.TestCase):
    CONFIG = {"USD": {"floor": 100000, "target": 130000}}

    def test_below_floor_meets_floor_meets_target(self):
        self.assertEqual(screen_pay(parse_compensation("$80k-$90k"),
                                    self.CONFIG)["verdict"], "below_floor")
        self.assertEqual(screen_pay(parse_compensation("$90k-$120k"),
                                    self.CONFIG)["verdict"], "meets_floor")
        self.assertEqual(screen_pay(parse_compensation("$140k-$170k"),
                                    self.CONFIG)["verdict"], "meets_target")

    def test_monthly_floor_config_annualised(self):
        config = {"EUR": {"floor": 3000, "target": 4000, "period": "month"}}
        screen = screen_pay(parse_compensation("EUR 3.5k per month"), config)
        self.assertEqual(screen["verdict"], "meets_floor")
        self.assertEqual(screen["floor"], 36000)

    def test_currency_mismatch_is_manual_not_converted(self):
        screen = screen_pay(parse_compensation("£90k"), self.CONFIG)
        self.assertEqual(screen["verdict"], "currency_mismatch")

    def test_unknown_pay_and_unpaid(self):
        self.assertEqual(screen_pay(parse_compensation("competitive"),
                                    self.CONFIG)["verdict"], "unknown_pay")
        self.assertEqual(screen_pay(parse_compensation("unpaid role"),
                                    self.CONFIG)["verdict"], "unpaid_or_bond")


class FreshnessTests(unittest.TestCase):
    def test_employer_date_high_confidence(self):
        age = true_age({"employer_posted_at": "2026-12-10",
                        "discovered_at": "2026-12-11"}, NOW)
        self.assertEqual(age["date_confidence"], "high")
        self.assertEqual(age["age_days"], 1.0)
        self.assertEqual(age["ring"], "ring2")
        self.assertFalse(age["age_is_lower_bound"])

    def test_discovery_only_is_lower_bound(self):
        age = true_age({"discovered_at": "2026-12-11"}, NOW)
        self.assertEqual(age["date_confidence"], "medium")
        self.assertTrue(age["age_is_lower_bound"])
        self.assertIn("age_from_discovery_date_only", age["flags"])

    def test_no_date_never_ring1(self):
        age = true_age({}, NOW)
        self.assertEqual(age["ring"], "unknown")
        self.assertIsNone(age["age_days"])
        self.assertIsNone(freshness_score(None))

    def test_unparseable_date_low_confidence(self):
        age = true_age({"employer_posted_at": "recently"}, NOW)
        self.assertEqual(age["date_confidence"], "low")
        self.assertEqual(age["ring"], "unknown")

    def test_long_gap_flagged_and_stale_ring(self):
        age = true_age({"employer_posted_at": "2026-10-01",
                        "discovered_at": "2026-12-10"}, NOW)
        self.assertEqual(age["ring"], "stale")
        self.assertIn("long_posting_to_discovery_gap", age["flags"])

    def test_ring_boundaries_match_state_store(self):
        from datetime import timedelta
        self.assertEqual(ring_for_age(timedelta(hours=23)), "ring1")
        self.assertEqual(ring_for_age(timedelta(days=7, hours=23)), "ring2")
        self.assertEqual(ring_for_age(timedelta(days=30, hours=23)), "ring3")
        self.assertEqual(ring_for_age(timedelta(days=31)), "stale")

    def test_freshness_decays_and_discounts_confidence(self):
        self.assertGreater(freshness_score(1), freshness_score(20))
        self.assertLess(freshness_score(5, "medium"),
                        freshness_score(5, "high"))


if __name__ == "__main__":
    unittest.main()
