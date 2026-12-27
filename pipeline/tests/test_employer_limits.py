"""Employer application limit guard: config, counting, pause, labels.

Fictional data only. The Checkr example mirrors the documented
config example: at most 3 open applications in 30 days, and a 30
day pause after any rejection. The guard itself is generic: any
employer, any numbers, set by the user in config.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline import employer_limits as limits  # noqa: E402
from pipeline.auto_apply import evaluate_automatic_application  # noqa: E402

CONFIG = [{"employer": "Checkr", "max_open": 3, "window_days": 30,
           "rejection_pause_days": 30}]
NOW = "2026-12-27"


def receipted(job_id, applied, company="Checkr", **overrides):
    """One receipted application record, open unless overridden."""
    record = {"id": job_id, "company": company, "title": f"Role {job_id}",
              "status": "applied", "workflow_stage": "applied",
              "applied_at": applied,
              "confirmation_text": "Application received"}
    record.update(overrides)
    return record


def candidate(company="Checkr"):
    return {"id": 99, "company": company, "title": "Product Manager"}


class TestCounting(unittest.TestCase):
    def test_limit_reached_queues_with_label_count_and_opening(self):
        history = [receipted(1, "2026-12-01"),
                   receipted(2, "2026-12-10"),
                   receipted(3, "2026-12-20")]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertTrue(decision.queued)
        self.assertEqual(decision.open_count, 3)
        self.assertEqual(decision.max_open, 3)
        self.assertEqual(decision.opens_on, "2026-12-31")
        self.assertIn("Queued", decision.label)
        self.assertIn("Checkr", decision.label)
        self.assertIn("3 open", decision.label)
        self.assertIn("2026-12-31", decision.label)
        self.assertIn("employer_limit_reached", decision.reasons)

    def test_below_limit_allowed(self):
        history = [receipted(1, "2026-12-01"),
                   receipted(2, "2026-12-10")]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.queued)
        self.assertEqual(decision.open_count, 2)

    def test_rejected_and_withdrawn_do_not_count_as_open(self):
        history = [
            receipted(1, "2026-12-20"),
            receipted(2, "2026-12-21", status="applied",
                      workflow_stage="rejected",
                      latest_word="Rejection received",
                      latest_word_date="2026-11-01"),
            receipted(3, "2026-12-22", workflow_stage="withdrawn"),
            receipted(4, "2026-12-23", display_status="rejection",
                      latest_word_date="2026-11-02"),
        ]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertTrue(decision.allowed, decision.label)
        self.assertEqual(decision.open_count, 1)

    def test_unreceipted_applications_do_not_count(self):
        history = [receipted(1, "2026-12-20", confirmation_text=""),
                   receipted(2, "2026-12-21", confirmation_text=None),
                   receipted(3, "2026-12-22")]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.open_count, 1)

    def test_rolling_window_old_receipts_fall_out(self):
        history = [receipted(1, "2026-11-27"),
                   receipted(2, "2026-11-26"),
                   receipted(3, "2026-12-20")]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertTrue(decision.allowed, decision.label)
        self.assertEqual(decision.open_count, 1)

    def test_window_edge_opens_on_oldest_plus_window(self):
        history = [receipted(1, "2026-11-28"),
                   receipted(2, "2026-12-10"),
                   receipted(3, "2026-12-20")]
        blocked = limits.evaluate(CONFIG, candidate(), history,
                                  now="2026-12-27")
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.opens_on, "2026-12-28")
        opened = limits.evaluate(CONFIG, candidate(), history,
                                 now="2026-12-28")
        self.assertTrue(opened.allowed, opened.label)

    def test_candidate_itself_never_counts(self):
        history = [receipted(99, "2026-12-20"),
                   receipted(1, "2026-12-20"),
                   receipted(2, "2026-12-20")]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.open_count, 2)

    def test_employer_match_ignores_case_and_legal_suffix(self):
        history = [receipted(1, "2026-12-20", company="checkr, inc."),
                   receipted(2, "2026-12-20", company="CHECKR"),
                   receipted(3, "2026-12-20", company="Checkr LLC")]
        decision = limits.evaluate(CONFIG, candidate("Checkr Inc"),
                                   history, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.open_count, 3)

    def test_evidence_receipt_counts_with_its_date(self):
        history = [
            {"id": 1, "company": "Checkr", "status": "applied",
             "submission_evidence": {
                 "confirmation_receipt": "Thanks, received",
                 "submitted_at": "2026-12-20"}},
            receipted(2, "2026-12-21"),
            receipted(3, "2026-12-22"),
        ]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.open_count, 3)


class TestRejectionPause(unittest.TestCase):
    def test_rejection_starts_pause(self):
        history = [receipted(1, "2026-12-01",
                             workflow_stage="rejected",
                             latest_word="Rejection received",
                             latest_word_date="2026-12-20")]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertTrue(decision.queued)
        self.assertEqual(decision.opens_on, "2027-01-19")
        self.assertIn("Checkr", decision.label)
        self.assertIn("2027-01-19", decision.label)
        self.assertIn("employer_rejection_pause", decision.reasons)

    def test_pause_ends(self):
        history = [receipted(1, "2026-11-01",
                             workflow_stage="rejected",
                             rejected_at="2026-11-27")]
        still = limits.evaluate(CONFIG, candidate(), history,
                                now="2026-12-26")
        self.assertFalse(still.allowed)
        ended = limits.evaluate(CONFIG, candidate(), history,
                                now="2026-12-27")
        self.assertTrue(ended.allowed, ended.label)

    def test_latest_rejection_governs(self):
        history = [
            receipted(1, "2026-10-01", workflow_stage="rejected",
                      rejected_at="2026-10-10"),
            receipted(2, "2026-12-01", workflow_stage="rejected",
                      rejected_at="2026-12-25"),
        ]
        decision = limits.evaluate(CONFIG, candidate(), history, now=NOW)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.opens_on, "2027-01-24")

    def test_zero_pause_days_never_pauses(self):
        config = [{"employer": "Checkr", "max_open": 3,
                   "window_days": 30, "rejection_pause_days": 0}]
        history = [receipted(1, "2026-12-20",
                             workflow_stage="rejected",
                             rejected_at="2026-12-26")]
        decision = limits.evaluate(config, candidate(), history, now=NOW)
        self.assertTrue(decision.allowed)


class TestScope(unittest.TestCase):
    def test_different_employer_untouched(self):
        history = [receipted(1, "2026-12-20"),
                   receipted(2, "2026-12-20"),
                   receipted(3, "2026-12-20"),
                   receipted(4, "2026-12-20",
                             workflow_stage="rejected",
                             rejected_at="2026-12-26")]
        decision = limits.evaluate(CONFIG, candidate("Acme"), history,
                                   now=NOW)
        self.assertTrue(decision.allowed)
        self.assertFalse(decision.queued)
        self.assertEqual(decision.open_count, 0)

    def test_no_config_no_change(self):
        history = [receipted(i, "2026-12-20") for i in (1, 2, 3, 4)]
        for config in (None, [], {}, {"employer_application_limits": []}):
            decision = limits.evaluate(config, candidate(), history,
                                       now=NOW)
            self.assertTrue(decision.allowed, config)
            self.assertFalse(decision.queued)

    def test_wrapped_config_form_accepted(self):
        history = [receipted(i, "2026-12-20") for i in (1, 2, 3)]
        decision = limits.evaluate(
            {"employer_application_limits": CONFIG}, candidate(),
            history, now=NOW)
        self.assertFalse(decision.allowed)

    def test_invalid_config_refused(self):
        bad_configs = [
            [{"employer": "", "max_open": 3, "window_days": 30,
              "rejection_pause_days": 30}],
            [{"employer": "Checkr", "max_open": -1, "window_days": 30,
              "rejection_pause_days": 30}],
            [{"employer": "Checkr", "max_open": 3, "window_days": 0,
              "rejection_pause_days": 30}],
            [{"employer": "Checkr", "max_open": 3, "window_days": 30,
              "rejection_pause_days": -5}],
            [{"employer": "Checkr", "max_open": "three",
              "window_days": 30, "rejection_pause_days": 30}],
            [{"employer": "Checkr", "max_open": 3, "window_days": 30,
              "rejection_pause_days": 30, "surprise": 1}],
        ]
        for config in bad_configs:
            with self.assertRaises(ValueError, msg=str(config)):
                limits.parse_limits(config)


class TestAutoApproveGate(unittest.TestCase):
    """The guard blocks auto approve inside the preset decision."""

    def preset(self):
        return {"enabled": True, "fit_threshold": 60,
                "rings": ["ring1", "ring2", "unknown"]}

    def job(self, company="Checkr"):
        return {"id": 99, "company": company, "title": "Product Manager",
                "fit_score": 90, "ring": "ring1",
                "eligibility": "worldwide",
                "apply_url": "https://example.com/jobs/99"}

    def test_auto_approve_blocked_at_limit(self):
        history = [receipted(i, "2026-12-20") for i in (1, 2, 3)]
        decision = evaluate_automatic_application(
            self.preset(), self.job(), employer_limits=CONFIG,
            application_history=history, now=NOW)
        self.assertFalse(decision.auto_approved)
        self.assertTrue(any("employer_limit" in reason
                            for reason in decision.reasons),
                        decision.reasons)
        proof = [p for p in decision.parameter_match
                 if p["parameter"] == "employer_application_limit"]
        self.assertEqual(len(proof), 1)
        self.assertFalse(proof[0]["passed"])
        self.assertIn("Checkr", str(proof[0]["actual"]))

    def test_auto_approve_unchanged_without_config(self):
        history = [receipted(i, "2026-12-20") for i in (1, 2, 3, 4)]
        decision = evaluate_automatic_application(
            self.preset(), self.job(), application_history=history,
            now=NOW)
        self.assertTrue(decision.auto_approved, decision.reasons)

    def test_auto_approve_other_employer_untouched(self):
        history = [receipted(i, "2026-12-20") for i in (1, 2, 3)]
        decision = evaluate_automatic_application(
            self.preset(), self.job("Acme"), employer_limits=CONFIG,
            application_history=history, now=NOW)
        self.assertTrue(decision.auto_approved, decision.reasons)


if __name__ == "__main__":
    unittest.main()
