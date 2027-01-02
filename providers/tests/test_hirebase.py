"""Hirebase adapter tests over fixtures. No network: fake transport.

Run from the package root:
    python3 -m unittest discover -s providers/tests -v
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from providers.adapters import hirebase  # noqa: E402
from providers.adapters.hirebase import (  # noqa: E402
    HirebaseAdapter, JobQuery, NotConnected, build_request_body,
    parse_jobs, shorten_title)

FIXTURE_PAGE = {
    "jobs": [
        {
            "job_title": "Senior Product Manager",
            "company_name": "Acme Health",
            "location_type": "Remote",
            "locations": [{"city": "Lagos", "region": "Lagos State",
                           "country": "Nigeria"}],
            "salary_range": {"min": 90000, "max": 120000,
                             "currency": "USD", "period": "yearly"},
            "date_posted": "2026-12-10",
            "application_link": "https://boards.greenhouse.io/acme/1",
            "job_board_link": "https://boards.greenhouse.io/acme",
            "recruiter_agency": False,
        },
        {
            "job_title": "Product Manager",
            "company_name": "Beta Bank",
            "location_type": "Hybrid",
            "raw_location": "Bangalore, India",
            "salary_range": {"min": 8000, "max": 10000,
                             "currency": "USD", "period": "monthly"},
            "date_posted": "2026-12-08",
            "application_link": "https://beta.example/careers/2",
            "recruiter_agency": True,
        },
        {"job_title": "", "company_name": ""},  # dropped
    ],
    "total_pages": 1,
}


class FakeTransport:
    """Records calls; serves fixture pages by page number."""

    def __init__(self, pages):
        self.pages = pages  # list of payloads, index = page - 1
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        index = body["page"] - 1
        if index < len(self.pages):
            return self.pages[index]
        return {"jobs": []}


def full_page(count, start=0):
    return {"jobs": [
        {"job_title": f"Product Manager {i}",
         "company_name": f"Company {i}",
         "application_link": f"https://example.com/{i}"}
        for i in range(start, start + count)]}


class TitleShorteningTests(unittest.TestCase):
    def test_keeps_one_to_three_words(self):
        self.assertEqual(shorten_title("Product Manager"),
                         "Product Manager")
        self.assertEqual(
            shorten_title("Senior Product Manager, Growth Platform"),
            "Senior Product Manager")
        self.assertEqual(shorten_title("  "), "")


class RequestBodyTests(unittest.TestCase):
    def test_full_body(self):
        query = JobQuery(titles=["Senior Product Manager, Growth"],
                         city="Lagos", country_code="NG", remote=True,
                         days=30, sort="relevance", limit=30)
        body = build_request_body(query, page=2, page_size=10)
        self.assertEqual(body["job_titles"], ["Senior Product Manager"])
        self.assertEqual(body["geo_locations"],
                         [{"city": "Lagos", "country": "Nigeria"}])
        self.assertEqual(body["days_ago"], 30)
        self.assertEqual(body["hide_recruiting_agencies"], "true")
        self.assertEqual(body["location_types"], ["Remote"])
        self.assertEqual(body["page"], 2)
        self.assertEqual(body["limit"], 10)
        self.assertNotIn("sort_by", body)

    def test_salary_sort_and_no_remote(self):
        query = {"titles": ["Product Manager"], "sort": "salary",
                 "remote": False, "days": 14}
        body = build_request_body(query, page=1, page_size=20)
        self.assertEqual(body["sort_by"], "salary")
        self.assertEqual(body["sort_order"], "desc")
        self.assertNotIn("location_types", body)
        self.assertNotIn("geo_locations", body)

    def test_unknown_country_code_passes_through(self):
        body = build_request_body({"country_code": "XX"})
        self.assertEqual(body["geo_locations"], [{"country": "XX"}])


class ParseTests(unittest.TestCase):
    def test_fixture_rows(self):
        rows = parse_jobs(FIXTURE_PAGE)
        self.assertEqual(len(rows), 2)
        first = rows[0]
        self.assertEqual(first.title, "Senior Product Manager")
        self.assertEqual(first.company, "Acme Health")
        self.assertEqual(first.location, "Lagos, Lagos State, Nigeria")
        self.assertTrue(first.remote)
        self.assertEqual(first.salary_min, 90000)
        self.assertEqual(first.salary_max, 120000)
        self.assertEqual(first.salary_currency, "USD")
        self.assertEqual(first.date_posted, "2026-12-10")
        self.assertEqual(first.apply_url,
                         "https://boards.greenhouse.io/acme/1")
        self.assertEqual(first.source_url,
                         "https://boards.greenhouse.io/acme")
        self.assertEqual(first.provider, "hirebase")
        self.assertEqual(first.tier, "hirebase_direct")
        self.assertFalse(first.is_recruiter)

    def test_monthly_salary_keeps_period_and_recruiter_flag(self):
        row = parse_jobs(FIXTURE_PAGE)[1]
        self.assertIsNone(row.salary_min)
        self.assertIsNone(row.salary_max)
        self.assertEqual(row.salary_period, "month")
        self.assertEqual(row.salary_period_min, 8000)
        self.assertEqual(row.salary_period_max, 10000)
        self.assertTrue(row.is_recruiter)
        self.assertFalse(row.remote)

    def test_rows_are_base_jobrows(self):
        from providers.base import JobRow as BaseJobRow
        self.assertIsInstance(parse_jobs(FIXTURE_PAGE)[0], BaseJobRow)

    def test_list_payload_and_aliases(self):
        rows = parse_jobs([{
            "title": "Data Analyst", "company": "Gamma",
            "salary_min": 50000, "salary_currency": "gbp",
            "apply_url": "https://gamma.example/apply",
            "company_data": {"is_recruiting_agency": True}}])
        self.assertEqual(rows[0].salary_currency, "GBP")
        self.assertTrue(rows[0].is_recruiter)


class AdapterTests(unittest.TestCase):
    def test_not_connected_without_key(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            adapter = HirebaseAdapter(transport=FakeTransport([]))
            self.assertFalse(adapter.is_connected())
            with self.assertRaises(NotConnected) as ctx:
                adapter.search(JobQuery(titles=["Product Manager"]))
        message = str(ctx.exception)
        self.assertIn(hirebase.CONNECT_URL, message)
        self.assertIn("HIREBASE_API_KEY", message)
        self.assertEqual(ctx.exception.connect_url,
                         hirebase.CONNECT_URL)
        self.assertEqual(ctx.exception.key_env, "HIREBASE_API_KEY")

    def test_key_from_env_and_header(self):
        transport = FakeTransport([FIXTURE_PAGE])
        with mock.patch.dict(os.environ,
                             {"HIREBASE_API_KEY": "test-key"}):
            adapter = HirebaseAdapter(transport=transport)
            rows = adapter.search(JobQuery(titles=["Product Manager"]))
        self.assertEqual(len(rows), 2)
        method, url, headers, _body = transport.calls[0]
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://api.hirebase.org/v2/jobs/search")
        self.assertEqual(headers["x-api-key"], "test-key")
        self.assertNotIn("test-key", url)

    def test_default_pagination_three_pages_of_ten(self):
        transport = FakeTransport([full_page(10, 0), full_page(10, 10),
                                   full_page(10, 20), full_page(10, 30)])
        adapter = HirebaseAdapter(api_key="k", transport=transport)
        rows = adapter.search(JobQuery(titles=["Product Manager"],
                                       limit=100))
        self.assertEqual(len(transport.calls), 3)
        self.assertTrue(all(c[3]["limit"] == 10
                            for c in transport.calls))
        self.assertEqual(len(rows), 30)

    def test_best_paying_two_pages_of_twenty(self):
        transport = FakeTransport([full_page(20, 0), full_page(20, 20),
                                   full_page(20, 40)])
        adapter = HirebaseAdapter(api_key="k", transport=transport)
        rows = adapter.search({"titles": ["Product Manager"],
                               "sort": "salary", "limit": 100})
        self.assertEqual(len(transport.calls), 2)
        self.assertTrue(all(c[3]["limit"] == 20
                            and c[3]["sort_by"] == "salary"
                            for c in transport.calls))
        self.assertEqual(len(rows), 40)

    def test_short_page_and_limit_stop_early(self):
        transport = FakeTransport([full_page(4)])
        adapter = HirebaseAdapter(api_key="k", transport=transport)
        rows = adapter.search(JobQuery(titles=["Product Manager"]))
        self.assertEqual(len(transport.calls), 1)
        self.assertEqual(len(rows), 4)

        transport = FakeTransport([full_page(10), full_page(10, 10)])
        adapter = HirebaseAdapter(api_key="k", transport=transport)
        rows = adapter.search(JobQuery(titles=["Product Manager"],
                                       limit=12))
        self.assertEqual(len(rows), 12)
        self.assertEqual(len(transport.calls), 2)


if __name__ == "__main__":
    unittest.main()
