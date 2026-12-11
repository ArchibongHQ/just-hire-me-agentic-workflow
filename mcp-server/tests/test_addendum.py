"""Addendum tools: handoff discard and automatic applications."""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import server  # noqa: E402
from test_server import MASTER, TOKEN, USER, hours_ago  # noqa: E402


class AddendumCase(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("JAW_RUNNER")
        os.environ["JAW_RUNNER"] = "off"
        tmp = tempfile.mkdtemp(prefix="jaw-addendum-")
        self.srv = server.build_server(
            db_path=str(Path(tmp) / "test.db"), user_token=TOKEN)
        self.ok("update_profile", {"profile": {
            "name": "Alex Example", "email": "alex@example.com",
            "phone": "+10000000000", "master_resume": MASTER,
            "home_country": "Nigeria"}})

    def tearDown(self):
        if self._old is None:
            os.environ.pop("JAW_RUNNER", None)
        else:
            os.environ["JAW_RUNNER"] = self._old

    def call(self, name, args=None):
        response = self.srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}})
        return response["result"]

    def ok(self, name, args=None):
        result = self.call(name, args)
        self.assertFalse(result["isError"],
                         f"{name}: {result['content'][0]['text']}")
        return json.loads(result["content"][0]["text"])

    def err(self, name, args=None):
        result = self.call(name, args)
        self.assertTrue(result["isError"], f"{name} should fail")
        return result["content"][0]["text"]

    def save_job(self, fit=95, company="Acme", title="Product Manager"):
        saved = self.ok("save_discovered_jobs", {"jobs": [{
            "title": title, "company": company,
            "url": f"https://boards.greenhouse.io/{company.lower()}/1",
            "posted_at": hours_ago(2),
            "description": "Worldwide remote. Product management, "
                           "roadmap, sql, analytics, a/b testing, "
                           "stakeholders, backlog.",
            "fit_score": fit}]})
        return saved["saved"][0]["id"]


class AutomaticApplicationsToolTest(AddendumCase):
    def test_default_off_and_agent_cannot_enable(self):
        job_id = self.save_job()
        state = self.ok("get_automatic_applications")
        self.assertFalse(
            state["automatic_applications"]["enabled"])
        self.err("set_automatic_applications",
                 {"settings": {"enabled": True}})
        self.err("set_automatic_applications",
                 {"settings": {"enabled": True},
                  "user_token": "wrong", "user_initiated": True})
        self.err("update_profile", {"profile": {
            "automatic_applications": {"enabled": True}}})
        drive = self.ok("drive_workflow")
        self.assertFalse(drive["automatic_applications"]["enabled"])
        self.assertEqual(
            drive["automatic_applications"]["auto_approved_job_ids"],
            [])
        workflow = self.ok("get_workflow_state")
        self.assertEqual(
            [j["id"] for j in workflow["awaiting_approval"]], [job_id])

    def test_user_turns_on_preset_auto_tailors_with_audit(self):
        job_id = self.save_job(fit=95)
        weak_id = self.save_job(fit=60, company="Beta")
        saved = self.ok("set_automatic_applications", {
            "settings": {"enabled": True, "fit_threshold": 80,
                         "rings": ["ring1", "ring2"],
                         "daily_limit": 5}, **USER})
        self.assertTrue(saved["automatic_applications"]["enabled"])
        self.assertEqual(
            saved["automatic_applications"]["enabled_by"], "user")
        evaluation = self.ok("evaluate_automatic_application",
                             {"job_id": weak_id})
        self.assertFalse(evaluation["auto_approved"])
        drive = self.ok("drive_workflow")
        self.assertEqual(
            drive["automatic_applications"]["auto_approved_job_ids"],
            [job_id])
        workflow = self.ok("get_workflow_state")
        self.assertEqual(
            [j["id"] for j in workflow["awaiting_approval"]], [weak_id])
        # Auto-tailored and packet auto-approved under the preset;
        # send attempt records runner_not_installed, nothing faked.
        self.assertTrue(any(
            r["job_id"] == job_id
            and r["outcome"] == "runner_not_installed"
            for r in drive["sends"]), drive["sends"])
        events = self.ok("list_jobs")["recent_events"]
        audit = [e for e in events
                 if e["type"] == "automatic_application_approved"]
        self.assertEqual(len(audit), 1)
        metadata = audit[0].get("metadata") or {}
        if isinstance(metadata, str):
            metadata = json.loads(metadata)
        self.assertTrue(metadata["parameter_match"])
        self.assertTrue(all(p["passed"]
                            for p in metadata["parameter_match"]))
        heartbeat = self.ok("send_heartbeat")
        self.assertIn("Automatic applications: ON", heartbeat["digest"])
        # Turning off is the user's call too, and it sticks.
        off = self.ok("set_automatic_applications",
                      {"settings": {"enabled": False}, **USER})
        self.assertFalse(off["automatic_applications"]["enabled"])


class HandoffDiscardToolTest(AddendumCase):
    def test_handoff_outcome_discards_and_digest_names_it(self):
        job_id = self.save_job()
        result = self.ok("save_submission_result", {
            "job_id": job_id, "outcome": "needs_handoff",
            "reason": "CAPTCHA challenge on the apply page"})
        self.assertTrue(result["discarded"])
        self.assertEqual(result["status"], "discarded")
        workflow = self.ok("get_workflow_state")
        self.assertEqual(workflow["discarded_count"], 1)
        self.assertEqual(workflow["awaiting_approval"], [])
        self.assertEqual(
            workflow["sitting_totals"]["active_total"], 0)
        heartbeat = self.ok("send_heartbeat")
        self.assertIn("Discarded (needs handoff)", heartbeat["digest"])
        self.assertIn("CAPTCHA challenge", heartbeat["digest"])
        # Never resubmitted, never re-approved, never tailored.
        self.err("request_submission", {"job_id": job_id})
        self.err("prepare_packet", {"job_id": job_id})
        self.err("set_job_status", {"job_id": job_id,
                                    "decision": "approve", **USER})
        drive = self.ok("drive_workflow")
        self.assertEqual(drive["tailored"], [])

    def test_discard_tool_and_captcha_outcome(self):
        job_id = self.save_job()
        out = self.ok("discard_handoff_role", {
            "job_id": job_id, "reason": "login wall, account needed"})
        self.assertEqual(out["status"], "discarded")
        self.assertIn("login wall", out["digest_line"])
        other = self.save_job(company="Beta")
        result = self.ok("save_submission_result", {
            "job_id": other, "outcome": "captcha",
            "reason": "Turnstile present"})
        self.assertTrue(result["discarded"])


if __name__ == "__main__":
    unittest.main()
