"""Filter fixes (v0.6.0): legit roles must not be filtered out.

Anonymised fixtures only. Rules under test:
- unclear eligibility never hard-filters on its own
- explicit restriction evidence is required for country_restricted
- PM title variants are recognised
- salary under floor flags, hard only when far below
- blacklist exact-phrase matching, negated mentions do not hit
- dedupe does not merge distinct roles
- non-PM roles stay out of the product family
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scoring import (classify_role_family, dedupe_key,  # noqa: E402
                     eligibility_evidence, evaluate_opportunity,
                     keyword_match, quality_gate, role_match_score)

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
JD = ("Own the roadmap, ship with stakeholders, move metrics and "
      "revenue growth, run a/b tests, and show shipped work with a "
      "case study. " * 4)
PROFILE = {"target_titles": ["product manager"],
           "target_families": ["product"],
           "target_level": "senior", "home_country": "Nigeria",
           "regions": ["EMEA", "Africa"],
           "compensation": {"USD": {"floor": 100000, "target": 130000}}}


def job(**overrides):
    base = {"title": "Senior Product Manager", "company": "Acme",
            "location": "Remote", "job_url": "https://example.com/j/1",
            "source": "greenhouse", "employer_posted_at": "2026-12-12",
            "job_description": JD, "url_status": "alive"}
    base.update(overrides)
    return base


class EligibilityEvidenceTests(unittest.TestCase):
    def test_unclear_stays_unclear_with_no_evidence(self):
        result = eligibility_evidence(
            "Remote role. Great team, async culture.",
            home_country="Nigeria", regions=["EMEA", "Africa"],
            location="Remote")
        self.assertEqual(result["tag"], "unclear")
        self.assertEqual(result["restricted_evidence"], [])

    def test_remote_global_is_positive(self):
        for text in ("Fully remote, work from anywhere in the world.",
                     "Remote - global. Async first.",
                     "Globally remote team."):
            result = eligibility_evidence(text, home_country="Nigeria")
            self.assertEqual(result["tag"], "worldwide", text)
            self.assertTrue(result["positive_signals"])

    def test_emea_africa_nigeria_positive_with_context(self):
        for text, loc in (("Remote (EMEA).", "Remote - EMEA"),
                          ("Open to candidates based in Africa.", ""),
                          ("Hiring in Nigeria, remote first.", "Lagos, Nigeria"),
                          ("Remote role for the EMEA region.", "")):
            result = eligibility_evidence(
                text, home_country="Nigeria",
                regions=["EMEA", "Africa"], location=loc)
            self.assertIn(result["tag"], ("region", "home_country"), text)

    def test_bare_region_mention_is_not_positive(self):
        result = eligibility_evidence(
            "Our customers across EMEA and Europe love the product. "
            "You will talk to users in Africa weekly.",
            home_country="Nigeria", regions=["EMEA", "Africa"])
        self.assertEqual(result["tag"], "unclear")

    def test_explicit_us_only_is_restricted_with_evidence(self):
        for text in ("This role is open to US citizens only.",
                     "United States only. No visa sponsorship.",
                     "You must be based in the United States.",
                     "Must reside in the US. No sponsorship available.",
                     "Remote (US only).",
                     "Only candidates authorized to work in the US."):
            result = eligibility_evidence(text, home_country="Nigeria",
                                          regions=["EMEA", "Africa"])
            self.assertEqual(result["tag"], "country_restricted", text)
            self.assertTrue(result["restricted_evidence"], text)

    def test_no_sponsorship_alone_is_not_restricted(self):
        result = eligibility_evidence(
            "Remote role. We do not offer visa sponsorship.",
            home_country="Nigeria")
        self.assertEqual(result["tag"], "unclear")

    def test_restriction_naming_home_country_is_positive(self):
        result = eligibility_evidence(
            "Open to candidates based in Nigeria only.",
            home_country="Nigeria", regions=["EMEA", "Africa"])
        self.assertEqual(result["tag"], "home_country")

    def test_home_mention_inside_restriction_does_not_win(self):
        result = eligibility_evidence(
            "US citizens only. We cannot hire in Nigeria at this time.",
            home_country="Nigeria", regions=["EMEA", "Africa"])
        self.assertEqual(result["tag"], "country_restricted")


class TitleVariantTests(unittest.TestCase):
    VARIANTS = ["Product Owner", "Head of Product", "Growth PM",
                "Platform PM", "Technical PM", "AI PM", "Associate PM",
                "Senior PM", "Principal PM", "Staff PM", "Lead PM",
                "Group PM", "Product Lead", "Group Product Manager",
                "VP of Product", "Director of Product",
                "Senior Product Manager", "Product Manager, Growth"]

    def test_variants_classify_as_product(self):
        for title in self.VARIANTS:
            family = classify_role_family(title)
            self.assertEqual(family["family"], "product", title)

    def test_variants_match_product_manager_target(self):
        for title in self.VARIANTS:
            result = role_match_score({"title": title}, PROFILE, "product")
            self.assertGreaterEqual(result["score"], 80, title)

    def test_non_pm_roles_stay_out(self):
        for title, family in (("Account Executive", "sales"),
                              ("Senior Software Engineer", "engineering"),
                              ("Product Designer", "design"),
                              ("Sales Manager", "sales")):
            self.assertEqual(
                classify_role_family(title)["family"], family, title)
            result = role_match_score({"title": title}, PROFILE, family)
            self.assertLessEqual(result["score"], 30, title)


class SalaryFloorTests(unittest.TestCase):
    def test_slightly_below_floor_flags_not_hard(self):
        gate = quality_gate(job(pay_text="$85k-$95k per year"),
                            PROFILE, NOW)
        hard = {r["code"] for r in gate["hard_reasons"]}
        warn = {r["code"] for r in gate["warnings"]}
        self.assertNotIn("pay_below_floor", hard)
        self.assertIn("pay_below_floor", warn)
        self.assertTrue(gate["passed"], gate["hard_reasons"])

    def test_far_below_floor_is_hard(self):
        gate = quality_gate(job(pay_text="$40k-$50k per year"),
                            PROFILE, NOW)
        hard = {r["code"] for r in gate["hard_reasons"]}
        self.assertIn("pay_below_floor", hard)


class KeywordMatchTests(unittest.TestCase):
    def test_blacklist_exact_phrase_and_boundaries(self):
        self.assertEqual(keyword_match(
            "Wholesale Account Manager", "", ["sales"], kind="blacklist"),
            "")
        self.assertEqual(keyword_match(
            "Product Manager, Gambling", "", ["gambling"],
            kind="blacklist"), "gambling")

    def test_blacklist_negated_description_mention_no_hit(self):
        self.assertEqual(keyword_match(
            "Senior Product Manager",
            "We serve banks. No gambling clients, not a gambling "
            "company, gambling-free product line.",
            ["gambling"], kind="blacklist"), "")

    def test_blacklist_description_phrase_hits(self):
        self.assertEqual(keyword_match(
            "Senior Product Manager",
            "You will grow our online gambling platform.",
            ["online gambling"], kind="blacklist"), "online gambling")

    def test_whitelist_title_only(self):
        self.assertEqual(keyword_match(
            "Account Executive",
            "You will sell to product managers.",
            ["product manager"], kind="whitelist"), "")
        self.assertEqual(keyword_match(
            "Associate Product Manager", "",
            ["product manager"], kind="whitelist"), "product manager")


class DedupeTests(unittest.TestCase):
    def test_distinct_roles_same_title_not_merged(self):
        a = job(job_url="https://example.com/j/1", location="Remote - EMEA")
        b = job(job_url="https://example.com/j/2", location="Lagos, Nigeria")
        self.assertNotEqual(dedupe_key(a), dedupe_key(b))

    def test_same_url_is_duplicate(self):
        a = job(job_url="https://example.com/j/1?utm_source=x")
        b = job(job_url="https://example.com/j/1")
        self.assertEqual(dedupe_key(a), dedupe_key(b))

    def test_no_url_distinct_location_not_merged(self):
        a = {"company": "Acme", "title": "Product Manager",
             "location": "Remote - EMEA"}
        b = {"company": "Acme", "title": "Product Manager",
             "location": "Lagos, Nigeria"}
        self.assertNotEqual(dedupe_key(a), dedupe_key(b))
        c = dict(a)
        self.assertEqual(dedupe_key(a), dedupe_key(c))


class EvaluateTests(unittest.TestCase):
    def test_legit_pm_unclear_eligibility_not_skip(self):
        result = evaluate_opportunity(
            job(location="Remote", eligibility="unclear"),
            PROFILE, master_text=JD, now=NOW)
        self.assertNotEqual(result["decision"], "skip")
        self.assertTrue(result["fit_reasons"])

    def test_us_only_explicit_is_skip_with_evidence(self):
        result = evaluate_opportunity(
            job(location="Austin, US", work_mode="onsite",
                job_description=JD + " US citizens only. "
                "No visa sponsorship."),
            PROFILE, master_text=JD, now=NOW)
        self.assertEqual(result["decision"], "skip")
        self.assertTrue(any("restrict" in r.lower()
                            for r in result["decision_reasons"]))

    def test_stale_restricted_tag_without_evidence_not_skip(self):
        # A stored country_restricted tag with no restriction text in
        # the posting must not hard-filter: evidence is required.
        result = evaluate_opportunity(
            job(location="Remote - global", eligibility="country_restricted",
                job_description=JD + " Work from anywhere."),
            PROFILE, master_text=JD, now=NOW)
        self.assertNotEqual(result["decision"], "skip")


if __name__ == "__main__":
    unittest.main()
