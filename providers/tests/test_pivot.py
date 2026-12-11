"""Pivot rule tests: spend never stalls the hunt.

A paid, quota-exhausted, budget-refused or unconnected provider must
pivot automatically to the next free/default adapter. The hunt
completes, the result names the tier that served it, and what was
skipped is recorded plainly. No network: fixture adapters only.
"""

import unittest

from providers import service
from providers.base import (BudgetExceeded, JobRow, NotConnected,
                            OutOfCredits, WaterfallCandidate,
                            run_waterfall)

CTX = {
    "jobs": [{
        "id": 1, "title": "Product Manager", "company": "Acme Example",
        "location": "Remote", "date_posted": "2026-12-11",
        "apply_url": "https://example.com/jobs/1/apply",
        "salary_min": 100000, "salary_max": 140000,
        "salary_currency": "USD", "status": "pending",
    }],
    "profile": {"name": "Alex Example",
                "target_titles": ["Product Manager"]},
    "settings": {}, "salary_benchmark_rows": [], "referrals": [],
}

FREE_ROW = {"title": "Product Manager", "company": "Free Example",
            "location": "Remote", "date_posted": "2026-12-11",
            "apply_url": "https://example.com/jobs/free/apply",
            "salary_min": 90000, "salary_max": 120000,
            "salary_currency": "USD", "provider": "free_feeds",
            "tier": "free_feeds"}


class WaterfallPivotTest(unittest.TestCase):
    def test_paid_unavailable_pivots_to_free_default_and_hunt_completes(self):
        failures = {
            "OutOfCredits": OutOfCredits("quota exhausted",
                                         provider="paid", tier="paid_tier"),
            "BudgetExceeded": BudgetExceeded("paid cap is zero",
                                             provider="paid",
                                             tier="paid_tier"),
            "NotConnected": NotConnected(
                "no key", provider="paid", tier="paid_tier",
                connect_url="https://example.test/connect",
                key_env="PAID_API_KEY"),
        }
        for name, exc in failures.items():
            with self.subTest(failure=name):
                def paid(exc=exc):
                    raise exc
                result = run_waterfall([
                    WaterfallCandidate("paid", "paid_tier", 0, paid),
                    WaterfallCandidate(
                        "free_feeds", "free_feeds", 1,
                        lambda: [JobRow(title="Product Manager",
                                        company="Free Example")]),
                ])
                # Hunt completes on the free default; tier is named.
                self.assertEqual(result.provider, "free_feeds")
                self.assertEqual(result.tier, "free_feeds")
                self.assertEqual(result.value[0].tier, "free_feeds")
                self.assertTrue(result.downgraded)
                skipped = result.attempts[0]
                self.assertEqual(skipped["provider"], "paid")
                self.assertIn(skipped["status"],
                              ("OutOfCredits", "BudgetExceeded",
                               "skipped_not_connected"))
                self.assertEqual(result.attempts[-1]["status"], "ok")


class ServicePivotTest(unittest.TestCase):
    def test_job_table_paid_tiers_fail_free_default_serves(self):
        def broke(_query):
            raise OutOfCredits("quota exhausted", provider="hirebase",
                               tier="hirebase_direct")

        def refused(_query):
            raise BudgetExceeded("paid cap is zero", provider="firecrawl",
                                 tier="firecrawl:jobs_search")

        out = service.job_table(
            "top10", {"jobs": [], "profile": CTX["profile"],
                      "settings": {}, "salary_benchmark_rows": [],
                      "referrals": []},
            {"limit": 10},
            env={},
            adapters={"free_feeds": lambda q: [dict(FREE_ROW)],
                      "hirebase": broke, "firecrawl": refused})
        # Free default served; both paid tiers failed and were named.
        # The hunt completed with fewer rows instead of stalling.
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["fewer_than_requested"])
        self.assertIn("free_feeds", out["tiers_used"])
        skipped = {s["provider"]: s["status"] for s in out["skipped"]}
        self.assertEqual(skipped["hirebase"], "OutOfCredits")
        self.assertEqual(skipped["firecrawl"], "BudgetExceeded")
        self.assertIn("served instead by", out["pivot_note"])

    def test_job_table_unconnected_providers_pivot_to_stored_board(self):
        out = service.job_table("top10", CTX, {"limit": 10}, env={},
                                adapters={
                                    "free_feeds": lambda q: []})
        # Stored board serves; missing providers are named, not fatal.
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["count"], 1)
        self.assertIn("stored_board", out["tiers_used"])
        skipped = {s["provider"]: s for s in out["skipped"]}
        self.assertEqual(skipped["hirebase"]["status"],
                         "skipped_not_connected")
        self.assertIn("connect_url", skipped["hirebase"])
        self.assertIn("served instead by", out["pivot_note"])

    def test_salary_unconnected_hirebase_pivots_to_corpus(self):
        out = service.salary_benchmark(CTX, {}, env={})
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["tier"], "self_built")
        self.assertEqual(out["benchmark"]["median"], 120000.0)
        self.assertIn("served instead by", out["pivot_note"])

    def test_no_tier_serves_is_honest_unavailable(self):
        empty = {"jobs": [], "profile": CTX["profile"], "settings": {},
                 "salary_benchmark_rows": [], "referrals": []}
        out = service.job_table("top10", empty, {}, env={},
                                adapters={"free_feeds": lambda q: []})
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["rows"], [])
        self.assertIn("nothing was faked", out["reason"])
        missing = {r["id"] for r in out["connect"]["missing"]}
        self.assertIn("hirebase", missing)


if __name__ == "__main__":
    unittest.main()
