"""Exec finder, Hunter/Apollo adapters, and waterfall tests.

Offline: fake transports record calls, fixtures are fictional.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from providers import execs  # noqa: E402
from providers.adapters import apollo, hunter  # noqa: E402

COMPANY = "Example Ltd"
ROLE = "Senior Product Manager"


def person(name, title, company=COMPANY, **kw):
    return execs.coerce_person(
        {"name": name, "title": title, "company": company, **kw})


CANDIDATES = [
    person("Alex Example", "VP of Product",
           linkedin_url="https://www.linkedin.com/in/alex-example"),
    person("Sam Sample", "Group Product Manager",
           linkedin_url="https://www.linkedin.com/in/sam-sample"),
    person("Rita Recruiter", "Senior Recruiter"),
    person("Eve Engineer", "VP of Engineering"),
    person("Ivy Individual", "Product Manager"),
]


class FakeTransport:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        if isinstance(self.payload, list):
            return self.payload.pop(0)
        return self.payload


class HunterTests(unittest.TestCase):
    def test_not_connected_carries_connect_link(self):
        adapter = hunter.HunterAdapter(env={})
        self.assertFalse(adapter.connected)
        cap = adapter.capability()
        self.assertEqual(cap["env_var"], "HUNTER_API_KEY")
        self.assertIn("hunter.io", cap["connect_url"])
        with self.assertRaises(Exception) as ctx:
            adapter.find_email(domain="example.com", name="Alex Example")
        self.assertEqual(type(ctx.exception).__name__, "NotConnected")
        self.assertIn("hunter.io",
                      getattr(ctx.exception, "connect_url", ""))

    def test_key_from_env_and_finder_verified(self):
        transport = FakeTransport(hunter.FIXTURE_FINDER_VERIFIED)
        adapter = hunter.HunterAdapter(
            env={"HUNTER_API_KEY": "test-key"}, transport=transport)
        result = adapter.find_email(domain="example.com",
                                    name="Alex Example")
        self.assertEqual(result["email"], "alex.example@example.com")
        self.assertTrue(result["email_verified"])
        self.assertEqual(result["provider"], "hunter")
        self.assertEqual(result["tier"], "hunter_free")
        method, url, _headers, _body = transport.calls[0]
        self.assertEqual(method, "GET")
        self.assertIn("first_name=Alex", url)

    def test_verified_only_withholds_accept_all(self):
        transport = FakeTransport(hunter.FIXTURE_FINDER_ACCEPT_ALL)
        adapter = hunter.HunterAdapter(api_key="k", transport=transport)
        result = adapter.find_email(domain="example.com",
                                    name="Alex Example")
        self.assertIsNone(result["email"])
        self.assertFalse(result["email_verified"])
        self.assertEqual(result["verification_status"], "accept_all")
        # Waterfall interface returns None: nothing verified to serve.
        transport2 = FakeTransport(hunter.FIXTURE_FINDER_ACCEPT_ALL)
        adapter2 = hunter.HunterAdapter(api_key="k",
                                        transport=transport2)
        self.assertIsNone(adapter2.verified_email(
            name="Alex Example", domain="example.com"))

    def test_unverified_allowed_when_not_verified_only(self):
        result = hunter.parse_finder(
            hunter.FIXTURE_FINDER_ACCEPT_ALL, verified_only=False)
        self.assertEqual(result["email"], "alex.example@example.com")
        self.assertFalse(result["email_verified"])

    def test_verifier_and_domain_search(self):
        transport = FakeTransport([hunter.FIXTURE_VERIFIER,
                                   hunter.FIXTURE_DOMAIN_SEARCH])
        adapter = hunter.HunterAdapter(api_key="k", transport=transport)
        verified = adapter.verify_email("alex.example@example.com")
        self.assertTrue(verified["email_verified"])
        people = adapter.domain_search("example.com")
        self.assertEqual(len(people), 2)
        self.assertTrue(people[0].email_verified)
        self.assertEqual(people[0].email, "alex.example@example.com")
        # accept_all person: address withheld under verified_only.
        self.assertIsNone(people[1].email)
        self.assertFalse(people[1].email_verified)
        self.assertEqual(people[1].provider, "hunter")


class ApolloTests(unittest.TestCase):
    def test_not_connected_carries_connect_link(self):
        adapter = apollo.ApolloAdapter(env={})
        self.assertFalse(adapter.connected)
        self.assertEqual(adapter.capability()["env_var"],
                         "APOLLO_API_KEY")
        with self.assertRaises(Exception) as ctx:
            adapter.search_people(domain="example.com")
        self.assertEqual(type(ctx.exception).__name__, "NotConnected")
        self.assertTrue(getattr(ctx.exception, "connect_url", ""))

    def test_search_people_locked_email_never_served(self):
        transport = FakeTransport(apollo.FIXTURE_SEARCH)
        adapter = apollo.ApolloAdapter(
            env={"APOLLO_API_KEY": "test-key"}, transport=transport)
        people = adapter.search_people(
            domain="example.com", titles=["VP of Product"])
        self.assertEqual(len(people), 2)
        self.assertEqual(people[0].email, "alex.example@example.com")
        self.assertTrue(people[0].email_verified)
        self.assertIsNone(people[1].email)  # locked placeholder
        self.assertFalse(people[1].email_verified)
        method, url, headers, body = transport.calls[0]
        self.assertEqual(method, "POST")
        self.assertIn("mixed_people/search", url)
        self.assertEqual(headers["X-Api-Key"], "test-key")
        self.assertNotIn("test-key", url)
        self.assertEqual(body["q_organization_domains_list"],
                         ["example.com"])

    def test_match_verified_only_semantics(self):
        transport = FakeTransport(apollo.FIXTURE_MATCH_UNVERIFIED)
        adapter = apollo.ApolloAdapter(api_key="k", transport=transport)
        self.assertIsNone(adapter.verified_email(
            name="Alex Example", domain="example.com"))
        transport2 = FakeTransport(apollo.FIXTURE_MATCH_VERIFIED)
        adapter2 = apollo.ApolloAdapter(api_key="k",
                                        transport=transport2)
        result = adapter2.verified_email(
            name="Alex Example", domain="example.com",
            company=COMPANY)
        self.assertEqual(result["email"], "alex.example@example.com")
        self.assertTrue(result["email_verified"])
        self.assertEqual(result["provider"], "apollo")
        _m, url, _h, body = transport2.calls[0]
        self.assertIn("people/match", url)
        self.assertFalse(body["reveal_personal_emails"])


class SelectExecsTests(unittest.TestCase):
    def test_hiring_manager_plus_vp_selected_recruiter_skipped(self):
        result = execs.select_execs(CANDIDATES, company=COMPANY,
                                    role=ROLE)
        names = [p.name for p in result["selected"]]
        self.assertEqual(names, ["Sam Sample", "Alex Example"])
        kinds = [p.role_kind for p in result["selected"]]
        self.assertEqual(kinds, ["hiring_manager", "vp_clevel"])
        for picked in result["selected"]:
            self.assertGreater(picked.ownership_confidence, 0.5)
        excluded = {e["name"]: e["reason"]
                    for e in result["excluded"]}
        self.assertIn("recruiter", excluded["Rita Recruiter"])
        card = result["cards"][0]
        self.assertTrue(card["outreach_allowed"])
        self.assertTrue(card["ownership_reasons"])

    def test_founder_is_boss_at_small_company(self):
        candidates = [
            person("Fay Founder", "Co-founder & CEO"),
            person("Sam Sample", "Product Lead"),
            person("Alex Example", "VP of Product"),
        ]
        result = execs.select_execs(candidates, company=COMPANY,
                                    role=ROLE, company_size=12)
        names = [p.name for p in result["selected"]]
        self.assertIn("Fay Founder", names)
        founder = [p for p in result["selected"]
                   if p.name == "Fay Founder"][0]
        self.assertEqual(founder.role_kind, "founder")

    def test_duplicates_and_staffing_skipped(self):
        candidates = CANDIDATES + [
            person("Alex Example", "VP of Product",
                   linkedin_url="https://www.linkedin.com/in/"
                                "alex-example/"),
            person("Stan Staffing", "VP of Product",
                   company="Example Staffing Group"),
        ]
        result = execs.select_execs(candidates, company=COMPANY,
                                    role=ROLE)
        names = [p.name for p in result["selected"]]
        self.assertEqual(names.count("Alex Example"), 1)
        self.assertNotIn("Stan Staffing", names)
        reasons = " ".join(e["reason"] for e in result["excluded"])
        self.assertIn("duplicate", reasons)

    def test_ownership_scoring_reasons_and_function(self):
        confidence, reasons = execs.score_ownership(
            CANDIDATES[0], company=COMPANY, role=ROLE)
        self.assertGreater(confidence, 0.7)
        self.assertTrue(any("same function" in r for r in reasons))
        low, low_reasons = execs.score_ownership(
            CANDIDATES[3], company=COMPANY, role=ROLE)
        self.assertLess(low, confidence)
        self.assertTrue(any("different function" in r
                            for r in low_reasons))

    def test_never_pads_with_recruiters(self):
        result = execs.select_execs(
            [person("Rita Recruiter", "Talent Acquisition Manager")],
            company=COMPANY, role=ROLE)
        self.assertEqual(result["selected"], [])


class DoNotContactTests(unittest.TestCase):
    DNC = ["Alex Example"]

    def test_dnc_excluded_from_selection(self):
        result = execs.select_execs(
            CANDIDATES, company=COMPANY, role=ROLE,
            do_not_contact=self.DNC)
        names = [p.name for p in result["selected"]]
        self.assertNotIn("Alex Example", names)
        excluded = {e["name"]: e["reason"]
                    for e in result["excluded"]}
        self.assertIn("do-not-contact", excluded["Alex Example"])

    def test_dnc_card_blocks_and_withholds_email(self):
        flagged = person(
            "Alex Example", "VP of Product",
            email="alex.example@example.com", email_verified=True)
        card = execs.exec_card(flagged, do_not_contact=self.DNC)
        self.assertTrue(card["do_not_contact"])
        self.assertFalse(card["outreach_allowed"])
        self.assertIsNone(card["email"])
        self.assertIn("hard-blocked", card["block_reason"])
        allowed, _reason = execs.outreach_eligible(
            flagged, self.DNC)
        self.assertFalse(allowed)

    def test_dnc_match_by_email_and_linkedin(self):
        by_email = person("A Person", "VP of Product",
                          email="blocked@example.com")
        self.assertTrue(execs.is_do_not_contact(
            by_email, [{"email": "Blocked@Example.com"}]))
        by_link = person(
            "B Person", "VP of Product",
            linkedin_url="https://www.linkedin.com/in/b-person/")
        self.assertTrue(execs.is_do_not_contact(
            by_link, ["linkedin.com/in/b-person"]))

    def test_dnc_waterfall_calls_no_provider(self):
        calls = []

        def spy(person_arg, **kw):
            calls.append(person_arg)
            return {"email": "x@example.com", "email_verified": True}

        waterfall = execs.VerifiedEmailWaterfall(
            firecrawl_enrich=spy, hunter=spy, apollo=spy)
        result = waterfall.resolve(
            CANDIDATES[0], company=COMPANY, domain="example.com",
            do_not_contact=self.DNC)
        self.assertTrue(result["blocked"])
        self.assertIsNone(result["email"])
        self.assertEqual(calls, [])


class WaterfallTests(unittest.TestCase):
    def test_cheapest_first_firecrawl_serves(self):
        order = []

        def make(name, result):
            def fn(person_arg, **kw):
                order.append(name)
                return result
            return fn

        waterfall = execs.VerifiedEmailWaterfall(
            firecrawl_enrich=make("firecrawl", {
                "email": "alex.example@example.com",
                "email_verified": True,
                "verification_status": "verified",
                "provider": "firecrawl", "tier": "firecrawl_enrich"}),
            hunter=make("hunter", {"email": "h@example.com",
                                   "email_verified": True}),
            apollo=make("apollo", {"email": "a@example.com",
                                   "email_verified": True}))
        result = waterfall.resolve(CANDIDATES[0], domain="example.com")
        self.assertEqual(order, ["firecrawl"])
        self.assertEqual(result["provider"], "firecrawl")
        self.assertTrue(result["email_verified"])

    def test_falls_through_unverified_and_not_connected(self):
        hunter_adapter = hunter.HunterAdapter(env={})  # no key

        def firecrawl_unverified(person_arg, **kw):
            return {"email": "guess@example.com",
                    "email_verified": False,
                    "verification_status": "accept_all"}

        def apollo_ok(person_arg, **kw):
            return {"email": "alex.example@example.com",
                    "email_verified": True,
                    "verification_status": "verified",
                    "provider": "apollo", "tier": "apollo_direct"}

        waterfall = execs.VerifiedEmailWaterfall(
            firecrawl_enrich=firecrawl_unverified,
            hunter=hunter_adapter, apollo=apollo_ok)
        result = waterfall.resolve(CANDIDATES[0], domain="example.com")
        self.assertEqual(result["provider"], "apollo")
        outcomes = [a["outcome"] for a in result["attempts"]]
        self.assertEqual(outcomes, ["unverified_rejected",
                                    "not_connected", "served"])
        self.assertIn("hunter.io",
                      result["attempts"][1]["connect_url"])

    def test_guessed_pattern_never_presented_as_verified(self):
        def lying_provider(person_arg, **kw):
            return {"email": "alex.example@example.com",
                    "email_verified": True,
                    "verification_status": "pattern_guessed"}

        waterfall = execs.VerifiedEmailWaterfall(
            firecrawl_enrich=lying_provider)
        result = waterfall.resolve(CANDIDATES[0], domain="example.com")
        self.assertIsNone(result["email"])
        self.assertFalse(result["email_verified"])
        self.assertEqual(result["attempts"][0]["outcome"],
                         "unverified_rejected")
        # Even with verified_only off, it is not labelled verified.
        relaxed = waterfall.resolve(CANDIDATES[0],
                                    domain="example.com",
                                    verified_only=False)
        self.assertEqual(relaxed["email"],
                         "alex.example@example.com")
        self.assertFalse(relaxed["email_verified"])

    def test_real_adapters_in_waterfall(self):
        hunter_adapter = hunter.HunterAdapter(
            api_key="k",
            transport=FakeTransport(hunter.FIXTURE_FINDER_VERIFIED))
        waterfall = execs.VerifiedEmailWaterfall(
            hunter=hunter_adapter)
        result = waterfall.resolve(CANDIDATES[0], domain="example.com")
        self.assertEqual(result["provider"], "hunter")
        self.assertEqual(result["tier"], "hunter_free")
        self.assertTrue(result["email_verified"])

    def test_existing_verified_email_short_circuits(self):
        known = person("Alex Example", "VP of Product",
                       email="alex.example@example.com",
                       email_verified=True, provider="hunter",
                       tier="hunter_free")
        waterfall = execs.VerifiedEmailWaterfall()
        result = waterfall.resolve(known, domain="example.com")
        self.assertEqual(result["email"], "alex.example@example.com")
        self.assertEqual(result["attempts"][0]["outcome"],
                         "already_verified")


if __name__ == "__main__":
    unittest.main()
