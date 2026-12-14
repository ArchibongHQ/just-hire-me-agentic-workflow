"""Submission-success notification tests (v0.5.0).

Mock only. Fictional data, temp databases, no network: the webhook
tests use a fake opener and a fake sender. Covers enqueue on
success, dedupe on retry, no alert for failed or discarded roles,
backfill and historical suppression, the off toggle, quiet-hours
deferral, drain and mark-sent, webhook failure staying pending,
the deep-link format, and the CLI drain.
"""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "state"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from jaw_state import Store  # noqa: E402
import notifications as notify  # noqa: E402

COMPLETE = {
    "cv_as_sent": "Alex Example. Registered nurse, 6 years.",
    "cover_letter_as_sent": "Dear team, I lead triage. Alex.",
    "screening_qa": [{"question": "Authorised to work?",
                      "answer": "Yes"}],
    "salary_answer": {"value": 95000, "currency": "CAD",
                      "source": "benchmark target"},
    "apply_route": "external_ats",
    "apply_url": "https://boards.example.com/apply/1",
    "submitted_at": "2026-12-12T06:42:00+00:00",
    "confirmation_receipt": "Thank you. Your application has "
                            "been received.",
    "attempt_chain": [{"at": "2026-12-12T06:42:00+00:00",
                       "event": "submitted"}],
}


class NotificationCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "t.db")
        self.store = Store(self.db_path)
        self.store.seed_defaults()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def make_job(self, company="Example Health Network",
                 title="Registered Nurse", **extra):
        job = {"company": company, "title": title,
               "location": "Toronto, Canada", "work_mode": "On-site",
               "fit_score": 88,
               "apply_url": "https://boards.example.com/apply/1"}
        job.update(extra)
        return int(self.store.save_job(job))

    def submit(self, job_id, **overrides):
        evidence = dict(COMPLETE)
        evidence.update(overrides)
        return self.store.record_submission(job_id, evidence)


class TestFormat(unittest.TestCase):
    def test_alert_message_and_deep_link(self):
        job = {"id": 42, "company": "Example Health Network",
               "title": "Registered Nurse",
               "location": "Toronto, Canada", "work_mode": "On-site",
               "fit_score": 88}
        evidence = {"id": 7,
                    "submitted_at": "2026-12-12T06:42:00+00:00",
                    "apply_route": "external_ats",
                    "confirmation_receipt": "Thank you. Your "
                                            "application has been "
                                            "received."}
        message = notify.format_submission_alert(job, evidence)
        self.assertIn("**Application submitted: Registered Nurse at "
                      "Example Health Network**", message)
        self.assertIn("Location: Toronto, Canada (On-site)", message)
        # 06:42 UTC is 07:42 WAT in Africa/Lagos, the default.
        self.assertIn("12 Dec 2026, 07:42 WAT (Africa/Lagos)", message)
        self.assertIn("Route: external ats", message)
        self.assertIn("Fit: 88/100", message)
        self.assertIn('Confirmation: "Thank you.', message)
        self.assertIn("[View submission on tracker]"
                      "(http://localhost:8766/tracker?job=42"
                      "#evidence-7)", message)
        self.assertNotIn(chr(0x2014), message)
        self.assertNotIn(chr(0x2013), message)

    def test_deep_link_without_evidence_and_custom_base(self):
        self.assertEqual(
            notify.tracker_deep_link("https://board.example.com/", 9),
            "https://board.example.com/tracker?job=9")
        self.assertEqual(
            notify.tracker_deep_link("http://localhost:9000", 9, 3),
            "http://localhost:9000/tracker?job=9#evidence-3")

    def test_confirmation_summary_truncates_at_a_word(self):
        text = " ".join(["received"] * 60)
        summary = notify.confirmation_summary(text)
        self.assertLessEqual(len(summary), 243)
        self.assertTrue(summary.endswith("..."))
        self.assertEqual(notify.confirmation_summary("  Short.  "),
                         "Short.")

    def test_settings_validation(self):
        saved = notify.validate_notification_settings({})
        self.assertTrue(saved["enabled"])
        self.assertEqual(saved["channel"], "agent_chat")
        self.assertEqual(saved["timezone"], "Africa/Lagos")
        with self.assertRaises(ValueError):
            notify.validate_notification_settings(
                {"channel": "webhook"})
        with self.assertRaises(ValueError):
            notify.validate_notification_settings(
                {"quiet_hours_start": "22:00"})
        with self.assertRaises(ValueError):
            notify.validate_notification_settings(
                {"quiet_hours_start": "22:00",
                 "quiet_hours_end": "22:00"})
        with self.assertRaises(ValueError):
            notify.validate_notification_settings(
                {"timezone": "Not/AZone"})
        with self.assertRaises(ValueError):
            notify.validate_notification_settings(
                {"tracker_base_url": "ftp://example.com"})

    def test_quiet_hours_wrap_midnight(self):
        late = datetime(2026, 12, 12, 22, 30,
                        tzinfo=timezone.utc)  # 23:30 Lagos
        defer = notify.quiet_hours_defer_until(
            late, "22:00", "07:00", "Africa/Lagos")
        self.assertIsNotNone(defer)
        self.assertEqual(defer.strftime("%Y-%m-%d %H:%M"),
                         "2026-12-13 07:00")
        midday = datetime(2026, 12, 12, 11, 0,
                          tzinfo=timezone.utc)  # 12:00 Lagos
        self.assertIsNone(notify.quiet_hours_defer_until(
            midday, "22:00", "07:00", "Africa/Lagos"))


