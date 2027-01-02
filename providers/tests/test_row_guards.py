"""Tests for shared provider row guards.

Purpose: prove pay period honesty, row admission, page guards, local
filtering, and keyless-lane habits extracted as general product rules.
"""

import unittest

from providers.adapters.free_feeds import parse_himalayas
from providers.base import JobRow
from providers.row_guards import (
    UnsupportedCountry,
    admit_rows,
    collect_pages,
    keyless_headers,
    local_filter,
    require_supported_country,
    salary_fields,
)


class SalaryPeriodTests(unittest.TestCase):
    def test_hourly_pay_stays_hourly_not_yearly(self):
        fields = salary_fields(30, 40, "hourly")
        self.assertIsNone(fields["salary_min"])
        self.assertIsNone(fields["salary_max"])
        self.assertEqual(fields["salary_period"], "hour")
        self.assertEqual(fields["salary_period_min"], 30)
        self.assertEqual(fields["salary_period_max"], 40)

    def test_yearly_pay_fills_yearly_fields(self):
        fields = salary_fields(90000, 120000, "annual")
        self.assertEqual(fields["salary_min"], 90000)
        self.assertEqual(fields["salary_max"], 120000)
        self.assertEqual(fields["salary_period"], "year")

    def test_bad_salary_values_are_dropped_not_crashing(self):
        fields = salary_fields("lots", -5, "weekly")
        self.assertIsNone(fields["salary_period_min"])
        self.assertIsNone(fields["salary_period_max"])

    def test_himalayas_hourly_row_is_not_annualised(self):
        rows = parse_himalayas({"jobs": [{
            "title": "Product Manager", "companyName": "Acme",
            "minSalary": 30, "maxSalary": 40, "salaryPeriod": "hourly",
            "currency": "USD",
            "applicationLink": "https://example.com/apply",
            "guid": "https://example.com/job",
        }]})
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0].salary_min)
        self.assertEqual(rows[0].salary_period, "hour")
        self.assertEqual(rows[0].salary_period_min, 30)


class AdmissionTests(unittest.TestCase):
    def test_malformed_rows_skipped_good_rows_kept(self):
        rows = [
            {"title": "PM", "company": "Acme", "country": "NG",
             "source_url": "https://example.com/a"},
            {"title": "", "company": "Acme", "country": "NG",
             "source_url": "https://example.com/b"},
            {"title": "PM", "company": "", "country": "NG",
             "source_url": "https://example.com/c"},
            {"title": "PM", "company": "Beta", "country": "US",
             "source_url": "https://example.com/d"},
            {"title": "PM", "company": "Gamma", "country": "NG",
             "source_url": "http://example.com/e"},
            "not a row",
            None,
        ]
        kept = admit_rows(rows, country_code="NG")
        self.assertEqual([r["company"] for r in kept], ["Acme"])

    def test_jobrow_admission(self):
        rows = [JobRow(title="PM", company="Acme",
                       source_url="https://example.com/a"),
                JobRow(title="PM", company="Beta",
                       source_url="javascript:alert(1)")]
        kept = admit_rows(rows)
        self.assertEqual([r.company for r in kept], ["Acme"])


class PageGuardTests(unittest.TestCase):
    def test_repeating_marker_stops_and_labels_partial(self):
        pages = {None: ([1, 2], "p2"), "p2": ([3], "p2")}
        result = collect_pages(lambda marker: pages[marker], max_pages=5)
        self.assertEqual(result["rows"], [1, 2, 3])
        self.assertTrue(result["partial"])
        self.assertEqual(result["reason"], "repeating_page_marker")

    def test_page_cap_labels_partial_not_discarded(self):
        result = collect_pages(
            lambda marker: ([marker or 0], (marker or 0) + 1),
            max_pages=3)
        self.assertEqual(result["rows"], [0, 1, 2])
        self.assertTrue(result["partial"])
        self.assertEqual(result["reason"], "page_cap")

    def test_complete_sample_not_partial(self):
        result = collect_pages(lambda marker: ([1], None), max_pages=3)
        self.assertFalse(result["partial"])


class LocalFilterTests(unittest.TestCase):
    def test_city_substring_and_title_filter_locally(self):
        rows = [
            {"title": "Product Manager", "location": "Austin, TX"},
            {"title": "Product Manager", "location": "Denver, CO"},
            {"title": "Designer", "location": "Austin, TX"},
        ]
        kept = local_filter(rows, title="product manager", city="Aus")
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["location"], "Austin, TX")


class KeylessHabitTests(unittest.TestCase):
    def test_unsupported_country_makes_zero_network_calls(self):
        calls = []

        def fetch():
            calls.append(1)
            return []

        with self.assertRaises(UnsupportedCountry):
            require_supported_country("NG", {"US"}, fetch)
        self.assertEqual(calls, [])

    def test_supported_country_runs_fetch(self):
        self.assertEqual(
            require_supported_country("us", {"US"}, lambda: ["row"]),
            ["row"])

    def test_keyless_headers_carry_no_secret(self):
        headers = keyless_headers()
        lowered = {k.lower() for k in headers}
        self.assertNotIn("authorization", lowered)
        self.assertNotIn("x-api-key", lowered)


if __name__ == "__main__":
    unittest.main()
