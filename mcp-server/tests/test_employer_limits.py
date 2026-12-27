"""Employer limit guard through the MCP server paths.

Auto approve, tailoring, and sending all stop at the configured
limit. The role stays queued with a label naming the employer, the
open count, and the opening date. No config means no change.
Fictional data only; dates are relative to today so the rolling
window and the rejection pause are exercised as shipped.
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent
sys.path.insert(0, str(SERVER_DIR))

import server  # noqa: E402

TOKEN = "test-token"
USER = {"user_token": TOKEN, "user_initiated": True}
JD = ("Worldwide remote role. Own the roadmap, ship with "
      "stakeholders, move metrics and show shipped work. " * 3)
LIMITS = [{"employer": "Checkr", "max_open": 3, "window_days": 30,
           "rejection_pause_days": 30}]


def days_ago(count):
    return (datetime.now(timezone.utc).date()
            - timedelta(days=count)).isoformat()


class EmployerLimitCase(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("JAW_RUNNER")
        os.environ["JAW_RUNNER"] = "off"
        tmp = tempfile.mkdtemp(prefix="jaw-limits-")
        self.srv = server.build_server(
            db_path=str(Path(tmp) / "test.db"), user_token=TOKEN)
        self.ok("update_profile", {"profile": {
            "name": "Alex Example", "email": "alex@example.com",
            "home_country": "Nigeria", "regions": ["EMEA", "Africa"],
            "preferred_title": "Product Manager",
            "master_resume": "Alex Example\nProduct Manager\n"
                             "Shipped roadmap work with stakeholders.\n",
            "whitelist": ["Product Manager"],
            "blacklist": ["gambling"]}})

    def tearDown(self):
        if self._old is None:
            os.environ.pop("JAW_RUNNER", None)
        else:
            os.environ["JAW_RUNNER"] = self._old

    def call(self, name, args=None):
        response = self.srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}})
        result = response["result"]
        text = result["content"][0]["text"]
        return result["isError"], text

    def ok(self, name, args=None):
        is_error, text = self.call(name, args)
        self.assertFalse(is_error, f"{name}: {text}")
        return json.loads(text)

    def set_limits(self, limits=LIMITS):
        return self.ok("update_profile", {"profile": {
            "employer_application_limits": limits}})

    def save(self, title, company="Checkr", **overrides):
        job = {"title": title, "company": company,
               "location": "Remote", "source": "greenhouse",
               "url": "https://boards.greenhouse.io/"
                      + company.lower().replace(" ", "")
                      + "/jobs/" + title.replace(" ", "-").lower(),
               "description": JD, "fit_score": 90,
               "date_posted": days_ago(0)}
        job.update(overrides)
        saved = self.ok("save_discovered_jobs", {"jobs": [job]})
        self.assertEqual(saved["saved_count"], 1, saved)
        return saved["saved"][0]["id"]

    def mark_receipted(self, job_id, applied_days_ago=5, **fields):
        job = self.srv.ctx.db.get_job(job_id)
        job.update({"status": "applied", "workflow_stage": "applied",
                    "applied_at": days_ago(applied_days_ago),
                    "confirmation_text": "Application received"})
        job.update(fields)
        self.srv.ctx.db.update_job(job)

    def seed_open(self, count=3, company="Checkr"):
        ids = []
        for index in range(count):
            job_id = self.save(f"Open Role {index}", company=company)
            self.mark_receipted(job_id, applied_days_ago=5 + index)
            ids.append(job_id)
        return ids

    def enable_auto(self):
        self.ok("set_automatic_applications",
                {**USER, "settings": {"enabled": True}})


class TestAutoApproveBlocked(EmployerLimitCase):
    def test_drive_workflow_queues_instead_of_approving(self):
        self.set_limits()
        self.seed_open(3)
        candidate = self.save("Candidate Role")
        self.enable_auto()
        result = self.ok("drive_workflow")
        automatic = result["automatic_applications"]
        self.assertNotIn(candidate, automatic["auto_approved_job_ids"])
        queued = automatic.get("employer_limit_queued") or []
        self.assertEqual([row["job_id"] for row in queued], [candidate])
        self.assertIn("Checkr", queued[0]["label"])
        self.assertIn("3 open", queued[0]["label"])
        stored = self.srv.ctx.db.get_job(candidate)
        self.assertEqual(server.job_status(stored), "awaiting_approval")
        self.assertIn("Queued", stored.get("blocked_reason") or "")
        self.assertIn("Checkr", stored.get("blocked_reason") or "")
        self.assertEqual(result["tailored"], [])

    def test_no_config_drive_workflow_unchanged(self):
        self.seed_open(4)
        candidate = self.save("Candidate Role")
        self.enable_auto()
        result = self.ok("drive_workflow")
        self.assertIn(candidate,
                      result["automatic_applications"]
                      ["auto_approved_job_ids"])

    def test_other_employer_auto_approves(self):
        self.set_limits()
        self.seed_open(3)
        candidate = self.save("Candidate Role", company="Acme")
        self.enable_auto()
        result = self.ok("drive_workflow")
        self.assertIn(candidate,
                      result["automatic_applications"]
                      ["auto_approved_job_ids"])


class TestTailorBlocked(EmployerLimitCase):
    def approve(self, job_id):
        job = self.srv.ctx.db.get_job(job_id)
        job.update({"status": "approved", "workflow_stage": "approved",
                    "decided_by": "user"})
        self.srv.ctx.db.update_job(job)

    def test_prepare_packet_refused_at_limit(self):
        self.set_limits()
        self.seed_open(3)
        candidate = self.save("Candidate Role")
        self.approve(candidate)
        is_error, text = self.call("prepare_packet",
                                   {"job_id": candidate})
        self.assertTrue(is_error)
        self.assertIn("Queued", text)
        self.assertIn("Checkr", text)
        self.assertIn("3 open", text)
        stored = self.srv.ctx.db.get_job(candidate)
        self.assertIn("Checkr", stored.get("blocked_reason") or "")

    def test_save_packet_refused_at_limit(self):
        self.set_limits()
        self.seed_open(3)
        candidate = self.save("Candidate Role")
        self.approve(candidate)
        is_error, text = self.call("save_packet", {
            "job_id": candidate,
            "tailored_resume": "Alex Example\nProduct Manager\n",
            "cover_letter": "Dear team, I shipped roadmap work.\n"})
        self.assertTrue(is_error)
        self.assertIn("Checkr", text)

    def test_rejection_pause_blocks_tailoring_then_ends(self):
        self.set_limits()
        rejected = self.save("Rejected Role")
        self.mark_receipted(
            rejected, applied_days_ago=40,
            workflow_stage="rejected",
            latest_word="Rejection received",
            latest_word_date=days_ago(2))
        candidate = self.save("Candidate Role")
        self.approve(candidate)
        is_error, text = self.call("prepare_packet",
                                   {"job_id": candidate})
        self.assertTrue(is_error)
        self.assertIn("Checkr", text)
        # The pause ends 30 days after the rejection date. Move the
        # recorded rejection back past the pause and tailoring runs.
        job = self.srv.ctx.db.get_job(rejected)
        job["latest_word_date"] = days_ago(31)
        self.srv.ctx.db.update_job(job)
        result = self.ok("prepare_packet", {"job_id": candidate})
        self.assertIn("packet_id", result)


class TestSubmitBlocked(EmployerLimitCase):
    def test_submit_all_ready_queues_at_limit(self):
        candidate = self.save("Candidate Role")
        job = self.srv.ctx.db.get_job(candidate)
        job.update({"status": "approved", "workflow_stage": "approved",
                    "decided_by": "user"})
        self.srv.ctx.db.update_job(job)
        packet = self.ok("prepare_packet", {"job_id": candidate})
        self.ok("decide_packet", {**USER,
                                  "packet_id": packet["packet_id"],
                                  "decision": "approved"})
        # The limit arrives after tailoring: three receipted open
        # applications now sit inside the window.
        self.set_limits()
        self.seed_open(3)
        result = self.ok("submit_all_ready")
        self.assertEqual(result["results"], [])
        queued = result.get("employer_limit_queued") or []
        self.assertEqual([row["job_id"] for row in queued], [candidate])
        self.assertIn("Checkr", queued[0]["label"])
        stored = self.srv.ctx.db.get_job(candidate)
        self.assertIn("Checkr", stored.get("blocked_reason") or "")
        # One role at a time: a direct request is queued too.
        direct = self.ok("request_submission", {"job_id": candidate})
        self.assertEqual(direct["outcome"], "queued_employer_limit")
        self.assertIn("Checkr", direct["label"])


class TestConfigValidation(EmployerLimitCase):
    def test_invalid_limits_refused_and_not_stored(self):
        is_error, text = self.call("update_profile", {"profile": {
            "employer_application_limits": [
                {"employer": "Checkr", "max_open": -1,
                 "window_days": 30, "rejection_pause_days": 30}]}})
        self.assertTrue(is_error)
        self.assertIn("employer", text.lower())
        stored = self.srv.ctx.db.get_setting(
            "employer_application_limits", None)
        self.assertIn(stored, (None, []))


if __name__ == "__main__":
    unittest.main()
