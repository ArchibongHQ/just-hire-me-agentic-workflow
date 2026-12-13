"""Remotive, We Work Remotely, Jobicy (proposal Item 15).

Terms honoured: attribution on every row, Remotive 24h delay and
4 calls/day cap, Jobicy credit and 3h delay, WWR off by default
because its API terms conflict with aggregator use. Age labelled.
"""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))

from providers.adapters.free_feeds import (
    RemotiveAdapter, parse_jobicy, parse_remotive, parse_wwr_rss)


class RemotiveTest(unittest.TestCase):
    PAYLOAD = {"jobs": [{
        "id": 1, "url": "https://remotive.com/remote-jobs/product/1",
        "title": "Senior Product Manager", "company_name": "Acme",
        "publication_date": "2026-12-12T10:00:00",
        "candidate_required_location": "Worldwide",
        "salary": "$120k - $150k"}]}

    def test_parse_attribution_and_age_label(self):
        rows = parse_remotive(self.PAYLOAD)
        self.assertEqual(rows[0].provider, "remotive")
        self.assertIn("Remotive", rows[0].raw["attribution"])
        self.assertIn("24h", rows[0].raw["age_label"])
        self.assertEqual(rows[0].source_url, rows[0].apply_url)

    def test_daily_cap_four_calls(self):
        calls = []
        adapter = RemotiveAdapter(
            transport=lambda *a: calls.append(1) or self.PAYLOAD)
        for _ in range(4):
            adapter.search()
        with self.assertRaises(Exception):
            adapter.search()
        self.assertEqual(len(calls), 4)


class JobicyTest(unittest.TestCase):
    def test_parse_credit_and_age_label(self):
        rows = parse_jobicy({"jobs": [{
            "id": 2, "url": "https://jobicy.com/jobs/2",
            "jobTitle": "Product Manager", "companyName": "Beta",
            "pubDate": "2026-12-13T09:00:00+00:00",
            "jobGeo": "EMEA", "salaryMin": 90000,
            "salaryMax": 110000, "salaryCurrency": "USD",
            "salaryPeriod": "yearly"}]})
        self.assertIn("Jobicy", rows[0].raw["attribution"])
        self.assertIn("3h", rows[0].raw["age_label"])
        self.assertEqual(rows[0].salary_min, 90000)


class WwrTest(unittest.TestCase):
    RSS = """<?xml version="1.0"?><rss><channel><item>
    <title>Acme: Senior Product Manager</title>
    <link>https://weworkremotely.com/remote-jobs/acme-pm</link>
    <pubDate>Sun, 13 Dec 2026 08:00:00 +0000</pubDate>
    <region>Worldwide</region></item></channel></rss>"""

    def test_parse_attribution_apply_via_wwr(self):
        rows = parse_wwr_rss(self.RSS)
        self.assertEqual(rows[0].company, "Acme")
        self.assertIn("We Work Remotely", rows[0].raw["attribution"])
        self.assertEqual(rows[0].apply_url, rows[0].source_url)

    def test_wwr_off_by_default(self):
        from providers.adapters.free_feeds import WwrAdapter
        adapter = WwrAdapter(transport=lambda *a: self.RSS, env={})
        with self.assertRaises(Exception):
            adapter.search()


if __name__ == "__main__":
    unittest.main()