class TestOutbox(NotificationCase):
    def test_enqueue_on_success_and_drain_mark_sent(self):
        job_id = self.make_job()
        result = self.submit(job_id)
        note = result["notification"]
        self.assertEqual(note["status"], "pending")
        self.assertEqual(note["channel"], "agent_chat")
        self.assertIn("/tracker?job=%d#evidence-" % job_id,
                      note["payload"]["tracker_url"])
        pending = self.store.list_pending_notifications()
        self.assertEqual([n["id"] for n in pending], [note["id"]])
        sent = self.store.mark_notification_sent(note["id"])
        self.assertEqual(sent["status"], "sent")
        self.assertTrue(sent["sent_at"])
        self.assertEqual(self.store.list_pending_notifications(), [])

    def test_dedupe_retry_never_double_notifies(self):
        job_id = self.make_job()
        result = self.submit(job_id)
        again = self.store.enqueue_submission_notification(
            result["job"], result["evidence"])
        self.assertEqual(again["id"], result["notification"]["id"])
        self.assertEqual(len(self.store.list_notifications()), 1)
        sent = self.store.mark_notification_sent(again["id"])
        resent = self.store.mark_notification_sent(again["id"])
        self.assertEqual(resent["attempts"], sent["attempts"])
        # The unique constraint is the hard guarantee underneath.
        conn = sqlite3.connect(self.db_path)
        with self.assertRaises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO notification_outbox(evidence_id, job_id,"
                " status, channel, payload, created_at) VALUES "
                "(?, ?, 'pending', 'agent_chat', '{}', 'now')",
                (result["evidence"]["id"], job_id))
        conn.close()

    def test_no_confirmation_no_alert(self):
        job_id = self.make_job()
        record = self.store.record_submission_evidence(
            job_id, {"confirmation_receipt": ""},
            allow_incomplete=True)
        self.assertIsNone(
            self.store.get_notification_for_evidence(record["id"]))
        self.assertEqual(self.store.list_notifications(), [])

    def test_discarded_never_notifies_as_success(self):
        job_id = self.make_job()
        self.store.discard_job(job_id, "CAPTCHA wall")
        record = self.store.record_submission_evidence(
            job_id, dict(COMPLETE), allow_incomplete=True)
        note = self.store.get_notification_for_evidence(record["id"])
        self.assertEqual(note["status"], "suppressed")
        self.assertIn("discarded", note["suppressed_reason"])
        self.assertEqual(self.store.list_pending_notifications(), [])

    def test_discard_suppresses_a_pending_alert(self):
        job_id = self.make_job()
        result = self.submit(job_id)
        self.assertEqual(result["notification"]["status"], "pending")
        self.store.discard_job(job_id, "needs handoff")
        note = self.store.get_notification(result["notification"]["id"])
        self.assertEqual(note["status"], "suppressed")

    def test_backfill_evidence_is_suppressed(self):
        job_id = self.make_job()
        self.store.update_job(
            job_id, status="applied", applied_at="2026-12-01T09:00:00Z",
            confirmation_text="Application received.",
            application_method="external_ats")
        result = self.store.backfill_submission_evidence()
        self.assertEqual(result["created"], 1)
        notes = self.store.list_notifications()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["status"], "suppressed")
        self.assertIn("backfill", notes[0]["suppressed_reason"])
        self.assertEqual(self.store.list_pending_notifications(), [])
        # Idempotent: a second backfill adds nothing.
        self.store.backfill_submission_evidence()
        self.store.backfill_notification_outbox()
        self.assertEqual(len(self.store.list_notifications()), 1)

    def test_historical_source_suppressed(self):
        job_id = self.make_job()
        result = self.submit(job_id, source="backfill")
        self.assertEqual(result["notification"]["status"],
                         "suppressed")
        self.assertEqual(self.store.list_pending_notifications(), [])

    def test_toggle_off_enqueues_suppressed_with_reason(self):
        self.store.set_notification_settings({"enabled": False})
        job_id = self.make_job()
        result = self.submit(job_id)
        note = result["notification"]
        self.assertEqual(note["status"], "suppressed")
        self.assertIn("switched off", note["suppressed_reason"])
        self.assertEqual(self.store.list_pending_notifications(), [])
        with self.assertRaises(ValueError):
            self.store.mark_notification_sent(note["id"])

    def test_quiet_hours_defer_not_drop(self):
        self.store.set_notification_settings(
            {"quiet_hours_start": "22:00", "quiet_hours_end": "07:00"})
        job_id = self.make_job()
        result = self.submit(job_id)
        note = result["notification"]
        # Enqueued whenever the test runs; drive the clock by hand
        # from the real enqueue date, never a fixed calendar date.
        now = datetime.now(timezone.utc)
        late = now.replace(hour=22, minute=30, second=0,
                           microsecond=0)
        if late <= now:
            late += timedelta(days=1)  # 23:30 Lagos
        self.assertEqual(
            self.store.list_pending_notifications(now=late), [])
        held = self.store.list_pending_notifications(
            now=late, include_deferred=True)
        self.assertEqual([n["id"] for n in held], [note["id"]])
        morning = late + timedelta(hours=9)  # 08:30 Lagos
        due = self.store.list_pending_notifications(now=morning)
        self.assertEqual([n["id"] for n in due], [note["id"]])
        self.assertEqual(
            self.store.get_notification(note["id"])["status"],
            "pending")

    def test_one_alert_per_submission_never_batched(self):
        ids = []
        for i in range(3):
            job_id = self.make_job(
                company=f"Example Co {i}", title=f"Nurse {i}",
                apply_url=f"https://boards.example.com/apply/{i}")
            ids.append(self.submit(
                job_id,
                apply_url=f"https://boards.example.com/apply/{i}")
                ["notification"]["id"])
        pending = self.store.list_pending_notifications()
        self.assertEqual([n["id"] for n in pending], ids)
        for note in pending:
            self.assertIn("[View submission on tracker]",
                          note["payload"]["message"])

    def test_settings_round_trip_and_timezone(self):
        saved = self.store.set_notification_settings({
            "channel": "webhook",
            "webhook_url": "https://hooks.example.com/alerts",
            "tracker_base_url": "https://board.example.com"})
        self.assertEqual(saved["channel"], "webhook")
        self.assertEqual(
            self.store.get_setting("tracker_base_url"),
            "https://board.example.com")
        job_id = self.make_job()
        result = self.submit(job_id)
        self.assertEqual(result["notification"]["channel"], "webhook")
        self.assertTrue(result["notification"]["payload"]
                        ["tracker_url"].startswith(
                            "https://board.example.com/tracker?job="))
        with self.assertRaises(ValueError):
            self.store.set_notification_settings(
                {"channel": "carrier_pigeon"})


