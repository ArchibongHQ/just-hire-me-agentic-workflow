"""UI server tests: pages, token gate, approve flows, tracker export,
and a non-PM role (Registered Nurse) flowing end to end."""

import http.client
import json
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "state"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_state import Store          # noqa: E402
import seed_demo                     # noqa: E402
from server import App, make_handler, stage  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = ""

    def request(self, method, path, form=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Cookie": self.cookie}
        body = None
        if form is not None:
            body = urlencode(form)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Referer"] = f"http://127.0.0.1:{self.port}/review"
        conn.request(method, path, body, headers)
        resp = conn.getresponse()
        text = resp.read().decode()
        set_cookie = resp.getheader("Set-Cookie") or ""
        if set_cookie:
            self.cookie = set_cookie.split(";")[0]
        return resp.status, resp.getheader("Location") or "", text


def csrf_of(page):
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


class UiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "ui.db"))
        self.ids = seed_demo.seed(self.store)
        self.app = App(self.store, user_token="test-token")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.app))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()
        self.client = Client(self.port)

    def tearDown(self):
        self.server.shutdown()
        self.store.close()
        self.tmp.cleanup()

    def unlock(self):
        _, _, page = self.client.request("GET", "/review")
        status, location, _ = self.client.request(
            "POST", "/unlock",
            {"csrf": csrf_of(page), "token": "test-token"})
        self.assertEqual(status, 303)
        self.assertIn("Unlocked", location)

    def test_pages_render(self):
        for path, needle in [("/review", "Registered Nurse"),
                             ("/review", "Ring 1"),
                             ("/review", "Manual browse"),
                             ("/pipeline", "Awaiting tailoring"),
                             ("/pipeline", "Removed from master: nothing"),
                             ("/referrals", "Example Nurse Manager"),
                             ("/tracker", "Download CSV"),
                             ("/settings", "Salary benchmark (editable example)"),
                             ("/settings", "Market salary benchmark"),
                             ("/providers", "Capability table"),
                             ("/providers", "Top 10 strong fits"),
                             ("/providers", "Best-Paying"),
                             ("/providers", "Free allowance"),
                             ("/referrals", "Ownership confidence"),
                             ("/settings", "Associate")]:
            status, _, page = self.client.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertIn(needle, page, path)

    def test_approve_without_token_refused(self):
        _, _, page = self.client.request("GET", "/review")
        status, location, _ = self.client.request(
            "POST", f"/jobs/{self.ids['nurse']}/approve",
            {"csrf": csrf_of(page)})
        self.assertEqual(status, 303)
        self.assertIn("err=", location)
        job = self.store.get_job(self.ids["nurse"])
        self.assertEqual(job["status"], "pending")
        events = [e["type"] for e in self.store.list_events()]
        self.assertIn("ui_change_refused", events)

    def test_wrong_token_refused(self):
        _, _, page = self.client.request("GET", "/review")
        _, location, _ = self.client.request(
            "POST", "/unlock", {"csrf": csrf_of(page), "token": "nope"})
        self.assertIn("err=", location)

    def test_non_pm_role_flows_with_token(self):
        # Registered Nurse: whitelist badge, home-country eligibility,
        # approve with token, packet proof already on Pipeline.
        _, _, page = self.client.request("GET", "/review")
        self.assertIn("Whitelisted: Registered Nurse", page)
        self.assertIn("Home country", page)
        self.unlock()
        _, _, page = self.client.request("GET", "/review")
        status, location, _ = self.client.request(
            "POST", f"/jobs/{self.ids['nurse']}/approve",
            {"csrf": csrf_of(page)})
        self.assertIn("Role+approved", location)
        job = self.store.get_job(self.ids["nurse"])
        self.assertEqual(job["status"], "approved")
        self.assertEqual(job["decided_by"], "user")
        _, _, page = self.client.request("GET", "/pipeline")
        self.assertIn("Senior Nurse", page)
        self.assertIn("Not found, not claimed", page)

    def test_approve_all_skips_manual_browse(self):
        self.unlock()
        _, _, page = self.client.request("GET", "/review")
        _, location, _ = self.client.request(
            "POST", "/approve-all",
            {"csrf": csrf_of(page), "confirm": "1"})
        self.assertIn("Approved+", location)
        manual = [j for j in self.store.list_jobs()
                  if j["title"] == "Operations Manager"][0]
        self.assertEqual(stage(manual), "manual_browse")
        self.assertEqual(manual["status"], "pending")

    def test_tracker_export(self):
        status, _, csv_text = self.client.request(
            "GET", "/tracker/export.csv")
        self.assertEqual(status, 200)
        self.assertIn("Registered Nurse", csv_text)
        self.assertIn("salary_answer_source", csv_text.splitlines()[0])
        status, _, json_text = self.client.request(
            "GET", "/tracker/export.json")
        rows = json.loads(json_text)
        self.assertTrue(any(r["title"] == "Registered Nurse"
                            for r in rows))
        header = csv_text.splitlines()[0]
        for column in ("connections", "cover_letter", "resume_upload",
                       "resume_variant", "resume_form_filled",
                       "salary_range", "display_status", "latest_word",
                       "latest_word_date", "contact_name",
                       "contact_email", "shade", "priority", "flag",
                       "date_posted", "industry", "role_family"):
            self.assertIn(column, header)
            self.assertIn(column, rows[0])

    def test_tracker_detailed_columns_and_edit(self):
        status, _, page = self.client.request("GET", "/tracker")
        self.assertEqual(status, 200)
        for label in ("Position", "Company", "Industry", "Role",
                      "Location", "Date Posted", "Date Applied",
                      "Connections?", "Cover Letter", "Resume upload?",
                      "Resume variant", "Resume Form?", "Salary Range",
                      "Notes", "Status", "Latest word", "Contact 1",
                      "SHADE", "Priority", "Flag", "Fit", "Ring", "ATS",
                      "Eligibility", "Source", "Follow-up"):
            self.assertIn(label, page)
        self.assertIn('class="pill pending"', page)
        self.assertIn("tailored packet", page)
        # Verified exec email shows; unverified one never does.
        self.assertIn("nurse.manager@example.com", page)
        job_id = self.ids["nurse"]
        self.unlock()
        _, _, page = self.client.request("GET", "/tracker")
        status, location, _ = self.client.request(
            "POST", f"/tracker/{job_id}",
            {"csrf": csrf_of(page), "location": "Toronto, Canada",
             "work_mode": "On-site", "industry": "Healthcare",
             "role_family": "Nursing", "connections": "Ref A",
             "cover_letter_mode": "website",
             "resume_variant": "simple", "resume_upload": "yes",
             "resume_form_filled": "Indeed",
             "latest_word": "Phone screen booked",
             "latest_word_date": "2026-12-10",
             "contact_name": "Ref A",
             "contact_email": "ref@example.com",
             "shade": "Hiring froze, then reopened.",
             "priority": "high", "flag": "referral pending",
             "follow_up_date": "2026-12-14", "notes": "Warm intro."})
        self.assertEqual(status, 303)
        self.assertIn("saved", location)
        job = self.store.get_job(job_id)
        self.assertEqual(job["shade"], "Hiring froze, then reopened.")
        self.assertEqual(job["resume_form_filled"], "Indeed")
        self.assertEqual(job["priority"], "high")
        status, _, csv_text = self.client.request(
            "GET", "/tracker/export.csv")
        self.assertIn("Hiring froze, then reopened.", csv_text)
        self.assertIn("Phone screen booked", csv_text)

    def test_settings_save_requires_token_then_works(self):
        _, _, page = self.client.request("GET", "/settings")
        _, location, _ = self.client.request(
            "POST", "/settings/lists",
            {"csrf": csrf_of(page), "whitelist": "Registered Nurse",
             "blacklist": "gambling"})
        self.assertIn("err=", location)
        self.unlock()
        _, _, page = self.client.request("GET", "/settings")
        _, location, _ = self.client.request(
            "POST", "/settings/lists",
            {"csrf": csrf_of(page),
             "whitelist": "Registered Nurse\nCharge Nurse",
             "blacklist": "gambling"})
        self.assertIn("saved", location)
        self.assertEqual(self.store.get_whitelist(),
                         ["Registered Nurse", "Charge Nurse"])

    def test_providers_page_capabilities_tables_and_pivot(self):
        status, _, page = self.client.request("GET", "/providers")
        self.assertEqual(status, 200)
        for needle in ("Capability table", "Hirebase (direct)",
                       "1,000 jobs", "Connect", "Top 10 strong fits",
                       "Best-Paying", "Registered Nurse",
                       "stored_board", "never stalls the hunt",
                       "Hiring managers", "Ownership confidence 85%",
                       "Do-not-contact, outreach hard-blocked",
                       "Outreach drafts", "drafts only, not sent",
                       "quote_verified"):
            self.assertIn(needle, page)
        # Phone width: stacked tables, no sideways-scroll container.
        self.assertIn("table.stack", page)
        self.assertIn("@media(max-width:640px)", page)
        self.assertIn("overflow-x:visible", page)

    def test_settings_salary_card_beside_floor_target_stretch(self):
        _, _, page = self.client.request("GET", "/settings")
        self.assertIn("Salary benchmark (editable example)", page)
        self.assertIn("Market salary benchmark (percentiles)", page)
        self.assertIn("Median", page)
        self.assertIn("Sample size (n)", page)
        self.assertLess(page.index("Save benchmark"),
                        page.index("Market salary benchmark"))

    def test_referrals_exec_cards_and_draft_view(self):
        _, _, page = self.client.request("GET", "/referrals")
        self.assertIn("Hiring managers", page)
        self.assertIn("Example VP Nursing", page)
        self.assertIn("Do-not-contact: clear", page)
        self.assertIn("Outreach drafts", page)
        self.assertIn("Triage fails when handovers", page)

    def test_automatic_applications_off_by_default_and_user_only(self):
        _, _, page = self.client.request("GET", "/settings")
        self.assertIn("Automatic applications", page)
        self.assertIn("Currently: <b>OFF</b>", page)
        self.assertFalse(
            self.store.get_automatic_applications()["enabled"])
        form = {"csrf": csrf_of(page), "enabled": "1",
                "confirm_enable": "1", "fit_threshold": "85",
                "rings": "ring1", "allowed_eligibility": "worldwide",
                "daily_limit": "5"}
        _, location, _ = self.client.request(
            "POST", "/settings/automatic-applications", form)
        self.assertIn("err=", location)  # locked: refused
        self.assertFalse(
            self.store.get_automatic_applications()["enabled"])
        self.unlock()
        _, _, page = self.client.request("GET", "/settings")
        form["csrf"] = csrf_of(page)
        form.pop("confirm_enable")
        _, location, _ = self.client.request(
            "POST", "/settings/automatic-applications", form)
        self.assertIn("err=", location)  # no confirm tick, stays OFF
        self.assertFalse(
            self.store.get_automatic_applications()["enabled"])
        _, _, page = self.client.request("GET", "/settings")
        form["csrf"] = csrf_of(page)
        form["confirm_enable"] = "1"
        _, location, _ = self.client.request(
            "POST", "/settings/automatic-applications", form)
        self.assertIn("Automatic+applications+ON", location)
        preset = self.store.get_automatic_applications()
        self.assertTrue(preset["enabled"])
        self.assertEqual(preset["enabled_by"], "user")
        self.assertEqual(preset["fit_threshold"], 85)
        _, _, page = self.client.request("GET", "/settings")
        self.assertIn("Currently: <b>ON</b>", page)

    def test_discarded_handoff_shows_with_reason_no_actions(self):
        self.store.discard_job(self.ids["nurse"], "CAPTCHA stop")
        _, _, page = self.client.request("GET", "/pipeline")
        self.assertIn("Discarded (needs handoff)", page)
        self.assertIn("CAPTCHA stop", page)
        self.assertIn("never counted in", page)
        _, _, review = self.client.request("GET", "/review")
        self.assertNotIn("Registered Nurse", review)
        self.unlock()
        _, _, page = self.client.request("GET", "/review")
        _, location, _ = self.client.request(
            "POST", f"/jobs/{self.ids['nurse']}/approve",
            {"csrf": csrf_of(page)})
        self.assertIn("err=", location)
        self.assertEqual(
            self.store.get_job(self.ids["nurse"])["status"],
            "discarded")

    def test_movement_tiles_evidence_and_voice_sample(self):
        job_id = self.ids["nurse"]
        self.store.create_dispatch(job_id)
        self.store.record_submission(job_id, {
            "cv_as_sent": "Demo CV as sent.",
            "cover_letter_as_sent": "Demo cover letter.",
            "screening_qa": [{"question": "Authorised?",
                              "answer": "Yes"}],
            "salary_answer": {"value": 95000, "currency": "CAD",
                              "source": "benchmark"},
            "apply_route": "external_ats",
            "apply_url": "https://example.com/jobs/nurse-1/apply",
            "submitted_at": "2026-12-11T10:00:00+00:00",
            "confirmation_receipt": "Thank you for applying.",
            "attempt_chain": [{"at": "2026-12-11T10:00:00+00:00",
                               "event": "submitted"}]})
        for path in ("/pipeline", "/tracker"):
            _, _, page = self.client.request("GET", path)
            for needle in ("Movement", "Applied today", "In flight",
                           "Oldest queued age", "Submittable now",
                           "Caps ETA", "Wait reasons"):
                self.assertIn(needle, page, path)
        _, _, page = self.client.request("GET", "/tracker")
        self.assertIn("Submission evidence: complete", page)
        self.assertIn("CV as sent", page)
        self.assertIn("Evidence manifest", page)
        status, _, body = self.client.request(
            "GET", f"/tracker/{job_id}/evidence.json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["completeness"], "complete")
        status, _, body = self.client.request(
            "GET", "/evidence/manifest.json")
        # Demo seed ships one applied role with complete evidence;
        # this test records a second one.
        self.assertEqual(json.loads(body)["count"], 2)
        _, _, page = self.client.request("GET", "/settings")
        self.assertIn("Voice sample", page)
        self.assertIn("No detector promise", page)


if __name__ == "__main__":
    unittest.main()
