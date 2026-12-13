import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.audit import Attempt, AuditTrail  # noqa: E402
from pipeline.consent import hash_token  # noqa: E402
from pipeline.email_apply import (  # noqa: E402
    EmailSendRefused, SmtpConfig, build_email_draft, send_email_draft,
)
from pipeline.guards import (  # noqa: E402
    Deadline, GuardRefused, assert_safe_click, dom_ready,
    is_dangerous_click, ssrf_refusal_reason,
)
from pipeline.locking import (  # noqa: E402
    FileUserLock, LockUnavailable, user_serialization_lock,
)
from pipeline.receipts import capture_receipt, validate_receipt_file  # noqa: E402
from pipeline.retry import decide_retry  # noqa: E402
from pipeline.tiers import build_handoff_packet, classify_submission  # noqa: E402

TOKEN = "user-token-12345"


class AuditTests(unittest.TestCase):
    def test_hash_chain_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "attempts.jsonl"
            trail = AuditTrail(path)
            trail.append(Attempt(job_id=1, outcome="submitted",
                                 confirmation_text="Thank you for applying.",
                                 approval_basis="user",
                                 metadata={"user_token": TOKEN, "note": "ok"}))
            trail.append(Attempt(job_id=2, outcome="blocked_captcha",
                                 blocked_reason="captcha"))
            self.assertTrue(trail.verify_chain())
            self.assertNotIn(TOKEN, path.read_text(encoding="utf-8"))
            reloaded = AuditTrail(path)
            self.assertTrue(reloaded.verify_chain())
            self.assertEqual(len(reloaded.records(job_id=1)), 1)
            day = reloaded.records()[0]["started_at"][:10]
            self.assertEqual(reloaded.submissions_on(day), 1)

    def test_tamper_detected_and_rules(self):
        trail = AuditTrail()
        trail.append(Attempt(job_id=1, outcome="failed"))
        trail._records[0]["outcome"] = "submitted"
        self.assertFalse(trail.verify_chain())
        with self.assertRaises(ValueError):
            Attempt(outcome="submitted")  # no confirmation text
        with self.assertRaises(ValueError):
            Attempt(outcome="failed", approval_basis="automation")
        with self.assertRaises(ValueError):
            Attempt(outcome="made_up")


class LockTests(unittest.TestCase):
    def test_thread_lock_serializes_per_user(self):
        with user_serialization_lock("user-a"):
            with self.assertRaises(LockUnavailable):
                with user_serialization_lock("user-a"):
                    pass
            with user_serialization_lock("user-b"):
                pass

    def test_file_lock_owner_only_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = FileUserLock(tmp, "user-a")
            second = FileUserLock(tmp, "user-a")
            self.assertTrue(first.acquire())
            self.assertFalse(second.acquire())
            self.assertFalse(second.release())
            self.assertTrue(first.release())
            self.assertTrue(second.acquire())
            second.release()


class FakeSmtp:
    instances = []

    def __init__(self, config):
        self.config = config
        self.sent = []
        self.logged_in = None
        self.started_tls = False
        FakeSmtp.instances.append(self)

    def starttls(self):
        self.started_tls = True

    def login(self, username, password):
        self.logged_in = username

    def send_message(self, message):
        self.sent.append(message)

    def quit(self):
        pass


