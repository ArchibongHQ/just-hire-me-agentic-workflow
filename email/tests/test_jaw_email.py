"""Offline tests over synthetic fixtures. No network, no account.

Run from the email/ directory:
    python3 -m unittest discover -s tests -v

The live IMAP path (imap_client._fetch_recent) is code-reviewed only;
it is not exercised here because that needs a real mailbox. A fake
IMAP factory below proves the wiring and credential redaction without
any network.
"""

import json
import logging
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jaw_email import (  # noqa: E402
    ImapConfig,
    assign_ring,
    canonicalise_url,
    check_confirmations,
    check_confirmations_in_messages,
    dedupe_messages,
    dedupe_roles,
    extract_roles,
    load_eml_file,
    load_mbox,
    scan_alerts,
    scan_messages,
)
from jaw_email.config import ConfigError  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


def fixture(name):
    return load_eml_file(FIXTURES / name)


class ExtractionTests(unittest.TestCase):
    def test_linkedin_alert_two_roles(self):
        roles = extract_roles(fixture("linkedin_alert.eml"), now=NOW)
        self.assertEqual(len(roles), 2)
        first, second = roles
        self.assertEqual(first["source"], "email_imap")
        self.assertEqual(first["alert_source"], "linkedin")
        self.assertEqual(first["company"], "Example Fintech Ltd")
        self.assertEqual(first["title"], "Associate Product Manager")
        self.assertEqual(first["location"], "Lagos, Nigeria")
        self.assertEqual(
            first["canonical_url"],
            "https://www.linkedin.com/jobs/view/1000000001")
        self.assertEqual(first["date_posted"], "2026-12-10T04:00:00+00:00")
        self.assertEqual(second["company"], "Sample Health Ltd")
        self.assertEqual(second["date_posted"], "2026-12-07")
        self.assertEqual(second["ring"], "ring2")

    def test_indeed_alert_explicit_dates(self):
        roles = extract_roles(fixture("indeed_alert.eml"), now=NOW)
        self.assertEqual([r["company"] for r in roles],
                         ["Example Logistics Ltd", "Demo Retail Group"])
        self.assertEqual(roles[0]["date_posted"], "2026-12-04")
        self.assertEqual(roles[0]["ring"], "ring2")  # exactly 7 days
        self.assertEqual(roles[1]["ring"], "ring3")
        self.assertEqual(
            roles[0]["canonical_url"],
            "https://www.indeed.com/viewjob?jk=samplejob001")

    def test_glassdoor_html_alert(self):
        roles = extract_roles(fixture("glassdoor_alert.eml"), now=NOW)
        self.assertEqual(len(roles), 1)
        self.assertEqual(roles[0]["alert_source"], "glassdoor")
        self.assertEqual(roles[0]["company"], "Placeholder Cloud Ltd")
        self.assertEqual(roles[0]["date_posted"], "2026-11-26")
        self.assertEqual(roles[0]["ring"], "ring3")
        self.assertNotIn("utm_", roles[0]["canonical_url"])

    def test_company_alert_labelled_block(self):
        roles = extract_roles(
            fixture("company_alert_no_date.eml"), now=NOW)
        self.assertEqual(len(roles), 1)
        self.assertEqual(roles[0]["title"], "Growth Product Manager")
        self.assertEqual(roles[0]["location"], "Hybrid, Lagos, Nigeria")

    def test_newsletter_noise_dropped(self):
        self.assertEqual(
            extract_roles(fixture("newsletter_noise.eml"), now=NOW), [])

    def test_confirmation_and_rejection_are_not_alerts(self):
        self.assertEqual(
            extract_roles(fixture("confirmation.eml"), now=NOW), [])
        self.assertEqual(
            extract_roles(fixture("rejection.eml"), now=NOW), [])

    def test_mbox_scan(self):
        roles = scan_messages(load_mbox(FIXTURES / "alerts.mbox"), now=NOW)
        # 2 LinkedIn + 2 Indeed + 1 company; confirmation, rejection
        # and newsletter in the mbox contribute nothing.
        self.assertEqual(len(roles), 5)
        self.assertTrue(all(r["source"] == "email_imap" for r in roles))

    def test_stale_dropped_by_default_kept_on_request(self):
        msg = fixture("generic_alert_stale.eml")
        self.assertEqual(scan_messages([msg], now=NOW), [])
        kept = scan_messages([msg], now=NOW, include_stale=True)
        self.assertEqual(kept[0]["ring"], "stale")


class RingTests(unittest.TestCase):
    def test_email_date_is_never_posting_date(self):
        # Email arrived 2026-12-10, checked the next day, but the
        # alert states no posting date: unknown, never ring1.
        roles = extract_roles(
            fixture("company_alert_no_date.eml"), now=NOW)
        self.assertIsNone(roles[0]["date_posted"])
        self.assertIsNone(roles[0]["posted_date_hint"])
        self.assertEqual(roles[0]["ring"], "unknown")
        self.assertEqual(roles[0]["email_date"],
                         "2026-12-10T10:00:00+00:00")

    def test_boundaries_datetime(self):
        base = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)
        cases = [
            (timedelta(hours=1), "ring1"),
            (timedelta(hours=23, minutes=59), "ring1"),
            (timedelta(hours=24), "ring2"),
            (timedelta(days=7), "ring2"),
            (timedelta(days=8), "ring3"),
            (timedelta(days=30), "ring3"),
            (timedelta(days=31), "stale"),
        ]
        for age, expected in cases:
            with self.subTest(age=age):
                self.assertEqual(assign_ring(base - age, base), expected)

    def test_boundaries_date_only(self):
        today = date(2026, 12, 11)
        cases = [(0, "ring1"), (1, "ring2"), (7, "ring2"),
                 (8, "ring3"), (30, "ring3"), (31, "stale")]
        for days, expected in cases:
            with self.subTest(days=days):
                posted = (today - timedelta(days=days)).isoformat()
                self.assertEqual(assign_ring(posted, NOW), expected)

    def test_unknown_and_future(self):
        self.assertEqual(assign_ring(None, NOW), "unknown")
        self.assertEqual(assign_ring("", NOW), "unknown")
        self.assertEqual(assign_ring("not a date", NOW), "unknown")
        self.assertEqual(assign_ring("2027-01-01", NOW), "unknown")


