"""Foundation contract tests: types, budget guard, waterfall, registry,
query normalisation. No network."""

import unittest

from providers.base import (BudgetExceeded, BudgetGuard, ExecPerson, JobRow,
                           NotConnected, OutOfCredits, PostItem,
                           SalaryBenchmark, WaterfallCandidate,
                           WaterfallExhausted, run_waterfall)
from providers.jobs import JobQuery, normalize_city
from providers.people import PeopleQuery, apply_do_not_contact, infer_role_kind
from providers.posts import PostsQuery, within_window
from providers.registry import (CATALOGUE, capability_probe, connect_step,
                                entries_for, get_entry)


class ResultTypesTest(unittest.TestCase):
    def test_job_row_defaults_and_dict(self):
        row = JobRow(title="Product Manager", company="Acme",
                     provider="hirebase", tier="hirebase_direct")
        self.assertIsNone(row.salary_min)
        self.assertFalse(row.is_recruiter)
        self.assertEqual(row.to_dict()["tier"], "hirebase_direct")

    def test_exec_role_kind_coerced(self):
        self.assertEqual(ExecPerson(name="A", role_kind="boss").role_kind,
                         "other")
        self.assertEqual(
            ExecPerson(name="A", role_kind="vp_clevel").role_kind, "vp_clevel")

    def test_post_kind_coerced(self):
        self.assertEqual(PostItem(kind="tweet").kind, "blog")
        self.assertEqual(PostItem(kind="company_news").kind, "company_news")

    def test_salary_benchmark_fields(self):
        bench = SalaryBenchmark(median=100, p25=80, p75=130, confidence=0.8,
                                n=42, source="corpus", tier="corpus",
                                currency="USD")
        self.assertEqual(bench.to_dict()["n"], 42)


class BudgetGuardTest(unittest.TestCase):
    def test_default_zero_refuses_paid(self):
        guard = BudgetGuard()
        self.assertFalse(guard.authorize(credits=1)["allowed"])
        self.assertFalse(guard.authorize(cents=1)["allowed"])
        with self.assertRaises(BudgetExceeded):
            guard.require(credits=5)

    def test_free_call_always_allowed(self):
        self.assertTrue(BudgetGuard().authorize()["allowed"])
        self.assertTrue(BudgetGuard().authorize(paid=False)["allowed"])

    def test_free_tier_credits_spend_with_cap_and_reporting(self):
        guard = BudgetGuard(free_credit_cap=20)
        decision = guard.authorize(credits=15)
        self.assertTrue(decision["allowed"])
        self.assertEqual(decision["free_credits"], 15)
        self.assertEqual(decision["paid_credits"], 0)
        guard.record(credits=12)
        self.assertEqual(guard.spent_free_credits, 12)
        self.assertEqual(guard.spent_credits, 0)
        self.assertEqual(guard.remaining_free_credits, 8)
        # Beyond the free cap with no paid cap: refused, not silently paid.
        self.assertFalse(guard.authorize(credits=9)["allowed"])
        # Money stays off until separately approved.
        self.assertFalse(guard.authorize(cents=1)["allowed"])

    def test_paid_cap_after_free_cap(self):
        guard = BudgetGuard(free_credit_cap=10, cap_credits=10)
        guard.record(credits=15)
        self.assertEqual((guard.spent_free_credits, guard.spent_credits),
                         (10, 5))
        self.assertEqual(guard.remaining_credits, 5)

    def test_round_trip(self):
        guard = BudgetGuard(free_credit_cap=50, cap_cents=500, period="2026-12")
        guard.record(credits=7, cents=100)
        restored = BudgetGuard.from_dict(guard.to_dict())
        self.assertEqual(restored.spent_free_credits, 7)
        self.assertEqual(restored.spent_cents, 100)
        self.assertEqual(restored.period, "2026-12")


class WaterfallTest(unittest.TestCase):
    def test_cheapest_first_and_tier_named(self):
        calls = []
        result = run_waterfall([
            WaterfallCandidate("paid", "paid_tier", 5,
                               lambda: calls.append("paid") or [JobRow()]),
            WaterfallCandidate("free", "free_tier", 0,
                               lambda: calls.append("free") or [JobRow()]),
        ])
        self.assertEqual(calls, ["free"])
        self.assertEqual(result.tier, "free_tier")
        self.assertEqual(result.value[0].tier, "free_tier")
        self.assertEqual(result.value[0].provider, "free")
        self.assertFalse(result.downgraded)

    def test_skips_not_connected_and_records_attempt(self):
        result = run_waterfall([
            WaterfallCandidate("hirebase", "hirebase_direct", 2,
                               lambda: [JobRow()], connected=False,
                               connect_url="https://example.test/connect",
                               key_env="HIREBASE_API_KEY"),
            WaterfallCandidate("firecrawl", "firecrawl:jobs_search", 3,
                               lambda: [JobRow(title="PM")]),
        ])
        self.assertEqual(result.provider, "firecrawl")
        self.assertTrue(result.downgraded)
        attempt = result.attempts[0]
        self.assertEqual(attempt["status"], "skipped_not_connected")
        self.assertIn("HIREBASE_API_KEY", attempt["reason"])

    def test_not_connected_exception_and_empty_fall_through(self):
        def missing():
            raise NotConnected("no key", provider="a", connect_url="u",
                               key_env="A_KEY")
        result = run_waterfall([
            WaterfallCandidate("a", "a_tier", 0, missing),
            WaterfallCandidate("b", "b_tier", 1, lambda: []),
            WaterfallCandidate("c", "c_tier", 2, lambda: [JobRow()]),
        ])
        self.assertEqual(result.provider, "c")
        self.assertEqual([a["status"] for a in result.attempts],
                         ["skipped_not_connected", "empty", "ok"])

    def test_out_of_credits_falls_through_named(self):
        def broke():
            raise OutOfCredits("no credits", provider="a", tier="a_tier")
        result = run_waterfall([
            WaterfallCandidate("a", "a_tier", 0, broke),
            WaterfallCandidate("b", "b_tier", 1, lambda: [JobRow()]),
        ])
        self.assertEqual(result.attempts[0]["status"], "OutOfCredits")

    def test_exhausted_raises_with_attempts(self):
        with self.assertRaises(WaterfallExhausted) as ctx:
            run_waterfall([WaterfallCandidate(
                "a", "a_tier", 0, lambda: [], connected=False)])
        self.assertEqual(len(ctx.exception.attempts), 1)


