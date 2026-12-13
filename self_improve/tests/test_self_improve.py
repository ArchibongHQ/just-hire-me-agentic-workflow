"""Self-improvement module tests (v0.6.0). Anonymised fixtures."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "state"))

from jaw_state import Store  # noqa: E402
from self_improve import (apply_safe_fix, audit_filter_decisions,  # noqa: E402
                          calibrate_fit_threshold, collect_metrics,
                          record_outcome, run_daily, triage_blockers)


def seeded_store():
    tmp = tempfile.mkdtemp(prefix="jaw-si-")
    store = Store(str(Path(tmp) / "test.db"))
    jobs = [
        {"company": "Acme", "title": "Senior Product Manager",
         "url": "https://example.com/1", "ring": "ring1",
         "status": "filtered", "fit_score": 42, "eligibility": "unclear",
         "fit_reason": "Fit score 42 below bar 50"},
        {"company": "Beta", "title": "Growth PM",
         "url": "https://example.com/2", "ring": "ring1",
         "status": "approved", "fit_score": 44, "eligibility": "region",
         "decided_by": "user"},
        {"company": "Core", "title": "Product Manager",
         "url": "https://example.com/3", "ring": "ring2",
         "status": "skipped", "fit_score": 81,
         "eligibility": "worldwide", "decided_by": "user"},
        {"company": "Delta", "title": "Head of Product",
         "url": "https://example.com/4", "ring": "ring2",
         "status": "discarded", "fit_score": 70,
         "eligibility": "worldwide",
         "discard_reason": "captcha_handoff"},
        {"company": "Echo", "title": "Product Owner",
         "url": "https://example.com/5", "ring": "ring1",
         "status": "applied", "fit_score": 88,
         "eligibility": "home_country", "decided_by": "user",
         "latest_word": "Interview invite"},
    ]
    for entry in jobs:
        store.save_job(entry)
    store.add_event("submission_blocked", "captcha wall", None,
                    {"reason": "captcha"})
    store.add_event("submission_blocked", "captcha wall again", None,
                    {"reason": "captcha"})
    store.add_event("submission_blocked", "login wall", None,
                    {"reason": "login"})
    store.add_event("checklist_blocked", "item 4 failed", None,
                    {"item": "writing_gate"})
    store.set_setting("fit_threshold", 50)
    return store


class MetricsTests(unittest.TestCase):
    def test_collect_metrics_shape(self):
        metrics = collect_metrics(seeded_store())
        self.assertEqual(metrics["discovery"]["total_jobs"], 5)
        self.assertEqual(metrics["discovery"]["ring_mix"]["ring1"], 3)
        self.assertEqual(metrics["filter_decisions"]["filtered"], 1)
        self.assertEqual(metrics["filter_decisions"]["unclear_eligibility"], 1)
        self.assertEqual(metrics["discards"]["total"], 1)
        self.assertEqual(metrics["responses"]["with_latest_word"], 1)
        self.assertIn("checklist_blocks", metrics)
        self.assertIn("caps", metrics)

    def test_triage_ranked_by_frequency_times_impact(self):
        ranked = triage_blockers(collect_metrics(seeded_store()))
        self.assertTrue(ranked)
        scores = [row["score"] for row in ranked]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(ranked[0]["blocker"], "captcha")


class SafeFixTests(unittest.TestCase):
    def test_safe_fix_within_bounds_applies_and_logs(self):
        store = seeded_store()
        result = apply_safe_fix(store, {
            "kind": "config_threshold", "key": "fit_threshold",
            "value": 47, "reason": "false-filter labels"})
        self.assertTrue(result["applied"])
        self.assertEqual(store.get_setting("fit_threshold"), 47)
        outcomes = store.list_self_improve_outcomes()
        self.assertEqual(len(outcomes), 1)
        self.assertTrue(outcomes[0]["reversible"])

    def test_safe_fix_outside_bounds_refused(self):
        store = seeded_store()
        for bad in ({"kind": "config_threshold", "key": "fit_threshold",
                     "value": 20},
                    {"kind": "config_threshold", "key": "fit_threshold",
                     "value": 95},
                    {"kind": "config_threshold",
                     "key": "automatic_applications", "value": True},
                    {"kind": "approval_rule", "key": "x", "value": 1}):
            result = apply_safe_fix(store, bad)
            self.assertFalse(result["applied"], bad)
            self.assertTrue(result["refusal_reason"], bad)
        self.assertEqual(store.get_setting("fit_threshold"), 50)

    def test_record_outcome_appends(self):
        store = seeded_store()
        record_outcome(store, {"kind": "note", "detail": "checked"})
        outcomes = store.list_self_improve_outcomes()
        self.assertEqual(outcomes[-1]["kind"], "note")


class CalibrationTests(unittest.TestCase):
    def test_insufficient_labels_reports_plainly(self):
        result = calibrate_fit_threshold(seeded_store())
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIsNone(result["suggested_threshold"])

    def test_enough_labels_bounded_suggestion(self):
        store = seeded_store()
        for index in range(12):
            store.save_job({
                "company": f"Co{index}", "title": "Product Manager",
                "url": f"https://example.com/x{index}", "ring": "ring1",
                "status": "approved", "fit_score": 40 + index,
                "decided_by": "user"})
        result = calibrate_fit_threshold(store)
        self.assertEqual(result["status"], "suggestion")
        self.assertLessEqual(
            abs(result["suggested_threshold"] - 50), 5)


class AuditAndRunTests(unittest.TestCase):
    def test_filter_audit_labels_overrides(self):
        audit = audit_filter_decisions(seeded_store())
        # Approved under the bar is a false-filter label; skipped over
        # the bar is a weak-fit signal.
        self.assertGreaterEqual(audit["false_filter_labels"], 1)
        self.assertGreaterEqual(audit["skip_in_fit_labels"], 1)

    def test_run_daily_report_shape_and_no_safety_change(self):
        store = seeded_store()
        report = run_daily(store, apply_fixes=False)
        self.assertIn("metrics", report)
        self.assertIn("blocker_triage", report)
        self.assertIn("proposals", report)
        self.assertIn("escalations", report)
        self.assertIn("one_line_log", report)
        self.assertFalse(report["safety_rules_changed"])
        json.dumps(report)  # serialisable


if __name__ == "__main__":
    unittest.main()
