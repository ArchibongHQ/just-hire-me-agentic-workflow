"""Email verification code step during submission.

The submission agent must check the user's mailbox for a code the
apply site just sent, enter it through the protected path, and never
log, store or report the code itself.
"""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "runner"))

from pipeline import email_code
from pipeline.dispatch import plan_dispatch
import submit as runner

NOW = datetime(2026, 12, 14, 10, 23, tzinfo=timezone.utc)


class InstructionTest(unittest.TestCase):
    def test_instruction_covers_mailbox_and_protection(self):
        text = email_code.submission_agent_instruction(
            site="oracle.com", account_email="user@example.com")
        low = text.lower()
        self.assertIn("check the mailbox", low)
        self.assertIn("oracle.com", low)
        self.assertIn("user@example.com", low)
        self.assertIn("never log", low)
        self.assertIn("never store", low)
        self.assertIn("resend", low)
        self.assertIn("password reset", low)
        self.assertIn("captcha", low)

    def test_dispatch_assignment_carries_instruction(self):
        plan = plan_dispatch(
            [{"job_id": 1, "status": "queued",
              "apply_url": "https://oracle.com/apply/1"}],
            {}, now=NOW, cpu_count=4, load1=0)
        assignment = plan["assignments"][0]
        self.assertEqual(assignment["status"], "dispatched")
        self.assertIn("check the mailbox",
                      assignment["agent_instruction"].lower())


class ClassifyTest(unittest.TestCase):
    def test_email_code_challenge(self):
        self.assertEqual(
            email_code.classify_challenge(
                "Enter the verification code we sent to your email"),
            "email_code")

    def test_password_reset_is_not_email_code(self):
        self.assertEqual(
            email_code.classify_challenge(
                "Reset your password with the code we emailed you"),
            "password_reset")

    def test_captcha_still_stops(self):
        self.assertEqual(
            email_code.classify_challenge(
                "Verify you are human. Enter the code from your email"),
            "captcha")

    def test_runner_gate_returns_needs_email_code(self):
        class Page:
            url = "https://oracle.com/apply"

            def content(self):
                return "<html></html>"

            def query_selector(self, _sel):
                return None

        gate = runner._detect_gate(
            Page(), "Enter the verification code sent to your email")
        self.assertEqual(gate[0], "needs_email_code")


class SelectMessageTest(unittest.TestCase):
    def _msg(self, mid, minutes_ago, sender="no-reply@oracle.com",
             subject="Your verification code"):
        return {"id": mid, "from": sender, "subject": subject,
                "received_at": (NOW - timedelta(
                    minutes=minutes_ago)).isoformat()}

    def test_picks_fresh_matching_message_id_only(self):
        result = email_code.select_code_message(
            [self._msg("old", 60), self._msg("fresh", 2)],
            site="oracle.com", challenge_started_at=NOW)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["message_id"], "fresh")
        self.assertNotIn("code", result)

    def test_stale_code_rejected(self):
        result = email_code.select_code_message(
            [self._msg("old", 60)], site="oracle.com",
            challenge_started_at=NOW)
        self.assertEqual(result["status"], "not_found")

    def test_wrong_sender_rejected(self):
        result = email_code.select_code_message(
            [self._msg("x", 1, sender="phish@evil.example")],
            site="oracle.com", challenge_started_at=NOW)
        self.assertEqual(result["status"], "not_found")

    def test_ambiguous_fresh_messages_stop(self):
        result = email_code.select_code_message(
            [self._msg("a", 1), self._msg("b", 2)],
            site="oracle.com", challenge_started_at=NOW)
        self.assertEqual(result["status"], "ambiguous")


class PlanTest(unittest.TestCase):
    def test_plan_limits_resend_and_stops(self):
        plan = email_code.code_request_plan(
            site="oracle.com", account_email="user@example.com",
            challenge_started_at=NOW)
        self.assertEqual(plan["max_resends"], 1)
        self.assertIn("lock", " ".join(plan["stop_conditions"]).lower())
        self.assertIn("rate", " ".join(plan["stop_conditions"]).lower())
        self.assertFalse(plan["store_code"])
        self.assertFalse(plan["log_code"])

    def test_redact_code_from_log_text(self):
        self.assertNotIn("482913", email_code.redact_codes(
            "entered code 482913 for oracle.com"))


if __name__ == "__main__":
    unittest.main()
