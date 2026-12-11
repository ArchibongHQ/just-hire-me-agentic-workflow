"""Aggregate merge/dedupe/rank/table tests. No network.

Run from the package root:
    python3 -m unittest discover -s providers/tests -v
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from providers import aggregate as agg  # noqa: E402

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
PROFILE = ["Senior Product Manager"]


def row(title="Senior Product Manager", company="Acme Health",
        location="Lagos, Nigeria", remote=False, salary_min=None,
        salary_max=None, salary_currency=None,
        date_posted="2026-12-10", apply_url=None, source_url=None,
        provider="hirebase", tier="hirebase_direct", is_recruiter=False):
    return {
        "title": title, "company": company, "location": location,
        "remote": remote, "salary_min": salary_min,
        "salary_max": salary_max, "salary_currency": salary_currency,
        "date_posted": date_posted, "apply_url": apply_url,
        "source_url": source_url, "provider": provider, "tier": tier,
        "is_recruiter": is_recruiter,
    }


class DedupeTests(unittest.TestCase):
    def test_keeps_salary_and_employer_link_row(self):
        feed_row = row(provider="remoteok", tier="free_feeds",
                       apply_url="https://remoteok.com/l/1",
                       source_url="https://remoteok.com/jobs/1")
        primary = row(salary_min=90000, salary_max=120000,
                      salary_currency="USD",
                      apply_url="https://boards.greenhouse.io/acme/1")
        merged = agg.merge_rows([feed_row], [primary])
        self.assertEqual(len(merged), 1)
        self.assertIs(merged[0], primary)

    def test_winner_filled_from_loser(self):
        winner = row(salary_min=90000, salary_max=120000,
                     salary_currency="USD", location=None,
                     date_posted=None)
        loser = row(provider="himalayas", tier="free_feeds",
                    location="Remote", date_posted="2026-12-09",
                    apply_url="https://himalayas.app/apply/1")
        merged = agg.merge_rows([loser, winner])
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["location"], "Remote")
        self.assertEqual(merged[0]["date_posted"], "2026-12-09")
        self.assertEqual(merged[0]["salary_max"], 120000)

    def test_company_suffix_and_title_punctuation_normalised(self):
        a = row(company="Acme Health, Inc.", title="Senior Product "
                "Manager (Remote)")
        b = row(company="Acme Health", provider="remoteok",
                tier="free_feeds")
        self.assertEqual(len(agg.merge_rows([a, b])), 1)

    def test_distinct_roles_kept(self):
        rows = [row(), row(title="Product Manager"),
                row(company="Beta Bank")]
        self.assertEqual(len(agg.merge_rows(rows)), 3)


class RecruiterTests(unittest.TestCase):
    def test_flag_agency_name_and_known_agency(self):
        self.assertTrue(agg.is_recruiter_row(row(is_recruiter=True)))
        self.assertTrue(agg.is_recruiter_row(
            row(company="BrightPath Staffing Solutions")))
        self.assertTrue(agg.is_recruiter_row(row(company="Robert Half")))
        self.assertTrue(agg.is_recruiter_row(
            row(company="Confidential")))

    def test_agency_title_phrase(self):
        self.assertTrue(agg.is_recruiter_row(
            row(title="Product Manager for our client")))

    def test_internal_recruiting_role_kept(self):
        self.assertFalse(agg.is_recruiter_row(
            row(title="Senior Recruiter", company="Acme Health")))
        self.assertFalse(agg.is_recruiter_row(
            row(title="Talent Acquisition Lead")))


class WordOnlyTests(unittest.TestCase):
    def test_word_only_matches_skipped(self):
        self.assertTrue(agg.is_word_only_match(
            row(title="Project Manager"), PROFILE))
        self.assertTrue(agg.is_word_only_match(
            row(title="Product Designer"), PROFILE))
        self.assertTrue(agg.is_word_only_match(
            row(title="Sales Director"), PROFILE))

    def test_strong_and_partial_matches_kept(self):
        self.assertFalse(agg.is_word_only_match(row(), PROFILE))
        self.assertFalse(agg.is_word_only_match(
            row(title="Product Manager"), PROFILE))
        self.assertEqual(agg.title_match_strength(
            "Senior Product Manager", PROFILE), 2)
        self.assertEqual(agg.title_match_strength(
            "Product Manager, Growth", ["Product Manager Growth"]), 2)

    def test_abbreviation_expands(self):
        self.assertFalse(agg.is_word_only_match(
            row(title="Senior PM"), ["Product Manager"]))


class AggregatePipelineTests(unittest.TestCase):
    def test_merge_skip_recruiters_and_word_only(self):
        lane_a = [row(salary_min=90000, salary_max=120000,
                      salary_currency="USD",
                      apply_url="https://acme.example/apply"),
                  row(company="Staffing Co", title="Product Manager"),
                  row(company="Beta Bank", title="Project Manager")]
        lane_b = [row(provider="remoteok", tier="free_feeds"),
                  row(company="Gamma", title="Product Manager")]
        result = agg.aggregate(lane_a, lane_b, query_titles=PROFILE)
        self.assertEqual({r["company"] for r in result},
                         {"Acme Health", "Gamma"})


class RankTests(unittest.TestCase):
    def test_fit_order_title_salary_recency(self):
        strong = row(salary_min=90000, salary_max=120000,
                     salary_currency="USD",
                     apply_url="https://acme.example/apply")
        plain = row(company="Beta Bank", date_posted="2026-11-20")
        junior = row(company="Gamma", title="Junior Product Manager")
        ranked = agg.rank_rows([junior, plain, strong], PROFILE, now=NOW)
        self.assertIs(ranked[0], strong)
        self.assertIs(ranked[-1], junior)

    def test_city_normalisation(self):
        self.assertEqual(agg.normalize_city("Bangalore"), "Bengaluru")
        self.assertEqual(agg.normalize_city("Mexico City"),
                         "Ciudad de México")
        self.assertEqual(
            agg.normalize_location("Bangalore, Karnataka, India"),
            "Bengaluru, Karnataka, India")


class TableTests(unittest.TestCase):
    def _rows(self, count):
        return [row(company=f"Company {i}",
                    salary_min=80000 + i * 1000,
                    salary_max=100000 + i * 1000,
                    salary_currency="USD",
                    apply_url=f"https://example.com/{i}")
                for i in range(count)]

    def test_top10_table_shape_and_say_if_fewer(self):
        result = agg.top10_strong_fits(self._rows(3), PROFILE, now=NOW)
        self.assertEqual(result["count"], 3)
        self.assertTrue(result["fewer_than_requested"])
        self.assertIn("Only 3 strong fits", result["note"])
        first = result["rows"][0]
        for key in ("company", "role", "location", "salary", "date",
                    "link", "why_fit"):
            self.assertIn(key, first)
        self.assertIn("USD", first["salary"])
        self.assertTrue(first["why_fit"].endswith("."))
        self.assertNotIn("\n", first["why_fit"])

    def test_top10_full_table_no_flag(self):
        result = agg.top10_strong_fits(self._rows(12), PROFILE, now=NOW)
        self.assertEqual(result["count"], 10)
        self.assertFalse(result["fewer_than_requested"])
        self.assertEqual(result["note"], "")

    def test_top10_never_pads_with_word_only(self):
        rows = self._rows(2) + [
            row(company="Weak Co", title="Project Manager")]
        result = agg.top10_strong_fits(rows, PROFILE, now=NOW)
        self.assertEqual(result["count"], 2)

    def test_best_paying_sorted_salary_only(self):
        rows = self._rows(3) + [row(company="No Salary Co")]
        result = agg.best_paying(rows, profile_titles=PROFILE, now=NOW)
        self.assertEqual(result["count"], 3)
        salaries = [r["salary"] for r in result["rows"]]
        self.assertIn("102,000", salaries[0])
        self.assertTrue(result["fewer_than_requested"])
        self.assertFalse(result["mixed_currency"])

    def test_best_paying_mixed_currency_flagged(self):
        rows = [row(salary_max=120000, salary_currency="USD"),
                row(company="Beta Bank", salary_max=9000000,
                    salary_currency="NGN")]
        result = agg.best_paying(rows, now=NOW)
        self.assertTrue(result["mixed_currency"])
        self.assertEqual(result["currencies"], ["NGN", "USD"])

    def test_table_row_remote_and_missing_fields(self):
        table = agg.table_row(
            row(location="Bangalore, India", remote=True,
                date_posted=None), PROFILE, now=NOW)
        self.assertIn("Bengaluru", table["location"])
        self.assertIn("Remote", table["location"])
        self.assertEqual(table["salary"], "Not stated")
        self.assertEqual(table["date"], "Not stated")


if __name__ == "__main__":
    unittest.main()
