"""Mirror hunt, regional sweep, JSearch, and budget guard tests."""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from discovery import jsearch, mirror, regional  # noqa: E402
from discovery.budget import BudgetExceeded, BudgetGuard  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
JOB = {"company": "Example Fintech Ltd",
       "title": "Associate Product Manager",
       "location": "Lagos, Nigeria",
       "job_url": "https://www.linkedin.com/jobs/view/123456"}


class MirrorTests(unittest.TestCase):
    def test_blocked_list(self):
        self.assertTrue(mirror.is_blocked_apply_url(
            "https://www.linkedin.com/jobs/view/123456"))
        self.assertTrue(mirror.is_blocked_apply_url(
            "https://ng.indeed.com/viewjob?jk=abc"))
        self.assertFalse(mirror.is_blocked_apply_url(
            "https://boards.greenhouse.io/examplefintech/jobs/101"))

    def test_classify(self):
        self.assertEqual(
            mirror.classify_url(
                "https://jobs.lever.co/acme/1")["kind"], "official_ats")
        self.assertEqual(
            mirror.classify_url(
                "https://acme.example.invalid/careers/1")["kind"],
            "employer_site")
        self.assertEqual(
            mirror.classify_url(
                "https://www.glassdoor.com/job/1")["kind"], "blocked")
        self.assertEqual(mirror.classify_url("not a url")["kind"],
                         "unknown")

    def test_hunt_plan_queries_and_stop_rule(self):
        plan = mirror.plan_mirror_hunt(JOB)
        self.assertTrue(plan["hunt_only"])
        self.assertTrue(any("site:boards.greenhouse.io" in q
                            for q in plan["queries"]))
        self.assertTrue(any("Example Fintech Ltd" in q
                            for q in plan["queries"]))
        self.assertIn("linkedin.com", plan["blocked_domains"])
        self.assertTrue(any("only in-platform" in rule
                            for rule in plan["rules"]))
        self.assertTrue(any("Never use Easy Apply" in rule
                            for rule in plan["rules"]))

    def test_rank_candidates_excludes_blocked(self):
        result = mirror.rank_mirror_candidates(JOB, [
            "https://www.linkedin.com/jobs/view/123456",
            "https://examplefintech.example.invalid/about",
            "https://boards.greenhouse.io/examplefintech/jobs/"
            "associate-product-manager",
        ])
        self.assertEqual(len(result["blocked"]), 1)
        self.assertEqual(result["candidates"][0]["kind"], "official_ats")
        self.assertGreater(result["candidates"][0]["title_overlap"], 0)


class RegionalTests(unittest.TestCase):
    def test_default_config_valid_and_weekly(self):
        config = regional.default_sweep_config()
        self.assertEqual(regional.validate_sweep_config(config), [])
        self.assertEqual(config["cadence_hours"], 168)
        self.assertTrue(regional.sweep_due(config, now=NOW))
        self.assertFalse(regional.sweep_due(
            config, last_sweep_at=NOW - timedelta(days=3), now=NOW))
        self.assertTrue(regional.sweep_due(
            config, last_sweep_at=NOW - timedelta(days=8), now=NOW))

    def test_crawl_access_rejected_feed_needs_url(self):
        config = regional.default_sweep_config()
        config["boards"] = [
            {"name": "Bad Board", "url": "https://example.invalid",
             "access": "crawl"},
            {"name": "Feed Board", "url": "https://example.invalid",
             "access": "feed"},
        ]
        problems = regional.validate_sweep_config(config)
        self.assertEqual(len(problems), 2)
        self.assertIn("crawling is not an access mode", problems[0])

    def test_feed_boards_split(self):
        config = regional.default_sweep_config()
        config["boards"].append(
            {"name": "Feed Board", "url": "https://example.invalid",
             "access": "feed",
             "feed_url": "https://example.invalid/feed.xml"})
        self.assertEqual(len(regional.feed_boards(config)), 1)
        self.assertEqual(len(regional.manual_boards(config)), 3)

    def test_talent_checklist_doc(self):
        doc = regional.render_talent_checklist()
        self.assertIn("Andela", doc)
        self.assertIn("Turing", doc)
        for item in regional.TALENT_PLATFORM_CHECKLIST:
            self.assertIn(item["label"], doc)
        self.assertIn("Nothing is", doc)
        # The shipped doc matches the renderer.
        shipped = (Path(__file__).resolve().parents[1]
                   / "TALENT-PLATFORMS.md").read_text(encoding="utf-8")
        self.assertEqual(shipped, doc)


