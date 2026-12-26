"""YC no-date exception: pure logic and the auto-apply ring gate.

A role from the Y Combinator source (Work at a Startup) whose title
matches the user's preferred title family and that states no posting
date must not be dropped or held for the missing date. Every other
gate stays exactly as it was.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.auto_apply import (  # noqa: E402
    AutomaticApplications, evaluate_automatic_application,
)
from pipeline.yc_exception import (  # noqa: E402
    LABEL, duplicate_keys, exception_for, is_duplicate_of,
    preferred_titles, recorded_exception, title_family_match,
)

YC_JOB = {
    "id": 11, "title": "Senior Product Manager", "company": "Acme",
    "location": "Remote", "source": "yc_work_at_a_startup",
    "url": "https://www.workatastartup.com/jobs/11",
    "apply_url": "https://www.workatastartup.com/jobs/11",
    "ring": "unknown", "fit_score": 90, "eligibility": "worldwide",
    "status": "awaiting_approval",
}


class TitleFamilyTest(unittest.TestCase):
    def test_seniority_variants_match_family(self):
        for title in ("Product Manager", "Senior Product Manager",
                      "Associate Product Manager",
                      "Group Product Manager, Growth",
                      "Lead Product Manager (Remote)"):
            self.assertTrue(
                title_family_match(title, "Product Manager"), title)

    def test_other_families_do_not_match(self):
        for title in ("Product Marketing Manager", "Product Lead",
                      "Engineering Manager", "Designer"):
            self.assertFalse(
                title_family_match(title, "Product Manager"), title)

    def test_configurable_preferred_title(self):
        self.assertTrue(title_family_match(
            "Senior Staff Nurse", "Staff Nurse"))
        self.assertFalse(title_family_match(
            "Product Manager", "Staff Nurse"))


class PreferredTitlesTest(unittest.TestCase):
    def test_explicit_preferred_title_wins(self):
        titles = preferred_titles(
            profile={"preferred_title": "Staff Nurse",
                     "target_titles": ["Product Manager"]},
            whitelist=["Associate Product Manager"])
        self.assertEqual(titles, ["Staff Nurse"])

    def test_target_titles_then_whitelist_then_generic_default(self):
        self.assertEqual(
            preferred_titles(profile={"target_titles": ["Designer"]}),
            ["Designer"])
        self.assertEqual(
            preferred_titles(whitelist=["Data Analyst"]),
            ["Data Analyst"])
        self.assertEqual(preferred_titles(), ["Product Manager"])

    def test_cleared_whitelist_means_no_exception_titles(self):
        self.assertEqual(preferred_titles(whitelist=[]), [])


class ExceptionForTest(unittest.TestCase):
    def test_yc_no_date_matching_title_gets_labelled_evidence(self):
        evidence = exception_for(YC_JOB, ["Product Manager"])
        self.assertIsNotNone(evidence)
        self.assertTrue(evidence["applied"])
        self.assertEqual(evidence["label"], LABEL)
        self.assertEqual(evidence["preferred_title"], "Product Manager")
        self.assertIsNone(evidence["posting_date"])
        self.assertIn("company+title+location",
                      evidence["duplicate_guard"])

    def test_source_by_url_host(self):
        job = {**YC_JOB, "source": "discovery"}
        self.assertIsNotNone(exception_for(job, ["Product Manager"]))

    def test_non_yc_source_no_exception(self):
        job = {**YC_JOB, "source": "greenhouse",
               "url": "https://boards.greenhouse.io/acme/jobs/11",
               "apply_url": "https://boards.greenhouse.io/acme/jobs/11"}
        self.assertIsNone(exception_for(job, ["Product Manager"]))

    def test_yc_badge_alone_is_not_the_yc_source(self):
        job = {**YC_JOB, "source": "greenhouse", "yc_badge": True,
               "url": "https://boards.greenhouse.io/acme/jobs/11",
               "apply_url": "https://boards.greenhouse.io/acme/jobs/11"}
        self.assertIsNone(exception_for(job, ["Product Manager"]))

    def test_dated_role_no_exception(self):
        job = {**YC_JOB, "posted_at": "2026-12-20T00:00:00Z",
               "ring": "ring3"}
        self.assertIsNone(exception_for(job, ["Product Manager"]))

    def test_non_matching_title_stays_held(self):
        job = {**YC_JOB, "title": "Engineering Manager"}
        self.assertIsNone(exception_for(job, ["Product Manager"]))

    def test_recorded_exception_revalidates(self):
        evidence = exception_for(YC_JOB, ["Product Manager"])
        job = {**YC_JOB, "yc_no_date_exception": evidence}
        self.assertEqual(recorded_exception(job), evidence)
        forged = {**job, "source": "greenhouse",
                  "url": "https://example.com/jobs/11",
                  "apply_url": "https://example.com/jobs/11"}
        self.assertIsNone(recorded_exception(forged))
        dated = {**job, "posted_at": "2026-12-20T00:00:00Z"}
        self.assertIsNone(recorded_exception(dated))


class DuplicateGuardTest(unittest.TestCase):
    def test_same_company_title_location_different_url(self):
        other = {**YC_JOB, "id": 12,
                 "url": "https://www.workatastartup.com/jobs/99",
                 "apply_url": "https://www.workatastartup.com/jobs/99"}
        self.assertTrue(is_duplicate_of(YC_JOB, other))

    def test_same_url_different_location(self):
        other = {**YC_JOB, "id": 12, "location": "Lagos, Nigeria"}
        self.assertTrue(is_duplicate_of(YC_JOB, other))

    def test_different_location_and_url_not_duplicate(self):
        other = {**YC_JOB, "id": 12, "location": "Lagos, Nigeria",
                 "url": "https://www.workatastartup.com/jobs/99",
                 "apply_url": "https://www.workatastartup.com/jobs/99"}
        self.assertFalse(is_duplicate_of(YC_JOB, other))

    def test_keys_cover_url_and_company_title_location(self):
        kinds = {kind for kind, _ in duplicate_keys(YC_JOB)}
        self.assertEqual(kinds, {"url", "company_title_location"})


class AutoApplyRingGateTest(unittest.TestCase):
    def preset(self):
        # Rings deliberately exclude unknown: the exception, and only
        # the exception, may carry a no-date YC role past this check.
        return AutomaticApplications.from_dict({
            "enabled": True, "fit_threshold": 60,
            "rings": ["ring1", "ring2"]})

    def test_exception_passes_ring_check_labelled(self):
        job = {**YC_JOB,
               "yc_no_date_exception": exception_for(
                   YC_JOB, ["Product Manager"])}
        decision = evaluate_automatic_application(self.preset(), job)
        self.assertTrue(decision.auto_approved, decision.reasons)
        ring_proof = [p for p in decision.parameter_match
                      if p["parameter"] == "rings"][0]
        self.assertTrue(ring_proof["passed"])
        self.assertIn(LABEL, str(ring_proof["actual"]))

    def test_unknown_ring_without_exception_still_blocked(self):
        job = {**YC_JOB, "title": "Engineering Manager"}
        decision = evaluate_automatic_application(self.preset(), job)
        self.assertFalse(decision.auto_approved)
        self.assertIn("ring_not_in_preset:unknown", decision.reasons)

    def test_other_gates_unchanged_for_exception_role(self):
        job = {**YC_JOB, "fit_score": 10,
               "yc_no_date_exception": exception_for(
                   YC_JOB, ["Product Manager"])}
        decision = evaluate_automatic_application(self.preset(), job)
        self.assertFalse(decision.auto_approved)
        self.assertTrue(any(r.startswith("fit_below_threshold")
                            for r in decision.reasons))


if __name__ == "__main__":
    unittest.main()
