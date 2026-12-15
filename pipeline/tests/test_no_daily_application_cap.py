"""No daily application cap or ceiling anywhere in the workflow.

The per-site hourly pace (5 starts per hour per site), the 16-item
checklist, duplicate guard and CAPTCHA stop are safety pacing, not a
daily ceiling, and stay. Legacy stored settings that still carry a
daily_limit / daily_cap key are read and ignored, never enforced and
never a crash.
"""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jaw_platform.campaigns import PRESETS, apply_preset  # noqa: E402
from jaw_platform.dashboard import targeting_automation_panel  # noqa: E402
from pipeline.auto_apply import (  # noqa: E402
    AutomaticApplications, default_settings,
    evaluate_automatic_application,
)
from pipeline.consent import (  # noqa: E402
    CHECKLIST_ITEMS, AutoApplyConsent, evaluate_auto_apply,
)
from scoring.volume import select_by_fit  # noqa: E402

JOB = {"id": 7, "title": "Product Manager", "company": "Acme",
       "status": "approved", "workflow_stage": "ready_to_submit",
       "fit_score": 90, "ring": "ring1", "eligibility": "worldwide",
       "apply_url": "https://boards.greenhouse.io/acme/jobs/7",
       "country": "Nigeria"}
NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
TOKEN = "user-token-123456"


class NoDailyCapTest(unittest.TestCase):
    def test_preset_has_no_daily_limit(self):
        self.assertNotIn("daily_limit", default_settings())
        self.assertFalse(hasattr(AutomaticApplications(), "daily_limit"))

    def test_legacy_preset_daily_limit_ignored(self):
        preset = AutomaticApplications.from_dict(
            {"enabled": True, "fit_threshold": 80,
             "rings": ["ring1"], "daily_limit": 1})
        self.assertNotIn("daily_limit", preset.to_dict())
        decision = evaluate_automatic_application(
            preset, JOB, submissions_today=10000)
        self.assertTrue(decision.auto_approved, decision.reasons)
        params = {p["parameter"] for p in decision.parameter_match}
        self.assertNotIn("daily_limit", params)
        self.assertIn("host_cap", params)  # hourly pace stays

    def test_hourly_site_pace_still_gates(self):
        preset = AutomaticApplications.from_dict(
            {"enabled": True, "fit_threshold": 80, "rings": ["ring1"]})
        decision = evaluate_automatic_application(
            preset, JOB, submissions_today=10000,
            host_starts_last_hour=5)
        self.assertFalse(decision.auto_approved)
        self.assertIn("host_cap_reached", decision.reasons)
        self.assertNotIn("daily_limit_reached", decision.reasons)

    def test_consent_has_no_daily_limit(self):
        consent = AutoApplyConsent.opt_in(
            level="L3", token=TOKEN, explicit_user_opt_in=True,
            confirmation_timestamp=(NOW - timedelta(days=1)).isoformat())
        self.assertFalse(hasattr(consent, "daily_limit"))
        self.assertNotIn("daily_limit", consent.to_dict())
        legacy = AutoApplyConsent.from_dict(
            {**consent.to_dict(), "daily_limit": 1})
        self.assertNotIn("daily_limit", legacy.to_dict())
        decision = evaluate_auto_apply(
            legacy,
            {"fit_score": 90,
             "apply_url": "https://boards.greenhouse.io/x",
             "user_approved": False},
            {item: True for item in CHECKLIST_ITEMS},
            presented_token=TOKEN, submissions_today=10000, now=NOW)
        self.assertTrue(decision.allowed, decision.reasons)

    def test_volume_selection_has_no_daily_cap(self):
        entries = [{"fit_score": 90, "band": "strong",
                    "company": f"C{i}", "age_days": 1}
                   for i in range(150)]
        result = select_by_fit(entries, {"daily_cap": 2, "min_fit": 0})
        self.assertEqual(len(result["selected"]), 150)
        self.assertEqual(result["deferred"], [])
        self.assertNotIn("daily_cap", result)

    def test_campaign_presets_have_no_daily_cap(self):
        for name, preset in PRESETS.items():
            self.assertNotIn("daily_cap", preset["targeting"], name)
            merged = apply_preset({}, name)
            self.assertNotIn("daily_cap", merged["targeting"], name)
        panel = targeting_automation_panel(
            {"daily_cap": 3}, {"daily_cap": 3})
        self.assertNotIn("daily_cap", panel["targeting"])


if __name__ == "__main__":
    unittest.main()
