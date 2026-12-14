"""Phase 0 honesty tools (v0.7.0, PRD P0).

Gate reason codes are recorded at save time without changing any
decision, gate_explain / source_diagnostics / cadence_status are
read-only, list_jobs carries a signal strip with honest Fresh
unknown, workflow counts reconcile with discarded apart, and the
alert block names due, deferred and failed apart.
"""

import unittest
from datetime import datetime, timedelta, timezone

from test_addendum import AddendumCase
from test_server import USER, hours_ago


class GateExplainTest(AddendumCase):
    def save_custom(self, company, title, url, description, fit=95,
                    posted=None):
        saved = self.ok("save_discovered_jobs", {"jobs": [{
            "title": title, "company": company, "url": url,
            "posted_at": posted or hours_ago(2),
            "description": description, "fit_score": fit}]})
        return saved["saved"][0]["id"]

    def test_shown_role_explains_with_recorded_codes(self):
        job_id = self.save_job()
        out = self.ok("gate_explain", {"job_id": job_id})
        self.assertEqual(out["verdict"], "shown")
        self.assertTrue(out["rule_codes"])
        self.assertTrue(out["recorded"])
        self.assertTrue(out["gate_events"])
        self.assertEqual(out["gate_events"][0]["verdict"], "shown")
        self.assertIn("fix_hint", out)
        self.assertEqual(out["signal"]["gate"], "shown")

    def test_country_restricted_filtered_with_evidence(self):
        job_id = self.save_custom(
            "Stateside", "Product Manager",
            "https://boards.greenhouse.io/stateside/jobs/1",
            "US citizens only. Product management, roadmap, sql.")
        out = self.ok("gate_explain", {"job_id": job_id})
        self.assertEqual(out["verdict"], "filtered")
        self.assertIn("country_restricted", out["rule_codes"])
        self.assertTrue(any("US citizens only" in str(e)
                            for e in out["evidence"]), out)
        self.assertIn("override", out["fix_hint"].lower())

    def test_unknown_date_signal_fresh_unknown_honest(self):
        saved = self.ok("save_scan_results", {"jobs": [{
            "title": "Product Manager", "company": "Dateless",
            "url": "https://boards.greenhouse.io/dateless/jobs/1",
            "description": "Worldwide remote. Roadmap, sql.",
            "fit_score": 90}]})
        job_id = saved["saved"][0]["id"]
        rows = {r["id"]: r for r in self.ok("list_jobs")["jobs"]}
        self.assertEqual(rows[job_id]["signal"]["fresh"], "unknown")
        self.assertIn("Fresh unknown",
                      rows[job_id]["signal"]["text"])
        out = self.ok("gate_explain", {"job_id": job_id})
        self.assertIn("manual_browse_ring", out["rule_codes"])

    def test_discarded_verdict_carries_reason(self):
        job_id = self.save_job()
        self.ok("discard_handoff_role", {
            "job_id": job_id, "reason": "CAPTCHA challenge"})
        out = self.ok("gate_explain", {"job_id": job_id})
        self.assertEqual(out["verdict"], "discarded")
        self.assertTrue(any("CAPTCHA" in str(e)
                            for e in out["evidence"]), out)

    def test_gate_explain_unknown_job_errors(self):
        self.err("gate_explain", {"job_id": 999999})


class DiagnosticsCadenceTest(AddendumCase):
    def test_source_diagnostics_never_run_and_failure_hint(self):
        store = self.srv.ctx.db.store
        store.add_scan_run({
            "source": "personio:acme", "status": "failed",
            "started_at": hours_ago(1), "summary": "http_404 board gone"})
        store.add_scan_run({
            "source": "lever:acme", "status": "ok",
            "started_at": hours_ago(2), "found_count": 7})
        out = self.ok("source_diagnostics")
        rows = {r["source"]: r for r in out["sources"]}
        self.assertEqual(rows["personio:acme"]["error_class"],
                         "http_404")
        self.assertIn("token", rows["personio:acme"]["repair_hint"])
        self.assertEqual(rows["personio:acme"]["failures"], 1)
        self.assertIsNone(rows["personio:acme"]["last_success_at"])
        self.assertEqual(rows["lever:acme"]["label"], "fresh")
        self.assertTrue(any(r["label"] == "never_run"
                            for r in out["sources"]), out)

    def test_cadence_status_slots_last_next_pause(self):
        store = self.srv.ctx.db.store
        store.add_scan_run({
            "source": "discovery", "status": "ok",
            "started_at": hours_ago(1), "found_count": 3})
        out = self.ok("cadence_status")
        names = {s["name"] for s in out["slots"]}
        self.assertTrue({"hunt", "pipeline", "digest",
                         "self_improve"} <= names, out)
        hunt = next(s for s in out["slots"] if s["name"] == "hunt")
        self.assertTrue(hunt["last_at"])
        self.assertTrue(hunt["next_at"])
        self.assertIn("paused", hunt)
        self.assertIn("hunt", out["line"])


class HonestCountsAlertsTest(AddendumCase):
    def test_counts_reconcile_discarded_apart(self):
        keep = self.save_job(company="Keepco")
        gone = self.save_job(company="Goneco")
        self.ok("discard_handoff_role", {
            "job_id": gone, "reason": "CAPTCHA challenge"})
        state = self.ok("get_workflow_state")
        counts = state["honest_counts"]
        self.assertEqual(counts["total"], 2)
        self.assertEqual(counts["discarded"], 1)
        self.assertEqual(
            counts["total"],
            counts["pending"] + counts["approved_live"]
            + counts["discarded"] + counts["applied"]
            + counts["skipped"] + counts["other"])
        self.assertIn("1 discarded", counts["line"])
        self.assertTrue(counts["reconciles"])
        self.assertEqual([j["id"] for j in
                          state["awaiting_approval"]], [keep])

    def test_alert_block_names_due_deferred_failed(self):
        state = self.ok("get_workflow_state")
        block = state["pending_notifications"]
        for key in ("pending_due", "pending_deferred",
                    "pending_total", "failed", "sent", "suppressed"):
            self.assertIn(key, block)

    def test_tools_list_is_69_with_phase0_read_tools(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        tools = response["result"]["tools"]
        self.assertEqual(len(tools), 69)
        names = {t["name"] for t in tools}
        self.assertTrue({"gate_explain", "source_diagnostics",
                         "cadence_status"} <= names)
        user_only = [t for t in tools
                     if t.get("annotations", {}).get("userOnly")]
        self.assertEqual(len(user_only), 9)


if __name__ == "__main__":
    unittest.main()
