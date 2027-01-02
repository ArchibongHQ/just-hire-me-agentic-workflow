"""Free-feed adapter tests over fixtures. No network: fake transport.

Run from the package root:
    python3 -m unittest discover -s providers/tests -v
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from providers.adapters import free_feeds  # noqa: E402
from providers.adapters.free_feeds import (  # noqa: E402
    ArbeitnowAdapter, FreeFeedsAdapter, HimalayasAdapter, JobQuery,
    RemoteOKAdapter, parse_arbeitnow, parse_himalayas, parse_remoteok,
    title_matches)

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
QUERY = JobQuery(titles=["Product Manager"], remote=True, days=30,
                 limit=30)

HIMALAYAS_FIXTURE = {"jobs": [
    {"title": "Senior Product Manager", "companyName": "Acme Health",
     "minSalary": 100000, "maxSalary": 140000, "currency": "USD",
     "salaryPeriod": "yearly",
     "locationRestrictions": ["Nigeria", "Kenya"],
     "pubDate": 1765276800,  # 2025-12-09 UTC; age-filtered in search
     "applicationLink": "https://himalayas.app/apply/acme-pm",
     "guid": "https://himalayas.app/jobs/acme-pm"},
    {"title": "Product Manager", "companyName": "Fresh Co",
     "salary": {"min": 9000, "max": 11000, "currency": "EUR",
                "period": "monthly"},
     "publishedAt": "2026-12-10T08:00:00Z",
     "applicationLink": "https://himalayas.app/apply/fresh-pm"},
    {"title": "Product Designer", "companyName": "Design Co",
     "publishedAt": "2026-12-10", "applicationLink": "https://x/1"},
]}

REMOTEOK_FIXTURE = [
    {"legal": "Link back to Remote OK and name it as the source."},
    {"position": "Product Manager", "company": "Remote Co",
     "location": "Worldwide", "salary_min": 80000,
     "salary_max": 110000, "date": "2026-12-09T00:00:00+00:00",
     "apply_url": "https://remoteok.com/l/123",
     "url": "https://remoteok.com/remote-jobs/123"},
    {"position": "Project Manager", "company": "Other Co",
     "salary_min": 0, "salary_max": 0, "date": "2026-12-09",
     "url": "https://remoteok.com/remote-jobs/124"},
]

ARBEITNOW_FIXTURE = {"data": [
    {"slug": "pm-acme", "company_name": "Acme GmbH",
     "title": "Product Manager (m/f/d)", "remote": True,
     "url": "https://www.arbeitnow.com/jobs/pm-acme",
     "location": "Berlin", "created_at": 1796860800},  # 2026-12-10 UTC
    {"slug": "pm-fresh", "company_name": "Fresh GmbH",
     "title": "Product Manager", "remote": False,
     "url": "https://www.arbeitnow.com/jobs/pm-fresh",
     "location": "Munich", "created_at": "2026-12-10"},
]}


class FakeTransport:
    """Serves one fixture per feed, routed by URL."""

    def __init__(self, fail=()):
        self.calls = []
        self.fail = fail

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if "himalayas" in url:
            if "himalayas" in self.fail:
                raise free_feeds.FreeFeedError("himalayas down")
            return HIMALAYAS_FIXTURE
        if "remoteok" in url:
            return REMOTEOK_FIXTURE
        if "arbeitnow" in url:
            return ARBEITNOW_FIXTURE
        raise AssertionError(f"unexpected url {url}")


class TitleMatchTests(unittest.TestCase):
    def test_word_only_is_not_a_match(self):
        self.assertTrue(title_matches("Senior Product Manager",
                                      ["Product Manager"]))
        self.assertFalse(title_matches("Project Manager",
                                       ["Product Manager"]))
        self.assertFalse(title_matches("Product Designer",
                                       ["Product Manager"]))

    def test_no_titles_means_no_filter(self):
        self.assertTrue(title_matches("Anything", []))


class ParseTests(unittest.TestCase):
    def test_himalayas_salary_apply_and_attribution_fields(self):
        rows = parse_himalayas(HIMALAYAS_FIXTURE)
        self.assertEqual(len(rows), 3)
        first = rows[0]
        self.assertEqual(first.company, "Acme Health")
        self.assertEqual(first.salary_min, 100000)
        self.assertEqual(first.salary_currency, "USD")
        self.assertEqual(first.apply_url,
                         "https://himalayas.app/apply/acme-pm")
        self.assertEqual(first.source_url,
                         "https://himalayas.app/jobs/acme-pm")
        self.assertIn("Nigeria", first.location)
        self.assertTrue(first.remote)
        self.assertEqual(first.provider, "himalayas")
        self.assertEqual(first.tier, "free_feeds")
        # Nested monthly salary keeps its period, never annualised.
        self.assertIsNone(rows[1].salary_min)
        self.assertEqual(rows[1].salary_period, "month")
        self.assertEqual(rows[1].salary_period_min, 9000)
        self.assertEqual(rows[1].salary_currency, "EUR")
        self.assertEqual(rows[1].date_posted, "2026-12-10")

    def test_remoteok_skips_legal_notice_and_zero_salary(self):
        rows = parse_remoteok(REMOTEOK_FIXTURE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].salary_max, 110000)
        self.assertEqual(rows[0].salary_currency, "USD")
        self.assertEqual(rows[0].apply_url, "https://remoteok.com/l/123")
        self.assertIsNone(rows[1].salary_min)
        self.assertIsNone(rows[1].salary_currency)

    def test_arbeitnow_apply_redirect_and_no_salary(self):
        rows = parse_arbeitnow(ARBEITNOW_FIXTURE)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].source_url,
                         "https://www.arbeitnow.com/jobs/pm-acme")
        self.assertEqual(rows[0].apply_url,
                         "https://www.arbeitnow.com/jobs/pm-acme/apply")
        self.assertIsNone(rows[0].salary_min)
        self.assertTrue(rows[0].remote)
        self.assertFalse(rows[1].remote)


class AdapterTests(unittest.TestCase):
    def test_himalayas_search_filters_title_and_age(self):
        adapter = HimalayasAdapter(transport=FakeTransport())
        rows = adapter.search(QUERY, now=NOW)
        # Stale Acme row and word-only Designer row are filtered.
        self.assertEqual([r.company for r in rows], ["Fresh Co"])

    def test_remoteok_search_filters_word_only(self):
        adapter = RemoteOKAdapter(transport=FakeTransport())
        rows = adapter.search(QUERY, now=NOW)
        self.assertEqual([r.company for r in rows], ["Remote Co"])

    def test_arbeitnow_remote_filter(self):
        adapter = ArbeitnowAdapter(transport=FakeTransport())
        rows = adapter.search(
            JobQuery(titles=["Product Manager"], remote=True,
                     days=30, limit=30), now=NOW)
        self.assertEqual([r.company for r in rows], ["Acme GmbH"])

    def test_combined_lane_and_attribution(self):
        transport = FakeTransport()
        adapter = FreeFeedsAdapter(transport=transport)
        self.assertTrue(adapter.is_connected())  # keyless
        rows = adapter.search(QUERY, now=NOW)
        self.assertEqual({r.provider for r in rows},
                         {"himalayas", "remoteok", "arbeitnow"})
        self.assertEqual(adapter.last_errors, {})
        for provider in ("himalayas", "remoteok", "arbeitnow"):
            self.assertIn("terms", free_feeds.ATTRIBUTION[provider])
            self.assertIn(provider, adapter.attribution)

    def test_one_feed_down_does_not_sink_lane(self):
        adapter = FreeFeedsAdapter(
            transport=FakeTransport(fail=("himalayas",)))
        rows = adapter.search(QUERY, now=NOW)
        self.assertEqual({r.provider for r in rows},
                         {"remoteok", "arbeitnow"})
        self.assertIn("himalayas", adapter.last_errors)

    def test_urls(self):
        self.assertIn("q=Product+Manager",
                      free_feeds.build_himalayas_url(QUERY))
        self.assertEqual(free_feeds.build_remoteok_url(QUERY),
                         "https://remoteok.com/api")
        self.assertIn("page=1", free_feeds.build_arbeitnow_url(QUERY))


if __name__ == "__main__":
    unittest.main()
