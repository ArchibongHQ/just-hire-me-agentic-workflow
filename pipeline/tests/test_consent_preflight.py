import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.consent import (  # noqa: E402
    CHECKLIST_ITEMS, AutoApplyConsent, AutonomyLevel, checklist_verdict,
    evaluate_auto_apply, hash_token, verify_token,
)
from pipeline.preflight import preflight_form, verify_confirmation  # noqa: E402

TOKEN = "user-token-12345"
NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
FULL_CHECKLIST = {item: True for item in CHECKLIST_ITEMS}
CANDIDATE = {"fit_score": 90, "apply_url": "https://boards.greenhouse.io/x",
             "user_approved": True}


def opted_in(level="L3", **kwargs):
    return AutoApplyConsent.opt_in(
        level=level, token=TOKEN, explicit_user_opt_in=True,
        confirmation_timestamp=(NOW - timedelta(days=1)).isoformat(),
        **kwargs)


class ConsentTests(unittest.TestCase):
    def test_defaults_disabled_l1_min80_limit5(self):
        consent = AutoApplyConsent()
        self.assertFalse(consent.enabled)
        self.assertEqual(consent.level, AutonomyLevel.L1)
        self.assertEqual(consent.min_fit, 80)
        self.assertEqual(consent.daily_limit, 5)
        self.assertIsNone(consent.confirmation_timestamp)

    def test_daily_limit_range_1_to_20(self):
        for bad in (0, 21, -1):
            with self.assertRaises(ValueError):
                AutoApplyConsent(daily_limit=bad)
        AutoApplyConsent(daily_limit=1)
        AutoApplyConsent(daily_limit=20)

    def test_opt_in_requires_explicit_flag_token_timestamp(self):
        base = dict(level="L2", token=TOKEN,
                    confirmation_timestamp=NOW.isoformat())
        with self.assertRaises(ValueError):
            AutoApplyConsent.opt_in(**base)  # no explicit flag
        with self.assertRaises(ValueError):
            AutoApplyConsent.opt_in(**{**base, "token": "",
                                       "explicit_user_opt_in": True})
        with self.assertRaises(ValueError):
            AutoApplyConsent.opt_in(level="L2", token=TOKEN,
                                    explicit_user_opt_in=True,
                                    confirmation_timestamp=None)
        with self.assertRaises(ValueError):
            AutoApplyConsent.opt_in(level="L1", token=TOKEN,
                                    explicit_user_opt_in=True,
                                    confirmation_timestamp=NOW.isoformat())

    def test_token_stored_as_hash_only(self):
        consent = opted_in()
        self.assertNotIn(TOKEN, str(consent.to_dict()))
        self.assertTrue(verify_token(TOKEN, consent.token_hash))
        self.assertFalse(verify_token("wrong-token", consent.token_hash))
        self.assertEqual(consent.token_hash, hash_token(TOKEN))

    def test_l1_never_auto_applies(self):
        decision = evaluate_auto_apply(AutoApplyConsent(), CANDIDATE,
                                       FULL_CHECKLIST, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertIn("auto_apply_disabled", decision.reasons)
        self.assertTrue(decision.requires_user_action)

    def test_l3_allowed_within_opt_in(self):
        decision = evaluate_auto_apply(
            opted_in("L3"), {**CANDIDATE, "user_approved": False},
            FULL_CHECKLIST, presented_token=TOKEN, submissions_today=2,
            now=NOW)
        self.assertTrue(decision.allowed, decision.reasons)
        self.assertEqual(decision.approval_basis, "user_opt_in")
        self.assertEqual(decision.decided_by, "user")

    def test_l2_requires_user_approved_role(self):
        denied = evaluate_auto_apply(
            opted_in("L2"), {**CANDIDATE, "user_approved": False},
            FULL_CHECKLIST, presented_token=TOKEN, now=NOW)
        self.assertFalse(denied.allowed)
        allowed = evaluate_auto_apply(
            opted_in("L2"), CANDIDATE, FULL_CHECKLIST,
            presented_token=TOKEN, now=NOW)
        self.assertTrue(allowed.allowed)
        self.assertEqual(allowed.approval_basis, "user_approved_role")

    def test_never_silent_token_fit_limit_expiry_linkedin(self):
        consent = opted_in()
        cases = [
            (dict(presented_token=None), CANDIDATE, "user_token"),
            (dict(presented_token=TOKEN), {**CANDIDATE, "fit_score": 79},
             "fit_below_minimum"),
            (dict(presented_token=TOKEN, submissions_today=5),
             CANDIDATE, "daily_limit_reached"),
            (dict(presented_token=TOKEN),
             {**CANDIDATE, "apply_url": "https://www.linkedin.com/jobs/1"},
             "linkedin_hunt_only"),
            (dict(presented_token=TOKEN), {**CANDIDATE, "duplicate": True},
             "duplicate_application"),
        ]
        for kwargs, candidate, fragment in cases:
            decision = evaluate_auto_apply(consent, candidate,
                                           FULL_CHECKLIST, now=NOW, **kwargs)
            self.assertFalse(decision.allowed, fragment)
            self.assertTrue(any(fragment in r for r in decision.reasons),
                            decision.reasons)
        expired = opted_in(expires_at=(NOW - timedelta(hours=1)).isoformat())
        decision = evaluate_auto_apply(expired, CANDIDATE, FULL_CHECKLIST,
                                       presented_token=TOKEN, now=NOW)
        self.assertIn("consent_expired", decision.reasons)

    def test_checklist_default_deny(self):
        for bad in (None, {}, {CHECKLIST_ITEMS[0]: True},
                    {**FULL_CHECKLIST, CHECKLIST_ITEMS[3]: False}):
            ok, reasons = checklist_verdict(bad)
            self.assertFalse(ok)
            self.assertTrue(reasons)
            decision = evaluate_auto_apply(opted_in(), CANDIDATE, bad,
                                           presented_token=TOKEN, now=NOW)
            self.assertFalse(decision.allowed)
        ok, _ = checklist_verdict(
            [{"item": i, "passed": True} for i in CHECKLIST_ITEMS])
        self.assertTrue(ok)
        self.assertEqual(len(CHECKLIST_ITEMS), 16)

    def test_revoke_returns_disabled_l1(self):
        revoked = opted_in().revoke()
        self.assertFalse(revoked.enabled)
        self.assertEqual(revoked.level, AutonomyLevel.L1)


def form(fields, **extra):
    return {"url": "https://boards.greenhouse.io/apply",
            "page_text": "Apply for this job", "fields": fields, **extra}


class PreflightTests(unittest.TestCase):
    def test_clean_form_proceeds(self):
        result = preflight_form(form([
            {"label": "Full name", "type": "text", "required": True,
             "value_present": True},
            {"label": "Resume", "type": "file", "required": True},
        ]), packet_files={"cv": "/tmp/cv.pdf"})
        self.assertTrue(result.ok_to_proceed, result.blockers)

    def test_blockers_captcha_auth_linkedin_vision(self):
        self.assertIn("captcha", preflight_form(
            form([], page_text="Please complete the captcha")).blocker_codes)
        self.assertIn("auth_required", preflight_form(
            form([], page_text="Sign in to apply")).blocker_codes)
        self.assertIn("linkedin_hunt_only", preflight_form(
            form([], url="https://linkedin.com/jobs/1/apply")).blocker_codes)
        self.assertIn("vision_only", preflight_form(
            form([], vision_only=True)).blocker_codes)

    def test_required_unknown_and_salary_and_consent(self):
        result = preflight_form(form([
            {"label": "Why us?", "type": "textarea", "required": True},
            {"label": "Expected salary", "type": "text", "required": True},
            {"label": "I agree to the terms", "type": "checkbox",
             "required": True},
            {"label": "Cover letter", "type": "file", "required": True},
        ]))
        self.assertEqual(set(result.blocker_codes),
                         {"required_unanswered", "salary_unanswered",
                          "consent_checkbox", "missing_upload"})
        ok = preflight_form(form([
            {"label": "Why us?", "type": "textarea", "required": True},
            {"label": "Expected salary", "type": "text", "required": True},
        ]), known_answers={"Why us?": "Because."},
            salary_answer="USD 90000 per year")
        self.assertTrue(ok.ok_to_proceed)

    def test_sensitive_required_blocks_optional_warns(self):
        result = preflight_form(form([
            {"label": "Disability status", "type": "select",
             "required": True},
            {"label": "Gender", "type": "select", "required": False},
            {"label": "Passport number", "type": "text", "required": True},
        ]))
        self.assertEqual(result.blocker_codes.count("sensitive_question"), 2)
        self.assertEqual(result.warnings[0]["code"],
                         "optional_sensitive_left_blank")

    def test_confirmation_positive_text_only(self):
        proof = verify_confirmation(
            "Done. Thank you for applying. We will be in touch.",
            "https://example.com/done")
        self.assertEqual(proof["confirmation_text"],
                         "Thank you for applying.")
        self.assertIsNone(verify_confirmation("No errors found.", "x"))
        self.assertIsNone(verify_confirmation(
            "Your application was not submitted. Please retry.", "x"))
        self.assertIsNone(verify_confirmation("", "https://x/thank-you"))


if __name__ == "__main__":
    unittest.main()
