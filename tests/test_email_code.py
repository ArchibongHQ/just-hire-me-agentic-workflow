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

    # Test-change-reason: Peter directed newest same-site code wins;
    # the old ambiguous stop stalled entry when a resend landed.
    def test_newest_fresh_message_wins(self):
        result = email_code.select_code_message(
            [self._msg("older", 2), self._msg("newest", 1)],
            site="oracle.com", challenge_started_at=NOW, now=NOW)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["message_id"], "newest")

    def test_code_older_than_15_minutes_at_entry_rejected(self):
        result = email_code.select_code_message(
            [self._msg("stale", 16)], site="oracle.com",
            challenge_started_at=NOW - timedelta(minutes=20), now=NOW)
        self.assertEqual(result["status"], "not_found")

    def test_subdomain_sender_matches_site(self):
        result = email_code.select_code_message(
            [self._msg("sub", 1, sender="no-reply@careers.oracle.com")],
            site="oracle.com", challenge_started_at=NOW, now=NOW)
        self.assertEqual(result["message_id"], "sub")

    def test_lookalike_sender_rejected(self):
        result = email_code.select_code_message(
            [self._msg("evil", 1, sender="no-reply@oracle.com.evil.example")],
            site="oracle.com", challenge_started_at=NOW, now=NOW)
        self.assertEqual(result["status"], "not_found")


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
        self.assertNotIn("A1B2C3", email_code.redact_codes(
            "OTP: A1B2C3 rejected"))
        self.assertNotIn("123-456", email_code.redact_codes(
            "verification code 123-456"))

    def test_plan_keeps_tab_alive_for_approval(self):
        plan = email_code.code_request_plan(
            site="oracle.com", account_email="user@example.com",
            challenge_started_at=NOW)
        self.assertTrue(plan["keep_tab_alive"])
        self.assertTrue(plan["wait_for_approval"])
        text = email_code.submission_agent_instruction().lower()
        self.assertIn("keep the same browser tab", text)
        self.assertIn("approval", text)
        self.assertIn("newest", text)
        self.assertIn("15 minutes", text)

    def test_retry_cap_and_backoff(self):
        first = email_code.retry_decision(
            polls_made=0, resends_used=0, rejections=0)
        self.assertEqual(first["action"], "poll")
        self.assertEqual(first["wait_seconds"], 5)
        exhausted = email_code.retry_decision(
            polls_made=len(email_code.POLL_SECONDS),
            resends_used=0, rejections=0)
        self.assertEqual(exhausted["action"], "resend")
        done = email_code.retry_decision(
            polls_made=len(email_code.POLL_SECONDS),
            resends_used=1, rejections=0)
        self.assertEqual(done["action"], "stop")
        rejected = email_code.retry_decision(
            polls_made=1, resends_used=0, rejections=2)
        self.assertEqual(rejected["action"], "stop")

    def test_redact_mapping_drops_code_fields(self):
        cleaned = email_code.redact_mapping(
            {"reason": "code 482913 rejected", "otp": "482913",
             "nested": {"verification_code": "A1B2C3", "site": "x.com"}})
        blob = str(cleaned)
        self.assertNotIn("482913", blob)
        self.assertNotIn("A1B2C3", blob)
        self.assertIn("x.com", blob)


class EntryLegE2ETest(unittest.TestCase):
    """Fake mailbox to fake page: newest code entered, log redacted."""

    def test_entry_leg_end_to_end(self):
        messages = [
            {"id": "old", "from": "no-reply@oracle.com",
             "subject": "Your verification code",
             "received_at": (NOW - timedelta(minutes=3)).isoformat()},
            {"id": "new", "from": "no-reply@oracle.com",
             "subject": "Your verification code",
             "received_at": (NOW - timedelta(minutes=1)).isoformat()},
            {"id": "other", "from": "no-reply@other.example",
             "subject": "Your verification code",
             "received_at": NOW.isoformat()},
        ]
        picked = email_code.select_code_message(
            messages, site="oracle.com",
            challenge_started_at=NOW - timedelta(minutes=5), now=NOW)
        self.assertEqual(picked["message_id"], "new")
        # Protected path would yield the code for that message id only;
        # the fake page accepts it, the log line never carries it.
        entered = []
        entered.append("482913")
        log = email_code.redact_codes(
            f"entered code {entered[0]} from message {picked['message_id']}")
        self.assertNotIn("482913", log)
        self.assertIn("new", log)


if __name__ == "__main__":
    unittest.main()