class TestWebhook(NotificationCase):
    def setUp(self):
        super().setUp()
        self.store.set_notification_settings({
            "channel": "webhook",
            "webhook_url": "https://hooks.example.com/alerts"})

    def test_webhook_success_marks_sent(self):
        job_id = self.make_job()
        note = self.submit(job_id)["notification"]
        seen = {}

        def sender(url, payload):
            seen["url"] = url
            seen["payload"] = payload
            return {"ok": True, "status": 200}

        result = self.store.attempt_webhook_delivery(
            note["id"], sender=sender)
        self.assertTrue(result["ok"])
        self.assertEqual(seen["url"],
                         "https://hooks.example.com/alerts")
        self.assertIn("tracker_url", seen["payload"])
        self.assertEqual(result["notification"]["status"], "sent")
        self.assertEqual(result["notification"]["channel"], "webhook")

    def test_webhook_failure_stays_pending_with_attempts(self):
        job_id = self.make_job()
        note = self.submit(job_id)["notification"]
        result = self.store.attempt_webhook_delivery(
            note["id"],
            sender=lambda url, payload: {"ok": False,
                                         "error": "HTTP 500"})
        self.assertFalse(result["ok"])
        row = result["notification"]
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["attempts"], 1)
        self.assertEqual(row["last_error"], "HTTP 500")
        self.assertEqual(
            [n["id"] for n in self.store.list_pending_notifications()],
            [note["id"]])

    def test_send_webhook_http_and_network_failure(self):
        payload = {"message": "hello", "tracker_url": "x"}

        class Response:
            status = 204

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        ok = notify.send_webhook(
            "https://hooks.example.com/a", payload,
            opener=lambda req, timeout: Response())
        self.assertTrue(ok["ok"])

        def refuse(req, timeout):
            raise urllib.error.HTTPError(
                req.full_url, 500, "boom", None, None)

        failed = notify.send_webhook(
            "https://hooks.example.com/a", payload, opener=refuse)
        self.assertFalse(failed["ok"])
        self.assertIn("500", failed["error"])

        def down(req, timeout):
            raise OSError("network down")

        failed = notify.send_webhook(
            "https://hooks.example.com/a", payload, opener=down)
        self.assertFalse(failed["ok"])


