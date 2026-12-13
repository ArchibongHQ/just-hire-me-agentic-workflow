"""ATS adapter tests over fixtures. No network: fetch uses a fake opener.

Run from the package root:
    python3 -m unittest discover -s discovery/tests -v
"""

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from discovery import ats  # noqa: E402
from discovery.fetch import DEFAULT_USER_AGENT, FetchError  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)

CANONICAL_KEYS = {
    "source", "source_family", "publisher", "external_id", "company",
    "title", "location", "workplace_type", "department",
    "employment_type", "description", "job_url", "apply_url",
    "canonical_url", "date_posted", "date_updated", "date_source",
    "posted_date_hint", "hunt_only", "provenance",
}


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeResponse:
    def __init__(self, body, status=200):
        self._body = body.encode("utf-8") if isinstance(body, str) else body
        self.status = status

    def read(self, amount=-1):
        return self._body if amount < 0 else self._body[:amount]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class UrlBuilderTests(unittest.TestCase):
    def test_all_nine_builders(self):
        cases = [
            ("greenhouse", {"board_token": "acme"},
             "https://boards-api.greenhouse.io/v1/boards/acme/jobs"
             "?content=true"),
            ("lever", {"site": "acme"},
             "https://api.lever.co/v0/postings/acme?mode=json"),
            ("ashby", {"org": "acme"},
             "https://api.ashbyhq.com/posting-api/job-board/acme"
             "?includeCompensation=true"),
            ("smartrecruiters", {"company_id": "Acme"},
             "https://api.smartrecruiters.com/v1/companies/Acme"
             "/postings?limit=100&offset=0"),
            ("workable", {"account": "acme"},
             "https://apply.workable.com/api/v1/widget/accounts/acme"
             "?details=true"),
            ("recruitee", {"company_slug": "acme"},
             "https://acme.recruitee.com/api/offers/"),
            ("personio", {"company_slug": "acme"},
             "https://acme.jobs.personio.com/xml?language=en"),
            ("breezy", {"company_slug": "acme"},
             "https://acme.breezy.hr/json"),
        ]
        for source_id, config, expected in cases:
            with self.subTest(source_id=source_id):
                self.assertEqual(ats.build_url(source_id, config), expected)

    def test_workday_is_post_with_body(self):
        url, body = ats.build_request(
            "workday", {"tenant": "acme", "site": "External",
                        "wd_host": "wd5"})
        self.assertEqual(
            url,
            "https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/External/jobs")
        self.assertEqual(body["limit"], 20)
        self.assertEqual(body["searchText"], "")
        with self.assertRaises(ValueError):
            ats.build_url("workday", {"tenant": "acme", "site": "External"})

    def test_missing_config_key_is_named(self):
        with self.assertRaisesRegex(ValueError, "board_token"):
            ats.build_url("greenhouse", {})

    def test_unknown_source(self):
        with self.assertRaises(KeyError):
            ats.build_url("nope", {})


