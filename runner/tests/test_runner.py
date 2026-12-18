#!/usr/bin/env python3
"""Headless tests for the submission runner, against local fixtures only.

Run from the runner folder:
    python3 -m unittest discover -s tests -v

No test ever contacts a real employer. The LinkedIn test uses a
linkedin.com URL that must be refused before any navigation.
"""

import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

RUNNER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RUNNER_DIR))
sys.path.insert(0, str(RUNNER_DIR / "fixtures"))

import importlib.util

import server as fixture_server  # noqa: E402

# Browser tests need Playwright plus Chromium. CI installs both,
# so they run there. Locally without them they skip with this
# named reason instead of failing; refusal tests still run.
NEEDS_BROWSER = unittest.skipUnless(
    importlib.util.find_spec("playwright") is not None,
    "Playwright not installed; CI installs it and runs these")
from submit import submit_application  # noqa: E402

PROFILE = {
    "first_name": "Test",
    "last_name": "Applicant",
    "email": "applicant@example.com",
    "phone": "+10000000000",
    "linkedin_url": "https://www.linkedin.com/in/test-applicant",
    "location": "Example City",
}

PASSING_CHECKLIST = {
    "all_passed": True,
    "items": [
        {"item": "Role approved by the user", "passed": True},
        {"item": "External apply page only", "passed": True},
        {"item": "No duplicate application", "passed": True},
    ],
}

ANSWER_BANK = {
    "Are you legally authorized to work in the country where this job "
    "is located?": "Yes",
    "Are you willing to relocate for this role?": "Yes",
}


class RunnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = fixture_server.make_server()
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.submissions.clear()
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data_dir = root / "data"
        self.cv = root / "cv.pdf"
        self.cv.write_bytes(b"%PDF-1.4 test cv")
        self.cover = root / "cover.pdf"
        self.cover.write_bytes(b"%PDF-1.4 test cover letter")
        self.packet = {"cv": str(self.cv), "cover_letter": str(self.cover)}
        self._job_seq = 0

    def tearDown(self):
        self.tmp.cleanup()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def run_submit(self, path, **overrides):
        self._job_seq += 1
        job = {"id": self._job_seq, "title": "Product Manager",
               "company": "Example Co", "apply_url": self.url(path)}
        kwargs = dict(answer_bank=ANSWER_BANK, data_dir=self.data_dir)
        kwargs.update(overrides)
        job.update(kwargs.pop("job", {}))
        return submit_application(
            job, self.packet, PROFILE,
            kwargs.pop("checklist", PASSING_CHECKLIST), **kwargs)

    # -- happy paths ----------------------------------------------------

    @NEEDS_BROWSER
    def test_greenhouse_submitted_with_confirmation(self):
        shots = Path(self.tmp.name) / "shots"
        outcome = self.run_submit("/greenhouse", screenshot_dir=shots)
        self.assertEqual(outcome["outcome"], "submitted", outcome)
        self.assertEqual(
            outcome["confirmation_text"],
            "Thank you for applying. Your application has been received.")
        self.assertTrue(Path(outcome["screenshot_path"]).exists())
        self.assertEqual(len(self.server.submissions), 1)
        sent = self.server.submissions[0]
        self.assertEqual(sent["fields"]["first_name"], "Test")
        self.assertEqual(sent["fields"]["email"], "applicant@example.com")
        self.assertEqual(sent["fields"]["work_authorisation"], "yes")
        self.assertEqual(sent["files"]["resume"], "cv.pdf")
        self.assertEqual(sent["files"]["cover_letter"], "cover.pdf")

    @NEEDS_BROWSER
    def test_lever_submitted_with_salary_and_radio(self):
        outcome = self.run_submit(
            "/lever", salary_answer="USD 90000 per year")
        self.assertEqual(outcome["outcome"], "submitted", outcome)
        self.assertEqual(
            outcome["confirmation_text"],
            "Application submitted successfully. We will be in touch.")
        sent = self.server.submissions[0]
        self.assertEqual(sent["fields"]["name"], "Test Applicant")
        self.assertEqual(sent["fields"]["salary_expectation"],
                         "USD 90000 per year")
        self.assertEqual(sent["fields"]["relocate"], "yes")

    @NEEDS_BROWSER
    def test_no_confirmation_wording_is_unconfirmed_not_invented(self):
        outcome = self.run_submit("/quiet")
        self.assertEqual(outcome["outcome"], "submitted_unconfirmed", outcome)
        self.assertEqual(outcome["confirmation_text"], "")

    # -- gates ------------------------------------------------------------

    @NEEDS_BROWSER
    def test_captcha_blocked_with_exact_wording(self):
        outcome = self.run_submit("/captcha")
        self.assertEqual(outcome["outcome"], "blocked_captcha", outcome)
        self.assertIn("Please complete the CAPTCHA to continue",
                      outcome["blocked_reason"])
        self.assertEqual(self.server.submissions, [])

    @NEEDS_BROWSER
    def test_login_blocked_with_exact_wording(self):
        outcome = self.run_submit("/login")
        self.assertEqual(outcome["outcome"], "blocked_login", outcome)
        self.assertIn("Sign in to apply", outcome["blocked_reason"])
        self.assertEqual(self.server.submissions, [])

    def test_linkedin_url_refused_without_navigation(self):
        for url in ("https://www.linkedin.com/jobs/view/123",
                    "https://linkedin.com/jobs/apply/123"):
            outcome = submit_application(
                {"id": 99, "apply_url": url}, self.packet, PROFILE,
                PASSING_CHECKLIST, data_dir=self.data_dir)
            self.assertEqual(outcome["outcome"], "blocked_linkedin", outcome)
            self.assertEqual(outcome["evidence_url"], url)
        self.assertEqual(self.server.submissions, [])

    @NEEDS_BROWSER
    def test_unknown_question_stops_and_is_named(self):
        outcome = self.run_submit("/unknown")
        self.assertEqual(outcome["outcome"], "needs_user", outcome)
        self.assertTrue(any("commercial pilot licence" in q
                            for q in outcome["unknown_questions"]), outcome)
        self.assertEqual(self.server.submissions, [])

    @NEEDS_BROWSER
    def test_salary_without_supplied_value_stops(self):
        outcome = self.run_submit("/lever")  # no salary_answer supplied
        self.assertEqual(outcome["outcome"], "needs_user", outcome)
        self.assertTrue(any("salary" in q.casefold()
                            for q in outcome["unknown_questions"]), outcome)
        self.assertEqual(self.server.submissions, [])

    # -- pre-navigation guards -------------------------------------------

    def test_checklist_failure_refused_with_exact_items(self):
        checklist = {"all_passed": False, "items": [
            {"item": "Role approved by the user", "passed": True},
            {"item": "Cover letter names the right company",
             "passed": False, "detail": "names another company"},
        ]}
        outcome = self.run_submit("/greenhouse", checklist=checklist)
        self.assertEqual(outcome["outcome"], "refused_checklist", outcome)
        self.assertEqual(
            outcome["failed_checklist_items"],
            ["Cover letter names the right company: names another company"])
        self.assertEqual(self.server.submissions, [])

    def test_fragment_cover_letter_refused_before_navigation(self):
        fragment = ("I rebuilt a marketplace dispatch and pricing "
                    "engine that cut late deliveries by a fifth.\n\n"
                    "Test Applicant\napplicant@example.com")
        outcome = self.run_submit(
            "/greenhouse", job={"cover_letter_text": fragment})
        self.assertEqual(outcome["outcome"], "refused_checklist",
                         outcome)
        self.assertIn("Cover letter structure failed",
                      outcome["blocked_reason"])
        self.assertIn("greeting", outcome["blocked_reason"])
        self.assertEqual(self.server.submissions, [])

    def test_fragment_cover_text_file_refused(self):
        cover_txt = Path(self.tmp.name) / "cover.txt"
        cover_txt.write_text(
            "I rebuilt a marketplace dispatch and pricing engine.\n\n"
            "Test Applicant\napplicant@example.com",
            encoding="utf-8")
        self.packet = {"cv": str(self.cv),
                       "cover_letter": str(cover_txt)}
        outcome = self.run_submit("/greenhouse")
        self.assertEqual(outcome["outcome"], "refused_checklist",
                         outcome)
        self.assertEqual(self.server.submissions, [])

    def test_missing_checklist_refused(self):
        outcome = self.run_submit("/greenhouse", checklist=None)
        self.assertEqual(outcome["outcome"], "refused_checklist", outcome)
        self.assertEqual(self.server.submissions, [])

    @NEEDS_BROWSER
    def test_duplicate_refused(self):
        first = self.run_submit("/greenhouse")
        self.assertEqual(first["outcome"], "submitted", first)
        second = submit_application(
            {"id": 1, "apply_url": self.url("/greenhouse")},
            self.packet, PROFILE, PASSING_CHECKLIST,
            answer_bank=ANSWER_BANK, data_dir=self.data_dir)
        self.assertEqual(second["outcome"], "blocked_duplicate", second)
        self.assertEqual(len(self.server.submissions), 1)

    @NEEDS_BROWSER
    def test_checklist_and_duplicate_via_state_store(self):
        """The runner reads latest_checklist(packet_id) and the job's
        applied status from a jaw_state-style Store when one is passed."""
        class FakeStore:
            def __init__(self, status):
                self.status = status

            def latest_checklist(self, packet_id):
                assert packet_id == 7
                return {"all_passed": True, "items": [
                    {"item": "Role approved by the user", "passed": True}]}

            def get_job(self, job_id):
                return {"id": job_id, "status": self.status}

            def list_packets(self, job_id):
                return []

        job = {"id": 5, "packet_id": 7, "apply_url": self.url("/greenhouse")}
        outcome = submit_application(
            job, self.packet, PROFILE, None, answer_bank=ANSWER_BANK,
            data_dir=self.data_dir, store=FakeStore("approved"))
        self.assertEqual(outcome["outcome"], "submitted", outcome)

        other = Path(self.tmp.name) / "data2"
        outcome = submit_application(
            job, self.packet, PROFILE, None, answer_bank=ANSWER_BANK,
            data_dir=other, store=FakeStore("applied"))
        self.assertEqual(outcome["outcome"], "blocked_duplicate", outcome)

    def test_rate_cap_enforced(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        rows = [{
            "job_id": 1000 + i,
            "apply_url": self.url(f"/greenhouse?job={i}"),
            "site": "127.0.0.1",
            "outcome": "submitted",
            "confirmation_text": "Thank you for applying.",
            "timestamp": (now - timedelta(minutes=5 * i)).isoformat(),
        } for i in range(5)]
        (self.data_dir / "submitted_log.json").write_text(
            json.dumps({"submissions": rows}), encoding="utf-8")
        outcome = self.run_submit("/greenhouse")
        self.assertEqual(outcome["outcome"], "blocked_rate_cap", outcome)
        self.assertEqual(self.server.submissions, [])


if __name__ == "__main__":
    unittest.main()
