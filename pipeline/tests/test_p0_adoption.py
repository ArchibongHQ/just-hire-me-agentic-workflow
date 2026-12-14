"""P0 zip adoption: better explanation detail, same verdicts.

Adopted from the P0 package diff against v0.11.0: per-rule gate
detail (blocking vs warning, label, meaning, fix), human summary
and next step, fresh age in days from the posting date only,
consecutive-failure diagnostics, and settings-driven cadence with
a pause-until summary. Rejected regressions are pinned too: a
discovery date never makes a posting fresh, and the recorded
verdict stays authoritative over derived rule detail.
"""

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def job(**kw):
    base = {"id": 1, "title": "Product Manager", "company": "Acme",
            "status": "awaiting_approval", "ring": "ring1",
            "eligibility": "worldwide", "fit_score": 80,
            "apply_url": "https://example.com/jobs/1",
            "salary_text": "USD 100k",
            "description": " ".join(["roadmap"] * 200),
            "posted_at": (NOW - timedelta(days=2)).isoformat()}
    base.update(kw)
    return base


class GateRuleDetailTest(unittest.TestCase):
    def test_rules_carry_blocking_label_meaning_fix(self):
        out = honesty.gate_explain(
            job(eligibility="country_restricted",
                status="filtered"), threshold=65)
        rule = next(r for r in out["rules"]
                    if r["code"] == "country_restricted")
        self.assertTrue(rule["blocking"])
        self.assertTrue(rule["label"])
        self.assertTrue(rule["meaning"])
        self.assertTrue(rule["fix"])
        self.assertIn(rule, out["blocking"])
        self.assertTrue(out["human"])
        self.assertTrue(out["next_step"])

    def test_warnings_do_not_block_shown_role(self):
        out = honesty.gate_explain(
            job(eligibility="unclear", salary_text=None),
            threshold=65)
        codes = {r["code"] for r in out["warnings"]}
        self.assertIn("unclear_eligibility", codes)
        self.assertIn("no_pay_stated", codes)
        self.assertEqual(out["verdict"], "shown")
        self.assertTrue(out["shown"])

    def test_missing_url_and_thin_and_stale_rules(self):
        out = honesty.gate_explain(job(
            apply_url=None, url=None, description="short text",
            posted_at=(NOW - timedelta(days=45)).isoformat(),
            ring="stale"), threshold=65, now=NOW)
        codes = {r["code"] for r in out["rules"]}
        self.assertTrue({"missing_url", "thin_description",
                         "stale_posting"} <= codes)

    def test_verdict_authoritative_over_rule_detail(self):
        out = honesty.gate_explain(
            job(status="applied", eligibility="country_restricted"),
            threshold=65)
        self.assertEqual(out["verdict"], "applied")
        self.assertFalse(out["shown"])


class SignalAgeTest(unittest.TestCase):
    def test_fresh_days_from_posting_date(self):
        strip = honesty.signal_strip(job(), now=NOW)
        self.assertEqual(strip["fresh_days"], 2)
        self.assertEqual(strip["gate_signal"], "pass")

    def test_discovery_date_never_makes_fresh(self):
        strip = honesty.signal_strip(job(
            posted_at=None, ring="unknown",
            discovered_at=NOW.isoformat()), now=NOW)
        self.assertIsNone(strip["fresh_days"])
        self.assertEqual(strip["fresh"], "unknown")

    def test_gate_signal_warn_and_blocked(self):
        warn = honesty.signal_strip(job(eligibility="unclear"),
                                    now=NOW)
        self.assertEqual(warn["gate_signal"], "warn")
        blocked = honesty.signal_strip(
            job(eligibility="country_restricted"), now=NOW)
        self.assertEqual(blocked["gate_signal"], "blocked")


class DiagnosticsTest(unittest.TestCase):
    def test_consecutive_failures_and_successes(self):
        runs = [
            {"source": "lever:acme", "status": "ok",
             "started_at": "2026-12-13T10:00:00+00:00"},
            {"source": "lever:acme", "status": "failed",
             "started_at": "2026-12-14T09:00:00+00:00",
             "summary": "http_404 gone"},
            {"source": "lever:acme", "status": "failed",
             "started_at": "2026-12-14T10:00:00+00:00",
             "summary": "http_404 gone"},
            {"source": "lever:acme", "status": "failed",
             "started_at": "2026-12-14T11:00:00+00:00",
             "summary": "http_404 gone"},
        ]
        out = honesty.source_diagnostics(runs, now=NOW)
        row = out["sources"][0]
        self.assertEqual(row["consecutive_failures"], 3)
        self.assertEqual(row["successes"], 1)
        self.assertTrue(row["degraded"])
        self.assertIn("token", row["repair_hint"])


class CadenceSettingsTest(unittest.TestCase):
    def test_settings_times_pause_until_and_summary(self):
        out = honesty.cadence_status(
            now=NOW,
            settings={"timezone": "Africa/Lagos",
                      "hunt_times": ["08:15"],
                      "digest_time": "07:45",
                      "cadence_paused_until":
                          "2026-12-15T00:00:00+00:00"})
        self.assertTrue(out["paused"])
        self.assertEqual(out["paused_until"],
                         "2026-12-15T00:00:00+00:00")
        hunt = next(s for s in out["slots"] if s["name"] == "hunt")
        self.assertEqual(hunt["times"], ["08:15"])
        self.assertTrue(hunt["paused"])
        self.assertIn("next_slot", out["summary"])
        self.assertIn("hunt", out["summary"]["without_history"])


if __name__ == "__main__":
    unittest.main()