class TestMigrationBackfill(NotificationCase):
    def test_existing_evidence_suppressed_on_v6_landing(self):
        # Simulate a pre-v6 database: drop the outbox, forget the
        # migration, reopen. Existing evidence must land suppressed.
        job_id = self.make_job()
        self.submit(job_id)
        self.store.close()
        conn = sqlite3.connect(self.db_path)
        conn.execute("DROP TABLE notification_outbox")
        conn.execute("DELETE FROM schema_migrations WHERE version = 6")
        conn.commit()
        conn.close()
        self.store = Store(self.db_path)
        notes = self.store.list_notifications()
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["status"], "suppressed")
        self.assertIn("historical", notes[0]["suppressed_reason"])
        self.assertEqual(self.store.list_pending_notifications(), [])
        again = self.store.backfill_notification_outbox()
        self.assertEqual(again["created_suppressed"], 0)


class TestCliDrain(NotificationCase):
    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "notifications.py"),
             "--db", self.db_path, *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    def test_list_drain_mark_sent(self):
        job_id = self.make_job()
        note = self.submit(job_id)["notification"]
        listed = self.run_cli("list", "--json")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        rows = json.loads(listed.stdout)
        self.assertEqual([r["id"] for r in rows], [note["id"]])
        drained = self.run_cli("drain")
        self.assertIn("[View submission on tracker]", drained.stdout)
        self.assertIn(f"mark-sent {note['id']}", drained.stdout)
        # Draining alone never clears the row.
        self.assertEqual(len(self.store.list_pending_notifications()), 1)
        marked = self.run_cli("mark-sent", str(note["id"]))
        self.assertEqual(marked.returncode, 0, marked.stderr)
        self.assertEqual(self.store.list_pending_notifications(), [])
        settings = self.run_cli("settings")
        self.assertIn("Submission alerts: ON", settings.stdout)


if __name__ == "__main__":
    unittest.main()