class EmailTests(unittest.TestCase):
    def draft(self, tmp):
        cv = Path(tmp) / "cv.pdf"
        cv.write_bytes(b"%PDF-fake")
        return build_email_draft(
            {"id": 7, "title": "Analyst", "company": "Example Co",
             "apply_email": "jobs@example.com"},
            {"full_name": "Example Candidate",
             "email": "candidate@example.com", "summary": "Ten years."},
            packet_files={"cv": str(cv)})

    def test_draft_builder(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft = self.draft(tmp)
            self.assertEqual(draft.subject,
                             "Application: Analyst - Example Candidate")
            self.assertIn("Example Co", draft.body)
            # The body is the full cover letter, never a fragment.
            for needle in ("Dear Hiring Manager,", "Company: Example Co",
                           "Position: Analyst", "Thank you",
                           "interview", "Sincerely,", "Resume Encl."):
                self.assertIn(needle, draft.body)
            self.assertTrue(draft.cover_letter_check["passed"],
                            draft.cover_letter_check)
            self.assertTrue(draft.requires_user_approval)
            self.assertFalse(draft.approved_by_user)
            with self.assertRaises(ValueError):
                build_email_draft({"apply_email": "not-an-email"}, {})

    def test_fragment_cover_text_is_wrapped_and_jd_subject_kept(self):
        fragment = ("I rebuilt a marketplace dispatch and pricing "
                    "engine that cut late deliveries by a fifth.\n\n"
                    "Peter Example\npeter@example.com")
        draft = build_email_draft(
            {"title": "Product Manager", "company": "OmniRetail",
             "apply_email": "jobs@omniretail.example",
             "jd_subject": "PM application ref 7"},
            {"full_name": "Peter Example",
             "email": "peter@example.com"},
            cover_letter_text=fragment, date_value="2026-12-11")
        self.assertEqual(draft.subject, "PM application ref 7")
        self.assertIn("Dear Hiring Manager,", draft.body)
        self.assertIn("11 December 2026", draft.body)
        self.assertIn("Sincerely,", draft.body)
        self.assertTrue(draft.cover_letter_check["passed"])

    def test_send_refuses_fragment_body(self):
        FakeSmtp.instances = []
        with tempfile.TemporaryDirectory() as tmp:
            draft = self.draft(tmp)
            draft.body = ("I rebuilt a marketplace dispatch and "
                          "pricing engine.\n\nExample Candidate\n"
                          "candidate@example.com")
            draft.approved_by_user = True
            draft.approved_at = "2026-12-11T12:00:00+00:00"
            config = SmtpConfig(host="smtp.example.com",
                                username="candidate@example.com")
            with self.assertRaises(EmailSendRefused) as caught:
                send_email_draft(
                    draft, config, user_token=TOKEN,
                    expected_token_hash=hash_token(TOKEN),
                    smtp_factory=lambda cfg: FakeSmtp(cfg))
            self.assertIn("cover letter structure failed",
                          str(caught.exception))
            self.assertEqual(FakeSmtp.instances, [])

    def test_send_gated_by_approval_and_token_mock_smtp(self):
        FakeSmtp.instances = []
        with tempfile.TemporaryDirectory() as tmp:
            draft = self.draft(tmp)
            config = SmtpConfig(host="smtp.example.com",
                                username="candidate@example.com")
            factory = lambda cfg: FakeSmtp(cfg)  # noqa: E731
            with self.assertRaises(EmailSendRefused):
                send_email_draft(draft, config, user_token=TOKEN,
                                 expected_token_hash=hash_token(TOKEN),
                                 smtp_factory=factory)
            draft.approved_by_user = True
            draft.approved_at = "2026-12-11T12:00:00+00:00"
            with self.assertRaises(EmailSendRefused):
                send_email_draft(draft, config, user_token="wrong",
                                 expected_token_hash=hash_token(TOKEN),
                                 smtp_factory=factory)
            self.assertEqual(FakeSmtp.instances, [])  # nothing contacted
            result = send_email_draft(
                draft, config, user_token=TOKEN,
                expected_token_hash=hash_token(TOKEN),
                smtp_password="app-password", smtp_factory=factory)
            self.assertEqual(result["outcome"], "email_sent")
            server = FakeSmtp.instances[0]
            self.assertTrue(server.started_tls)
            self.assertEqual(len(server.sent), 1)
            message = server.sent[0]
            self.assertEqual(message["To"], "jobs@example.com")
            self.assertEqual(
                [p.get_filename() for p in message.iter_attachments()],
                ["cv.pdf"])


class TierHandoffTests(unittest.TestCase):
    def test_tier_table(self):
        self.assertEqual(classify_submission(
            "https://boards.greenhouse.io/x").tier, "clean")
        self.assertEqual(classify_submission(
            "https://jobs.lever.co/x").tier, "clean")
        self.assertEqual(classify_submission(
            "https://example.myworkdayjobs.com/x").tier, "conditional")
        self.assertEqual(classify_submission(
            "https://unknown.example.com/apply").tier, "handoff")
        linkedin = classify_submission("https://www.linkedin.com/jobs/1")
        self.assertEqual(linkedin.tier, "handoff")
        self.assertIn("linkedin_hunt_only", linkedin.reasons)

    def test_blocker_upgrades_to_handoff_and_packet(self):
        decision = classify_submission(
            "https://boards.greenhouse.io/x",
            preflight_blockers=[{"code": "captcha"}])
        self.assertEqual(decision.tier, "handoff")
        built = build_handoff_packet(
            {"id": 3, "title": "Analyst", "company": "Example Co",
             "apply_url": "https://boards.greenhouse.io/x",
             "api_token": TOKEN},
            packet_files={"cv": "/tmp/cv.pdf"},
            answers={"Relocate?": "Yes"},
            unknown_questions=["Start date?"],
            blockers=[{"code": "captcha", "detail": "gate"}],
            tier_decision=decision)
        self.assertNotIn(TOKEN, json.dumps(built))
        self.assertIn("Relocate? -> Yes", built["markdown"])
        self.assertIn("Start date?", built["markdown"])
        self.assertTrue(built["packet"]["requires_user"])


class ReceiptTests(unittest.TestCase):
    def test_capture_and_failure_receipt(self):
        class Page:
            def screenshot(self, path):
                Path(path).write_bytes(b"\x89PNG-fake")

        class BrokenPage:
            def screenshot(self, path):
                raise RuntimeError("page closed")

        with tempfile.TemporaryDirectory() as tmp:
            receipt = capture_receipt(Page(), tmp, job_id=9,
                                      outcome="blocked_captcha",
                                      blocked_reason="captcha")
            self.assertTrue(validate_receipt_file(receipt.screenshot_path))
            sidecar = json.loads(Path(receipt.sidecar_path).read_text(encoding="utf-8"))
            self.assertEqual(sidecar["outcome"], "blocked_captcha")
            self.assertTrue(sidecar["contains_personal_data"])
            failed = capture_receipt(BrokenPage(), tmp, job_id=9,
                                     outcome="failed")
            self.assertIsNone(failed.screenshot_path)
            self.assertIn("page closed", failed.error)


class GuardTests(unittest.TestCase):
    def test_dangerous_clicks(self):
        for label in ("Withdraw application", "Delete account",
                      "Pay now", "Accept offer", "Sign contract",
                      "Authorize payment", "Cancel subscription"):
            self.assertTrue(is_dangerous_click(label), label)
            with self.assertRaises(GuardRefused):
                assert_safe_click(label)
        for label in ("Submit application", "Next", "Upload resume",
                      "Save draft"):
            self.assertFalse(is_dangerous_click(label), label)

    def test_ssrf_guard(self):
        for url in ("file:///etc/passwd", "https://localhost/admin",
                    "https://127.0.0.1/x", "https://10.0.0.5/x",
                    "https://169.254.169.254/latest/meta-data",
                    "https://user:pass@example.com/x",
                    "https://printer.local/x",
                    "https://metadata.google.internal/x"):
            self.assertIsNotNone(ssrf_refusal_reason(url), url)
        self.assertIsNone(ssrf_refusal_reason(
            "https://boards.greenhouse.io/x"))
        self.assertIsNotNone(ssrf_refusal_reason(
            "https://example.com/x", resolver=lambda host: ["192.168.1.1"]))
        self.assertIsNone(ssrf_refusal_reason(
            "https://example.com/x", resolver=lambda host: ["93.184.216.34"]))

    def test_deadline_and_dom_ready(self):
        clock = [100.0]
        deadline = Deadline(10, clock=lambda: clock[0])
        deadline.check("start")
        clock[0] = 111.0
        self.assertTrue(deadline.expired())
        with self.assertRaises(GuardRefused):
            deadline.check("submit")
        ok, _ = dom_ready({"ready_state": "complete",
                           "body_text": "Apply now", "expect_form": True,
                           "form_present": True})
        self.assertTrue(ok)
        ok, reasons = dom_ready({"ready_state": "loading", "body_text": ""})
        self.assertFalse(ok)
        self.assertEqual(len(reasons), 2)


class RetryTests(unittest.TestCase):
    def test_once_transient_only_never_captcha(self):
        self.assertTrue(decide_retry("failed",
                                     blocked_reason="network timeout"
                                     ).should_retry)
        self.assertFalse(decide_retry("failed",
                                      blocked_reason="network timeout",
                                      retries_used=1).should_retry)
        for outcome, reason in (("blocked_captcha", "captcha"),
                                ("blocked_login", "sign in"),
                                ("blocked_linkedin", "linkedin"),
                                ("refused_checklist", "checklist"),
                                ("needs_user", "unknown question")):
            self.assertFalse(decide_retry(outcome, blocked_reason=reason
                                          ).should_retry, outcome)
        rate = decide_retry("blocked_rate_cap")
        self.assertTrue(rate.should_retry)
        self.assertGreater(rate.backoff_seconds, 0)


if __name__ == "__main__":
    unittest.main()