class DedupeTests(unittest.TestCase):
    def test_dedupe_messages_by_message_id(self):
        msg = fixture("linkedin_alert.eml")
        self.assertEqual(len(dedupe_messages([msg, msg])), 1)

    def test_same_alert_twice_yields_each_role_once(self):
        msg = fixture("linkedin_alert.eml")
        roles = scan_messages([msg, msg], now=NOW)
        self.assertEqual(len(roles), 2)

    def test_dedupe_roles_company_title_url(self):
        roles = extract_roles(fixture("linkedin_alert.eml"), now=NOW)
        dupe = dict(roles[0], message_id="other@example.invalid")
        self.assertEqual(len(dedupe_roles(roles + [dupe])), 2)

    def test_canonicalise_strips_tracking(self):
        self.assertEqual(
            canonicalise_url(
                "https://www.linkedin.com/jobs/view/42/?trk=x&refId=y"),
            "https://www.linkedin.com/jobs/view/42")
        self.assertEqual(
            canonicalise_url(
                "https://example.invalid/careers/role?utm_source=a&b=1"),
            "https://example.invalid/careers/role?b=1")


class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.messages = load_mbox(FIXTURES / "alerts.mbox")

    def test_confirmation_found_with_evidence(self):
        found = check_confirmations_in_messages(
            self.messages,
            [{"company": "Example Fintech Ltd",
              "title": "Associate Product Manager"}])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["kind"], "confirmation")
        self.assertIn("received your application", found[0]["snippet"])
        self.assertEqual(found[0]["date"], "2026-12-10T11:20:00+00:00")

    def test_rejection_is_not_a_confirmation(self):
        found = check_confirmations_in_messages(
            self.messages,
            [{"company": "Sample Health Ltd",
              "title": "Product Manager"}])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["kind"], "rejection")

    def test_no_match_no_invention(self):
        self.assertEqual(
            check_confirmations_in_messages(
                self.messages, [{"company": "No Such Company Ltd"}]),
            [])
        self.assertEqual(
            check_confirmations_in_messages(self.messages, []), [])
        # Right company, wrong title: no evidence claimed.
        self.assertEqual(
            check_confirmations_in_messages(
                self.messages,
                [{"company": "Example Fintech Ltd",
                  "title": "Chief Executive"}]),
            [])


class CredentialTests(unittest.TestCase):
    SECRET = "test-app-password-do-not-log"

    def config(self):
        return ImapConfig.from_env({
            "JAW_IMAP_HOST": "imap.example.invalid",
            "JAW_IMAP_USER": "user@example.com",
            "JAW_IMAP_PASSWORD": self.SECRET,
        })

    def test_defaults_and_redacted_repr(self):
        config = self.config()
        self.assertEqual(config.port, 993)
        self.assertTrue(config.use_ssl)
        self.assertNotIn(self.SECRET, repr(config))
        self.assertNotIn("user@example.com", repr(config))

    def test_missing_env_names_only(self):
        with self.assertRaises(ConfigError) as caught:
            ImapConfig.from_env({"JAW_IMAP_PASSWORD": self.SECRET})
        self.assertNotIn(self.SECRET, str(caught.exception))
        self.assertIn("JAW_IMAP_HOST", str(caught.exception))

    def test_scan_output_and_logs_have_no_credentials(self):
        roles = scan_messages(load_mbox(FIXTURES / "alerts.mbox"), now=NOW)
        self.assertNotIn(self.SECRET, json.dumps(roles))
        with self.assertLogs("jaw_email", level="INFO") as logs:
            logging.getLogger("jaw_email.imap_client").info(
                "config %s", self.config())
        self.assertNotIn(self.SECRET, "\n".join(logs.output))

    def test_fake_imap_wiring_and_error_redaction(self):
        raw = (FIXTURES / "linkedin_alert.eml").read_bytes()

        class FakeImap:
            def __init__(self, fail=False):
                self.fail = fail

            def login(self, user, password):
                if self.fail:
                    raise RuntimeError(f"bad login {user} {password}")
                return "OK", []

            def select(self, folder, readonly=False):
                assert readonly
                return "OK", []

            def search(self, charset, criteria):
                return "OK", [b"1"]

            def fetch(self, msg_id, spec):
                return "OK", [(b"1 (RFC822)", raw)]

            def logout(self):
                return "BYE", []

        roles = scan_alerts(
            config=self.config(), now=NOW,
            imap_factory=lambda cfg: FakeImap())
        self.assertEqual(len(roles), 2)
        found = check_confirmations(
            [{"company": "Example Fintech Ltd"}], config=self.config(),
            imap_factory=lambda cfg: FakeImap())
        self.assertEqual(found, [])  # alert mail is not a confirmation

        with self.assertRaises(RuntimeError) as caught:
            scan_alerts(config=self.config(),
                        imap_factory=lambda cfg: FakeImap(fail=True))
        self.assertNotIn(self.SECRET, str(caught.exception))
        self.assertNotIn("user@example.com", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