class ParserTests(unittest.TestCase):
    def assert_canonical(self, jobs):
        self.assertTrue(jobs)
        for job in jobs:
            self.assertEqual(set(job), CANONICAL_KEYS)
            self.assertEqual(job["source_family"], "official")
            self.assertFalse(job["hunt_only"])

    def test_greenhouse_first_published_wins(self):
        jobs = ats.parse("greenhouse", load("greenhouse.json"),
                         company="Example Fintech Ltd",
                         board_token="examplefintech")
        self.assert_canonical(jobs)
        first = jobs[0]
        self.assertEqual(first["title"], "Associate Product Manager")
        self.assertEqual(first["company"], "Example Fintech Ltd")
        # first_published 2026-12-08 -05:00, not updated_at 2026-12-11.
        self.assertEqual(first["date_posted"], "2026-12-08T14:00:00+00:00")
        self.assertEqual(first["date_updated"], "2026-12-11T14:00:00+00:00")
        self.assertEqual(first["date_source"], "first_published")
        self.assertEqual(first["description"], "Build payments products.")
        self.assertNotIn("gh_src", first["canonical_url"])
        self.assertEqual(first["department"], "Product")

    def test_lever_epoch_ms_and_lists(self):
        jobs = ats.parse("lever", load("lever.json"),
                         company="Sample Health Ltd", site="samplehealth")
        self.assert_canonical(jobs)
        job = jobs[0]
        self.assertEqual(job["date_posted"], "2026-12-10T12:00:00+00:00")
        self.assertEqual(job["workplace_type"], "remote")
        self.assertIn("Requirements", job["description"])
        self.assertTrue(job["apply_url"].endswith("/apply"))

    def test_ashby_published_at_and_unlisted_filtered(self):
        jobs = ats.parse("ashby", load("ashby.json"),
                         company="Example Labs", org="examplelabs")
        self.assert_canonical(jobs)
        self.assertEqual(len(jobs), 1)  # unlisted posting dropped
        self.assertEqual(jobs[0]["date_posted"], "2026-12-09T08:30:00+00:00")
        self.assertEqual(jobs[0]["date_source"], "published_at")
        self.assertEqual(
            jobs[0]["provenance"]["compensation_summary"], "$90K - $120K")

    def test_workday_relative_hint_kept_and_resolved(self):
        jobs = ats.parse("workday", load("workday.json"),
                         company="Example Bank Group",
                         tenant="examplebank", site="External",
                         wd_host="wd5", now=NOW)
        self.assert_canonical(jobs)
        first, second = jobs
        self.assertEqual(first["posted_date_hint"], "Posted 3 Days Ago")
        self.assertEqual(first["date_source"], "relative_hint")
        self.assertEqual(first["date_posted"], "2026-12-08T09:00:00+00:00")
        self.assertEqual(second["date_posted"], NOW.isoformat())
        self.assertEqual(
            first["job_url"],
            "https://examplebank.wd5.myworkdayjobs.com/en-US/External"
            "/job/Lagos/Operations-Manager_R-100")
        self.assertEqual(first["external_id"], "R-100")

    def test_smartrecruiters_released_date_and_url(self):
        jobs = ats.parse("smartrecruiters", load("smartrecruiters.json"),
                         company_id="ExampleCloud")
        self.assert_canonical(jobs)
        job = jobs[0]
        self.assertEqual(job["company"], "Example Cloud Ltd")
        self.assertEqual(job["date_posted"], "2026-12-07T10:00:00+00:00")
        self.assertEqual(
            job["job_url"],
            "https://jobs.smartrecruiters.com/ExampleCloud/74400001")
        self.assertIn("Nairobi", job["location"])

    def test_workable_published_on_wins_over_created(self):
        jobs = ats.parse("workable", load("workable.json"),
                         company="Example Ops", account="exampleops")
        self.assert_canonical(jobs)
        self.assertEqual(jobs[0]["date_posted"], "2026-12-06T00:00:00+00:00")
        self.assertEqual(jobs[0]["date_source"], "published_on")
        self.assertEqual(jobs[0]["workplace_type"], "remote")

    def test_recruitee_published_only(self):
        jobs = ats.parse("recruitee", load("recruitee.json"),
                         company="Exampleware", company_slug="exampleware")
        self.assert_canonical(jobs)
        self.assertEqual(len(jobs), 1)  # draft dropped
        self.assertEqual(jobs[0]["date_posted"], "2026-12-05T09:00:00+00:00")

    def test_recruitee_named_utc_date_parses(self):
        payload = json.dumps({"offers": [{
            "id": 7, "slug": "pm", "title": "Product Owner",
            "status": "published",
            "location": "Amsterdam, Noord-Holland, Netherlands",
            "careers_url": "https://bunq.recruitee.com/o/pm",
            "published_at": "2026-12-09 10:27:30 UTC",
            "created_at": "2026-12-08 20:56:42 UTC",
        }]})
        jobs = ats.parse("recruitee", payload, company="bunq",
                         company_slug="bunq")
        self.assert_canonical(jobs)
        self.assertEqual(jobs[0]["date_posted"],
                         "2026-12-09T10:27:30+00:00")

    def test_personio_xml(self):
        jobs = ats.parse("personio", load("personio.xml"),
                         company="Example People GmbH",
                         company_slug="examplepeople")
        self.assert_canonical(jobs)
        job = jobs[0]
        self.assertEqual(job["title"], "People Operations Partner")
        self.assertEqual(job["location"], "Munich")
        self.assertEqual(job["date_posted"], "2026-12-04T08:15:00+00:00")
        self.assertIn("Run people ops.", job["description"])
        self.assertEqual(
            job["job_url"],
            "https://examplepeople.jobs.personio.com/job/1234567"
            "?language=en")

    def test_breezy_published_date(self):
        jobs = ats.parse("breezy", load("breezy.json"),
                         company="Example Studio",
                         company_slug="example-studio")
        self.assert_canonical(jobs)
        self.assertEqual(jobs[0]["date_posted"], "2026-12-03T14:00:00+00:00")
        self.assertEqual(jobs[0]["workplace_type"], "remote")
        self.assertIn("Cape Town", jobs[0]["location"])

    def test_empty_payloads_parse_to_empty(self):
        self.assertEqual(ats.parse("greenhouse", {"jobs": []}), [])
        self.assertEqual(ats.parse("lever", []), [])
        self.assertEqual(ats.parse("personio", ""), [])
        self.assertEqual(ats.parse("personio", "<not-xml"), [])


class FetchTests(unittest.TestCase):
    def test_fetch_uses_real_user_agent_and_parses(self):
        seen = {}

        def opener(request, timeout=None):
            seen["url"] = request.full_url
            seen["ua"] = request.get_header("User-agent")
            seen["timeout"] = timeout
            return FakeResponse(load("greenhouse.json"))

        jobs = ats.fetch(
            "greenhouse",
            {"board_token": "examplefintech",
             "company": "Example Fintech Ltd"},
            opener=opener)
        self.assertEqual(len(jobs), 2)
        self.assertIn("boards-api.greenhouse.io", seen["url"])
        self.assertEqual(seen["ua"], DEFAULT_USER_AGENT)
        self.assertIn("Mozilla/5.0", seen["ua"])

    def test_fetch_workday_posts_body(self):
        seen = {}

        def opener(request, timeout=None):
            seen["method"] = request.get_method()
            seen["body"] = json.loads(request.data.decode("utf-8"))
            return FakeResponse(load("workday.json"))

        jobs = ats.fetch(
            "workday",
            {"tenant": "examplebank", "site": "External",
             "wd_host": "wd5", "company": "Example Bank Group"},
            opener=opener, now=NOW)
        self.assertEqual(seen["method"], "POST")
        self.assertIn("appliedFacets", seen["body"])
        self.assertEqual(len(jobs), 2)

    def test_fetch_http_error_raises(self):
        def opener(request, timeout=None):
            return FakeResponse("nope", status=403)

        with self.assertRaises(FetchError):
            ats.fetch("lever", {"site": "acme"}, opener=opener)


if __name__ == "__main__":
    unittest.main()