class BudgetTests(unittest.TestCase):
    def test_default_zero_blocks_paid_calls(self):
        guard = BudgetGuard()
        decision = guard.authorize(1)
        self.assertFalse(decision["allowed"])
        self.assertIn("budget is zero", decision["reason"])
        with self.assertRaises(BudgetExceeded):
            guard.require(1)
        # A genuinely free call is still allowed.
        self.assertTrue(guard.authorize(0)["allowed"])

    def test_spend_until_limit_then_refuse(self):
        guard = BudgetGuard.from_major(1.00, period="2026-12")
        self.assertTrue(guard.authorize(60)["allowed"])
        guard.record(60)
        self.assertEqual(guard.remaining_cents, 40)
        self.assertFalse(guard.authorize(41)["allowed"])
        self.assertTrue(guard.authorize(40)["allowed"])
        guard.record(40)
        self.assertFalse(guard.authorize(1)["allowed"])

    def test_call_limit_and_round_trip_and_reset(self):
        guard = BudgetGuard(limit_cents=10000, call_limit=2)
        guard.record(1)
        guard.record(1)
        self.assertFalse(guard.authorize(1)["allowed"])
        restored = BudgetGuard.from_dict(guard.to_dict())
        self.assertEqual(restored.calls_made, 2)
        restored.reset("2027-01")
        self.assertEqual(restored.calls_made, 0)
        self.assertEqual(restored.period, "2027-01")
        self.assertTrue(restored.authorize(1)["allowed"])


class JSearchTests(unittest.TestCase):
    def test_parse_labels_publisher_and_flags_hunt_only(self):
        payload = (FIXTURES / "jsearch.json").read_text(encoding="utf-8")
        jobs = jsearch.parse(payload)
        self.assertEqual(len(jobs), 2)
        first, second = jobs
        self.assertEqual(first["publisher"], "LinkedIn")
        self.assertTrue(first["hunt_only"])
        self.assertIsNone(first["apply_url"])  # never apply there
        self.assertEqual(first["date_source"], "aggregator_posted_at")
        self.assertEqual(second["publisher"], "Greenhouse")
        self.assertFalse(second["hunt_only"])
        self.assertEqual(second["apply_url"], second["job_url"])
        self.assertEqual(second["provenance"]["salary"]["max"], 90000)
        self.assertEqual(second["workplace_type"], "remote")

    def test_off_without_key(self):
        with self.assertRaises(jsearch.JSearchDisabled):
            jsearch.fetch({"query": "product manager"})
        with self.assertRaises(jsearch.JSearchDisabled):
            jsearch.build_headers(None)

    def test_off_with_key_but_zero_budget(self):
        with self.assertRaisesRegex(jsearch.JSearchDisabled, "budget"):
            jsearch.fetch({"query": "product manager"},
                          api_key="test-key-not-real")

    def test_fetch_with_key_and_budget_uses_fake_opener(self):
        seen = {}

        class FakeResponse:
            status = 200

            def read(self, amount=-1):
                body = (FIXTURES / "jsearch.json").read_bytes()
                return body if amount < 0 else body[:amount]

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def opener(request, timeout=None):
            seen["key_header"] = request.get_header("X-rapidapi-key")
            seen["url"] = request.full_url
            return FakeResponse()

        guard = BudgetGuard.from_major(5.00)
        jobs = jsearch.fetch(
            {"query": "product manager in Lagos"},
            api_key="test-key-not-real", budget=guard, opener=opener)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(seen["key_header"], "test-key-not-real")
        self.assertIn("query=product+manager", seen["url"])
        self.assertEqual(guard.calls_made, 1)
        self.assertEqual(guard.spent_cents,
                         jsearch.DEFAULT_CALL_COST_CENTS)

    def test_build_url_requires_query(self):
        with self.assertRaises(ValueError):
            jsearch.build_url({})


if __name__ == "__main__":
    unittest.main()
