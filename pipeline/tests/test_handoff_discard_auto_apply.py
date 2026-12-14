"""Addendum: handoff discards and the automatic-applications toggle."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.auto_apply import (
    AutomaticApplications, build_audit_record, default_settings,
    evaluate_automatic_application,
)
from pipeline.consent import CHECKLIST_ITEMS
from pipeline.handoff_discard import (
    DiscardedRoleError, apply_handoff_outcome, assert_not_discarded,
    digest_lines, discard_for_handoff, in_active_queue, is_discarded,
    is_handoff_outcome, sitting_totals,
)

JOB = {"id": 7, "title": "Product Manager", "company": "Acme",
       "status": "approved", "workflow_stage": "ready_to_submit",
       "fit_score": 90, "ring": "ring1", "eligibility": "worldwide",
       "apply_url": "https://boards.greenhouse.io/acme/jobs/7",
       "country": "Nigeria"}


def preset(**kw):
    base = {"enabled": True, "fit_threshold": 80,
            "rings": ["ring1", "ring2"]}
    base.update(kw)
    return AutomaticApplications.from_dict(base)


class HandoffDiscardTest(unittest.TestCase):
    def test_handoff_outcomes_recognised(self):
        for outcome in ("needs_handoff", "handoff", "manual-handoff",
                        "captcha", "blocked_captcha",
                        "human_verification", "needs_user",
                        "blocked_login"):
            self.assertTrue(is_handoff_outcome(outcome), outcome)
        for outcome in ("blocked", "failed", "submitted", ""):
            self.assertFalse(is_handoff_outcome(outcome), outcome)

    def test_discard_leaves_queues_keeps_record_and_reason(self):
        out, discarded, event = apply_handoff_outcome(
            JOB, "needs_handoff", "site needs a human login")
        self.assertTrue(discarded)
        self.assertTrue(is_discarded(out))
        self.assertFalse(in_active_queue(out))
        self.assertEqual(out["status"], "discarded")
        self.assertEqual(out["discard_reason"],
                         "site needs a human login")
        self.assertIn("site needs a human login", out["latest_word"])
        self.assertEqual(event["type"], "handoff_discarded")
        self.assertIn("site needs a human login", event["message"])
        self.assertEqual(JOB["status"], "approved")  # input untouched

    def test_discard_idempotent_keeps_first_reason(self):
        once = discard_for_handoff(JOB, "first reason")
        twice = discard_for_handoff(once, "second reason")
        self.assertEqual(twice["discard_reason"], "first reason")
        self.assertEqual(twice["discarded_at"], once["discarded_at"])

    def test_non_handoff_outcome_unchanged(self):
        out, discarded, event = apply_handoff_outcome(
            JOB, "failed", "timeout")
        self.assertFalse(discarded)
        self.assertIsNone(event)
        self.assertEqual(out["status"], "approved")

    def test_sitting_totals_never_count_discarded(self):
        jobs = [JOB,
                discard_for_handoff({**JOB, "id": 8}, "captcha"),
                {**JOB, "id": 9, "status": "applied",
                 "workflow_stage": "applied"}]
        totals = sitting_totals(jobs)
        self.assertEqual(totals["active_total"], 1)
        self.assertEqual(totals["discarded_total"], 1)
        self.assertEqual(totals["applied_total"], 1)
        self.assertEqual(len(digest_lines(jobs)), 1)

    def test_discarded_never_resubmitted(self):
        gone = discard_for_handoff(JOB, "captcha stop")
        with self.assertRaises(DiscardedRoleError):
            assert_not_discarded(gone, action="submit")


class AutomaticApplicationsTest(unittest.TestCase):
    def test_default_is_off(self):
        self.assertFalse(default_settings()["enabled"])
        self.assertFalse(AutomaticApplications().enabled)
        self.assertFalse(AutomaticApplications.from_dict(None).enabled)
        self.assertFalse(AutomaticApplications.from_dict({}).enabled)

    def test_off_never_auto_approves(self):
        decision = evaluate_automatic_application(
            AutomaticApplications(), JOB)
        self.assertFalse(decision.auto_approved)
        self.assertIn("automatic_applications_off", decision.reasons)

    def test_on_and_fitting_preset_auto_approves_with_proof(self):
        decision = evaluate_automatic_application(preset(), JOB)
        self.assertTrue(decision.auto_approved, decision.reasons)
        self.assertEqual(decision.approval_basis,
                         "user_preset_automatic_applications")
        params = {p["parameter"] for p in decision.parameter_match}
        self.assertTrue({"toggle", "fit_threshold", "rings",
                         "eligibility", "blacklist", "whitelist",
                         "linkedin_hunt_only", "no_duplicate",
                         "captcha", "daily_limit", "host_cap"} <= params)
        self.assertTrue(all(p["passed"]
                            for p in decision.parameter_match))
        audit = build_audit_record(decision, JOB, preset())
        self.assertEqual(audit["decided_by"], "user_preset")
        self.assertEqual(audit["parameter_match"],
                         decision.parameter_match)
        self.assertTrue(audit["preset"]["enabled"])

    def test_each_preset_parameter_can_refuse(self):
        cases = [
            (preset(), {**JOB, "fit_score": 70}, "fit_below_threshold"),
            (preset(), {**JOB, "ring": "ring3"}, "ring_not_in_preset"),
            (preset(excluded_eligibility=["unclear"]),
             {**JOB, "eligibility": "unclear"},
             "eligibility_excluded"),
            (preset(), {**JOB, "eligibility": "country_restricted"},
             "eligibility_not_in_preset"),
            (preset(blacklist=["acme"]), JOB, "blacklisted"),
            (preset(require_whitelist_match=True,
                    whitelist=["designer"]), JOB,
             "whitelist_match_required"),
            (preset(salary_floor_amount=200000,
                    salary_floor_currency="USD",
                    salary_floor_period="year"),
             {**JOB, "salary_max": 100000, "salary_currency": "USD",
              "salary_period": "year"}, "posted_salary_below_floor"),
            (preset(salary_floor_amount=200000,
                    salary_floor_currency="USD",
                    salary_floor_period="year"),
             {**JOB, "salary_max": 900000, "salary_currency": "NGN",
              "salary_period": "month"},
             "salary_floor_currency_or_period_mismatch"),
            (preset(blocked_countries=["Nigeria"]), JOB,
             "country_blocked"),
            (preset(allowed_countries=["Ghana"]), JOB,
             "country_not_in_preset"),
        ]
        for settings, job, needle in cases:
            decision = evaluate_automatic_application(settings, job)
            self.assertFalse(decision.auto_approved, needle)
            self.assertTrue(any(needle in r for r in decision.reasons),
                            (needle, decision.reasons))

    def test_hard_guards_apply_when_on(self):
        cases = [
            ({**JOB, "apply_url": "https://www.linkedin.com/jobs/7"},
             {}, "linkedin_hunt_only"),
            (JOB, {"duplicate": True}, "duplicate_application"),
            (JOB, {"captcha_present": True},
             "captcha_stop_handoff_discard"),
            (JOB, {"submissions_today": 20}, "daily_limit_reached"),
            (JOB, {"host_starts_last_hour": 5}, "host_cap_reached"),
            (discard_for_handoff(JOB, "captcha"), {},
             "discarded_needs_handoff_never_resubmitted"),
        ]
        for job, kw, needle in cases:
            decision = evaluate_automatic_application(preset(), job, **kw)
            self.assertFalse(decision.auto_approved, needle)
            self.assertIn(needle, decision.reasons)

    def test_checklist_still_gates(self):
        full = {item: True for item in CHECKLIST_ITEMS}
        ok = evaluate_automatic_application(
            preset(), JOB, checklist=full)
        self.assertTrue(ok.auto_approved, ok.reasons)
        broken = dict(full)
        broken[CHECKLIST_ITEMS[0]] = False
        no = evaluate_automatic_application(
            preset(), JOB, checklist=broken)
        self.assertFalse(no.auto_approved)
        board_style = [{"name": f"item_{i}", "passed": True}
                       for i in range(16)]
        board = evaluate_automatic_application(
            preset(), JOB, checklist=board_style)
        self.assertTrue(board.auto_approved, board.reasons)

    def test_audit_refused_without_approval_or_proof(self):
        refused = evaluate_automatic_application(
            AutomaticApplications(), JOB)
        with self.assertRaises(ValueError):
            build_audit_record(refused, JOB, preset())

    def test_settings_validation(self):
        with self.assertRaises(ValueError):
            AutomaticApplications.from_dict({"rings": ["ring9"]})
        with self.assertRaises(ValueError):
            AutomaticApplications.from_dict(
                {"salary_floor_amount": 1000})
        with self.assertRaises(ValueError):
            AutomaticApplications.from_dict({"surprise": True})
        on = AutomaticApplications().turned_on()
        self.assertTrue(on.enabled)
        self.assertEqual(on.enabled_by, "user")
        self.assertFalse(on.turned_off().enabled)


if __name__ == "__main__":
    unittest.main()
