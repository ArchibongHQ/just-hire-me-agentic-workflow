"""Firecrawl adapter contract tests with fixture transports.
No live network: every call goes through an injected callable."""

import json
import unittest
from datetime import date, timedelta

from providers.adapters.firecrawl import (FirecrawlAdapter, parse_benchmark,
                                          parse_job, parse_person, unwrap)
from providers.base import (BudgetExceeded, BudgetGuard, ExecPerson,
                            NotConnected)
from providers.jobs import JobQuery
from providers.people import PeopleQuery
from providers.posts import PostsQuery
from providers.salary import SalaryQuery


class FixtureTransport:
    """Records (tool, arguments) and returns canned MCP-shaped results."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, tool, arguments):
        self.calls.append((tool, arguments))
        response = self.responses[tool]
        return response(arguments) if callable(response) else response


def mcp(payload):
    return {"content": [{"type": "text", "text": json.dumps(payload)}],
            "structuredContent": payload}


JOBS_PAYLOAD = {
    "jobs": [
        {"title": "Senior Product Manager", "company": "Acme",
         "location": "Lagos, Nigeria", "remote": True,
         "salary_min": 90000, "salary_max": 120000, "salary_currency": "USD",
         "posted_at": "2026-12-09", "url": "https://acme.example/jobs/1",
         "apply_url": "https://acme.example/apply/1", "status": "open"},
        {"job_title": "Product Manager", "company_name": "Staffing Co",
         "locations": [{"city": "Bangalore", "country": "India"}],
         "location_type": "Remote",
         "salary_range": {"min": 50000, "max": 70000, "currency": "USD"},
         "date_posted": "2026-12-08",
         "application_link": "https://staffing.example/apply/2"},
        {"nonsense": True},
    ],
    "credits_used": 6,
}


def adapter(responses, **kwargs):
    kwargs.setdefault("budget", BudgetGuard(free_credit_cap=100))
    return FirecrawlAdapter(transport=FixtureTransport(responses), **kwargs)


class JobsSearchTest(unittest.TestCase):
    def test_parse_and_tier_and_cap(self):
        fc = adapter({"jobs_search": mcp(JOBS_PAYLOAD)})
        rows = fc.search(JobQuery(titles=("Product Manager",), city="Lagos",
                                  country_code="NG", remote=True, days=30,
                                  limit=10))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].tier, "firecrawl:jobs_search")
        self.assertEqual(rows[0].provider, "firecrawl")
        self.assertEqual(rows[0].salary_max, 120000)
        self.assertEqual(rows[0].apply_url, "https://acme.example/apply/1")
        self.assertFalse(rows[0].is_recruiter)
        self.assertTrue(rows[1].is_recruiter)
        self.assertEqual(rows[1].location, "Bangalore, India")
        tool, arguments = fc._transport.calls[0]
        self.assertEqual(tool, "jobs_search")
        self.assertEqual(arguments["location"], "Lagos, NG")
        self.assertEqual(arguments["posted_within_days"], 30)
        self.assertLessEqual(arguments["max_credits"], 100)
        self.assertEqual(fc.budget.spent_free_credits, 6)

    def test_zero_cap_refuses_before_calling(self):
        fc = FirecrawlAdapter(transport=FixtureTransport(
            {"jobs_search": mcp(JOBS_PAYLOAD)}))  # default zero-cap guard
        with self.assertRaises(BudgetExceeded):
            fc.search(JobQuery(titles=("Product Manager",)))
        self.assertEqual(fc._transport.calls, [])

    def test_not_connected_names_connect_link(self):
        fc = FirecrawlAdapter(env={}, client_path="/nonexistent/client.py",
                              budget=BudgetGuard(free_credit_cap=10))
        with self.assertRaises(NotConnected) as ctx:
            fc.search(JobQuery(titles=("Product Manager",)))
        self.assertIn("jobtools", ctx.exception.connect_url)
        self.assertEqual(ctx.exception.key_env, "FIRECRAWL_API_KEY")

    def test_salary_sort(self):
        fc = adapter({"jobs_search": mcp(JOBS_PAYLOAD)})
        rows = fc.search(JobQuery(titles=("Product Manager",), sort="salary"))
        self.assertEqual(rows[0].company, "Acme")


class AlexandriaTest(unittest.TestCase):
    def test_hirebase_jobs_route(self):
        payload = {"jobs": [{"job_title": "Data Engineer",
                             "company_name": "Beta",
                             "application_link": "https://beta.example/a",
                             "salary_annual": {"min": 100000, "max": 140000,
                                               "currency": "USD"},
                             "date_posted": "2026-12-10"}],
                   "credits_used": 2}
        fc = adapter({"alexandria_library_read": mcp(payload)})
        rows = fc.search_via_alexandria(
            JobQuery(titles=("Data Engineer",), city="Bangalore",
                     country_code="IN", limit=5), provider="hirebase")
        self.assertEqual(rows[0].tier, "firecrawl:alexandria/hirebase")
        self.assertEqual(rows[0].salary_min, 100000)
        _, arguments = fc._transport.calls[0]
        call = arguments["calls"][0]
        self.assertEqual((call["provider"], call["capability"]),
                         ("hirebase", "jobs/search"))
        self.assertEqual(call["options"]["geo_locations"][0]["city"],
                         "Bengaluru")
        self.assertNotIn("max_credits", arguments)  # schema has no such arg

    def test_benchmark_refused_on_small_free_cap(self):
        fc = adapter({"alexandria_library_read": mcp({})},
                     budget=BudgetGuard(free_credit_cap=50))
        with self.assertRaises(BudgetExceeded):
            fc.benchmark(SalaryQuery(title="Product Manager"))
        self.assertEqual(fc._transport.calls, [])  # 168-credit report held

    def test_benchmark_parse(self):
        payload = {"market": {"p25": 90000, "p50": 120000, "p75": 150000,
                              "sample_size": 321, "currency": "USD"},
                   "confidence": 0.85, "credits_used": 168}
        fc = adapter({"alexandria_library_read": mcp(payload)},
                     budget=BudgetGuard(free_credit_cap=200))
        bench = fc.benchmark(SalaryQuery(title="Product Manager"))
        self.assertEqual((bench.median, bench.p25, bench.p75, bench.n),
                         (120000, 90000, 150000, 321))
        self.assertEqual(bench.tier, "firecrawl:alexandria/hirebase")
        self.assertEqual(fc.budget.spent_free_credits, 168)


class PeopleTest(unittest.TestCase):
    def test_find_execs(self):
        payload = {"people": [
            {"name": "Ada Lovelace", "title": "VP of Product",
             "company": "Acme", "linkedin_url": "https://linkedin.example/ada"},
            {"name": "Grace Hopper", "title": "Product Manager",
             "company": "Acme"}],
            "credits_used": 10}
        fc = adapter({"people_company_search": mcp(payload)})
        people = fc.find_execs(PeopleQuery(
            company="Acme", company_domain="acme.example",
            role_title="Senior Product Manager",
            do_not_contact=("Grace Hopper",)))
        self.assertEqual(people[0].role_kind, "vp_clevel")
        self.assertEqual(people[0].tier, "firecrawl:people_company_search")
        self.assertIsNotNone(people[0].ownership_confidence)
        self.assertTrue(people[1].do_not_contact)
        _, arguments = fc._transport.calls[0]
        self.assertEqual(arguments["filters"]["company_domains"],
                         ["acme.example"])
        self.assertEqual(arguments["filters"]["functions"], ["product"])

    def test_verified_email_enrich(self):
        payload = {"people": [{"name": "Ada Lovelace",
                               "fields": {"work_email": {
                                   "value": "ada@acme.example",
                                   "verified": True}}}],
                   "credits_used": 5}
        fc = adapter({"people_company_enrich": mcp(payload)})
        person = fc.verified_email(ExecPerson(
            name="Ada Lovelace", company="Acme",
            linkedin_url="https://linkedin.example/ada"))
        self.assertEqual(person.email, "ada@acme.example")
        self.assertTrue(person.email_verified)
        _, arguments = fc._transport.calls[0]
        self.assertTrue(arguments["verified_only"])
        self.assertEqual(arguments["contact_fields"], ["work_email"])

    def test_apollo_fallback_named_tier(self):
        responses = {
            "people_company_enrich": mcp({"people": [], "credits_used": 2}),
            "alexandria_library_read": mcp({
                "person": {"name": "Ada Lovelace",
                           "email": "ada@acme.example",
                           "email_verified": True},
                "credits_used": 3}),
        }
        fc = adapter(responses)
        person = fc.verified_email(ExecPerson(name="Ada Lovelace",
                                              company="Acme"))
        self.assertEqual(person.email, "ada@acme.example")
        self.assertEqual(person.tier, "firecrawl:alexandria/apollo")
        self.assertEqual([c[0] for c in fc._transport.calls],
                         ["people_company_enrich", "alexandria_library_read"])


class PostsTest(unittest.TestCase):
    def test_harvestapi_posts_window(self):
        recent = (date.today() - timedelta(days=5)).isoformat()
        payload = {"posts": [
            {"url": "https://linkedin.example/p/1", "text": "We shipped it",
             "posted_at": recent},
            {"url": "https://linkedin.example/p/2", "text": "Old news",
             "posted_at": "2020-01-01"}],
            "credits_used": 4}
        fc = adapter({"alexandria_library_read": mcp(payload)})
        items = fc.recent_posts(PostsQuery(
            person_name="Ada Lovelace",
            linkedin_url="https://linkedin.example/ada", days=90))
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].kind, "linkedin")
        self.assertEqual(items[0].tier, "firecrawl:alexandria/harvestapi")
        _, arguments = fc._transport.calls[0]
        self.assertEqual(arguments["calls"][0]["capability"],
                         "linkedin/profile-posts")


class ParsingTest(unittest.TestCase):
    def test_unwrap_text_block(self):
        payload = {"content": [{"type": "text",
                                "text": json.dumps({"jobs": []})}]}
        self.assertEqual(unwrap(payload), {"jobs": []})

    def test_parse_defensive(self):
        self.assertIsNone(parse_job({"x": 1}, "t"))
        self.assertIsNone(parse_person({}, "t"))
        bench = parse_benchmark({}, "t")
        self.assertIsNone(bench.median)
        self.assertIsNone(bench.n)  # never invent a sample size

    def test_credit_usage_free(self):
        fc = FirecrawlAdapter(
            transport=FixtureTransport({"firecrawl_credit_usage": mcp(
                {"remainingCredits": 182, "planCredits": 1000})}),
            budget=BudgetGuard())  # zero cap: read-only still allowed
        usage = fc.credit_usage()
        self.assertEqual(usage["remainingCredits"], 182)


if __name__ == "__main__":
    unittest.main()