class RegistryTest(unittest.TestCase):
    def test_catalogue_complete(self):
        ids = {entry.id for entry in CATALOGUE}
        self.assertEqual(ids, {"firecrawl", "hirebase", "blitzapi", "hunter",
                               "apollo", "apify", "free_feeds", "corpus",
                               "web"})
        for entry in CATALOGUE:
            self.assertTrue(entry.capabilities)
            self.assertTrue(entry.free_tier)
            if entry.key_env:
                self.assertTrue(entry.connect_url)
        self.assertEqual(get_entry("firecrawl").key_env, "FIRECRAWL_API_KEY")
        self.assertEqual(get_entry("hirebase").key_env, "HIREBASE_API_KEY")
        self.assertEqual(get_entry("blitzapi").key_env, "BLITZAPI_API_KEY")
        self.assertEqual(get_entry("hunter").key_env, "HUNTER_API_KEY")
        self.assertEqual(get_entry("apollo").key_env, "APOLLO_API_KEY")
        self.assertEqual(get_entry("apify").key_env, "APIFY_API_KEY")

    def test_probe_env_and_mcp(self):
        probe = {row["id"]: row for row in capability_probe(
            {"HIREBASE_API_KEY": "present"}, mcp_clients={"firecrawl"})}
        self.assertEqual(probe["hirebase"]["status"], "connected")
        self.assertEqual(probe["firecrawl"]["status"], "connected")
        self.assertEqual(probe["firecrawl"]["connected_via"], "mcp_client")
        self.assertEqual(probe["apollo"]["status"], "missing")
        self.assertTrue(probe["apollo"]["connect_url"])
        self.assertEqual(probe["free_feeds"]["status"], "connected")
        # Key values never leak into probe output.
        self.assertNotIn("present", str(probe))

    def test_connect_step_never_blocks(self):
        step = connect_step({}, capability="jobs")
        self.assertFalse(step["blocking"])
        self.assertTrue(step["available"])   # keyless tiers run the hunt
        self.assertTrue(step["missing"])
        self.assertIn("never blocks", step["text"])
        for row in step["missing"]:
            self.assertIn(row["connect_url"], step["text"])

    def test_entries_for_cheapest_first(self):
        ranks = [e.cost_rank for e in entries_for("jobs")]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(entries_for("jobs")[0].id, "free_feeds")


class QueryTest(unittest.TestCase):
    def test_city_normalisation(self):
        self.assertEqual(normalize_city("Bangalore"), "Bengaluru")
        self.assertEqual(normalize_city("Mexico City"), "Ciudad de México")
        self.assertEqual(normalize_city("ciudad de mexico"),
                         "Ciudad de México")
        self.assertEqual(normalize_city("Munich"), "München")
        self.assertEqual(normalize_city("Somewhere Else"), "Somewhere Else")
        self.assertIsNone(normalize_city(None))

    def test_job_query(self):
        query = JobQuery(titles="Product Manager", city="Bangalore",
                         country_code="IN", days=999, limit=500)
        self.assertEqual(query.titles, ("Product Manager",))
        self.assertEqual(query.location_text, "Bengaluru, IN")
        self.assertEqual(query.days, 365)
        self.assertEqual(query.limit, 100)

    def test_people_query_infers_function(self):
        self.assertEqual(PeopleQuery(company="Acme",
                                     role_title="Senior Product Manager")
                         .function, "product")
        self.assertEqual(infer_role_kind("VP of Product"), "vp_clevel")
        self.assertEqual(infer_role_kind("Engineering Manager"),
                         "hiring_manager")
        self.assertEqual(infer_role_kind("Co-founder"), "founder")

    def test_do_not_contact_flagged_not_dropped(self):
        people = [ExecPerson(name="A B", email="a@example.test"),
                  ExecPerson(name="C D")]
        apply_do_not_contact(people, ["a@example.test"])
        self.assertTrue(people[0].do_not_contact)
        self.assertFalse(people[1].do_not_contact)
        self.assertEqual(len(people), 2)

    def test_posts_window(self):
        from datetime import date
        items = [PostItem(title="recent", url="u1", date="2026-12-01"),
                 PostItem(title="old", url="u2", date="2026-01-01"),
                 PostItem(title="undated", url="u3", date=None)]
        kept = within_window(items, 90, today=date(2026, 12, 11))
        self.assertEqual([i.title for i in kept], ["recent"])
        self.assertEqual(PostsQuery(days=0).days, 90)


if __name__ == "__main__":
    unittest.main()
