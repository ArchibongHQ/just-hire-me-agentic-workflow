"""Telegram alert channel tests.

Mock only: a fake transport, a fake token, temp files and temp
databases. No network, no real bot. Covers link and unlink, the
find-my-chat code match, test send, rate limits, redaction, the
settings channel mapping, outbox delivery staying pending on
failure, and the v15 migration widening the channel check.
"""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "state"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from jaw_state import Store  # noqa: E402
import notifications as notify  # noqa: E402
from telegram_channel import (  # noqa: E402
    RateLimiter, TelegramChannel, TelegramError, redact)

TOKEN = "123456789:" + "A" * 35
EVIDENCE = {
    "cv_as_sent": "Alex Example. Product manager, 6 years.",
    "cover_letter_as_sent": "Dear team, I lead delivery. Alex.",
    "screening_qa": [{"question": "Authorised to work?",
                      "answer": "Yes"}],
    "salary_answer": {"value": 95000, "currency": "CAD",
                      "source": "benchmark target"},
    "apply_route": "external_ats",
    "apply_url": "https://boards.example.com/apply/1",
    "submitted_at": "2026-12-18T06:42:00+00:00",
    "confirmation_receipt": "Thank you. Your application has "
                            "been received.",
    "attempt_chain": [{"at": "2026-12-18T06:42:00+00:00",
                       "event": "submitted"}],
}


class Fake:
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def __call__(self, url, payload):
        self.calls.append((url.split("/")[-1], payload))
        return self.script.pop(0)


def ok(result):
    return {"ok": True, "result": result}


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = Path(self.dir) / "link.json"
        self.sleeps = []

    def chan(self, script, token=TOKEN):
        self.fake = Fake(script)
        return TelegramChannel(self.path, lambda: token,
                               transport=self.fake,
                               limiter=RateLimiter(0, 0),
                               sleep=self.sleeps.append)

    def linked(self):
        c = self.chan([ok({"username": "jhm_bot", "id": 1})])
        code = c.begin_link()
        c.transport = Fake([ok([{"message": {
            "text": f"/start {code}",
            "chat": {"id": 42, "type": "private"}}}])])
        c.find_chat()
        return c

    def test_link_find_chat_test_unlink(self):
        c = self.linked()
        self.assertNotIn(TOKEN, self.path.read_text())
        c.transport = Fake([ok({"message_id": 7})])
        self.assertEqual(c.send_test()["message_ids"], [7])
        c.unlink()
        with self.assertRaises(TelegramError):
            c.send_test()

    def test_stranger_and_group_do_not_link(self):
        c = self.chan([ok({"username": "b", "id": 1})])
        code = c.begin_link()
        c.transport = Fake([ok([
            {"message": {"text": "/start wrong",
                         "chat": {"id": 9, "type": "private"}}},
            {"message": {"text": f"/start {code}",
                         "chat": {"id": -5, "type": "group"}}}])])
        with self.assertRaises(TelegramError):
            c.find_chat()
        self.assertFalse(c.status()["linked"])

    def test_missing_and_bad_token(self):
        with self.assertRaises(TelegramError):
            self.chan([], token=None).verify_bot()
        with self.assertRaises(TelegramError):
            self.chan([], token="nope").verify_bot()

    def test_429_retry_after_honoured(self):
        c = self.linked()
        c.transport = Fake([
            {"ok": False, "error_code": 429,
             "description": "slow down",
             "parameters": {"retry_after": 3}},
            ok({"message_id": 1})])
        c.send_alert("Applied: Role at Co")
        self.assertEqual(self.sleeps, [3])

    def test_errors_redact_token(self):
        c = self.chan([{"ok": False, "error_code": 400,
                        "description": f"bad {TOKEN}"}])
        with self.assertRaises(TelegramError) as ctx:
            c.verify_bot()
        self.assertNotIn(TOKEN, str(ctx.exception))
        self.assertNotIn(TOKEN, redact(f"x {TOKEN} y"))

    def test_long_alert_chunks_and_empty_refused(self):
        c = self.linked()
        with self.assertRaises(TelegramError):
            c.send_alert("  ")
        c.transport = Fake([ok({"message_id": 1}),
                            ok({"message_id": 2})])
        self.assertEqual(
            len(c.send_alert("x" * 5000)["message_ids"]), 2)

    def test_rate_limiter_spaces_sends(self):
        now = [100.0]
        slept = []

        def fake_sleep(seconds):
            slept.append(seconds)
            now[0] += seconds

        rl = RateLimiter(per_chat_interval=1.1, global_interval=0.05,
                         clock=lambda: now[0], sleep=fake_sleep)
        rl.wait(42)
        rl.wait(42)
        self.assertAlmostEqual(slept[0], 1.1, places=5)


class SettingsAndOutboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "t.db")
        self.store = Store(self.db_path)
        self.store.seed_defaults()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def queue_alert(self):
        job_id = int(self.store.save_job({
            "company": "Example Co", "title": "Product Manager",
            "location": "Lagos, Nigeria", "work_mode": "Remote",
            "fit_score": 88,
            "apply_url": "https://boards.example.com/apply/1"}))
        result = self.store.record_submission(job_id, dict(EVIDENCE))
        note = result["notification"]
        self.assertIsNotNone(note)
        return note

    def test_telegram_accepted_whatsapp_maps_to_chat(self):
        saved = notify.validate_notification_settings(
            {"channel": "telegram"})
        self.assertEqual(saved["channel"], "telegram")
        legacy = notify.validate_notification_settings(
            {"channel": "whatsapp"})
        self.assertEqual(legacy["channel"], "agent_chat")
        with self.assertRaises(ValueError):
            notify.validate_notification_settings(
                {"channel": "carrier_pigeon"})

    def test_delivery_success_marks_sent_on_telegram(self):
        self.store.set_notification_settings({"channel": "telegram"})
        note = self.queue_alert()
        self.assertEqual(note["channel"], "telegram")
        seen = []

        def sender(text):
            seen.append(text)
            return {"message_ids": [11]}

        result = self.store.attempt_telegram_delivery(
            note["id"], sender=sender)
        self.assertTrue(result["ok"])
        self.assertEqual(result["notification"]["status"], "sent")
        self.assertEqual(result["notification"]["channel"],
                         "telegram")
        self.assertIn("Example Co", seen[0])

    def test_delivery_failure_stays_pending_with_error(self):
        self.store.set_notification_settings({"channel": "telegram"})
        note = self.queue_alert()

        def boom(text):
            raise TelegramError("Telegram is not linked.")

        result = self.store.attempt_telegram_delivery(
            note["id"], sender=boom)
        self.assertFalse(result["ok"])
        row = result["notification"]
        self.assertEqual(row["status"], "pending")
        self.assertEqual(row["attempts"], 1)
        self.assertIn("not linked", row["last_error"])
        self.assertEqual(
            len(self.store.list_pending_notifications()), 1)

    def test_v15_migration_widens_old_outbox(self):
        note = self.queue_alert()
        self.store.close()
        raw = sqlite3.connect(self.db_path)
        raw.executescript(
            "PRAGMA foreign_keys = OFF;"
            "ALTER TABLE notification_outbox RENAME TO nb_old;"
            "CREATE TABLE notification_outbox ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " evidence_id INTEGER NOT NULL UNIQUE,"
            " job_id INTEGER NOT NULL,"
            " status TEXT NOT NULL DEFAULT 'pending'"
            "  CHECK (status IN ('pending','sent','suppressed',"
            "  'failed')),"
            " channel TEXT NOT NULL DEFAULT 'agent_chat'"
            "  CHECK (channel IN ('agent_chat','webhook')),"
            " payload TEXT NOT NULL DEFAULT '{}',"
            " suppressed_reason TEXT, deferred_until TEXT,"
            " created_at TEXT NOT NULL, sent_at TEXT,"
            " attempts INTEGER NOT NULL DEFAULT 0,"
            " last_error TEXT);"
            "INSERT INTO notification_outbox SELECT * FROM nb_old;"
            "DROP TABLE nb_old;"
            "DELETE FROM schema_migrations WHERE version = 15;")
        raw.commit()
        raw.close()
        self.store = Store(self.db_path)
        row = self.store.get_notification(note["id"])
        self.assertEqual(row["status"], "pending")
        self.store.set_notification_settings({"channel": "telegram"})
        sent = self.store.mark_notification_sent(
            note["id"], channel="telegram")
        self.assertEqual(sent["channel"], "telegram")


if __name__ == "__main__":
    unittest.main()
