"""UI server tests: pages, token gate, approve flows, tracker export,
pagination bounds, design system, and a non-PM role (Registered
Nurse) flowing end to end."""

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
        # The discarded nurse card is gone. The YC demo card
        # (Senior Registered Nurse) still shows, so match the
        # exact card title, not the substring.
        self.assertNotIn("<h3>Registered Nurse</h3>", review)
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

    # -- pagination and design system (v0.4.9) -----------------------
    def _seed_many(self, count=23):
        for i in range(count):
            self.store.save_job({
                "company": f"Example Pager {i:02d}",
                "title": f"Paged Role {i:02d}",
                "location": "Remote", "source": "Example board",
                "job_url": f"https://example.com/jobs/paged-{i}",
                "apply_url": f"https://example.com/jobs/paged-{i}/apply",
                "fit_score": 50 + i, "status": "pending",
                "workflow_stage": "awaiting_approval", "ring": "ring1"})

    def test_review_pagination_bounds_and_disjoint_pages(self):
        self._seed_many(23)
        _, _, page1 = self.client.request("GET", "/review")
        # Ring 1 holds the 23 seeded roles plus the demo nurse and PM.
        self.assertIn("Showing 1-10 of 25", page1)
        self.assertIn("Page 1 of 3", page1)
        self.assertIn('aria-label="Pagination:', page1)
        self.assertIn("Per page:", page1)
        titles1 = set(re.findall(r"Paged Role \d+", page1))
        self.assertLessEqual(len(titles1), 10)
        _, _, page2 = self.client.request(
            "GET", "/review?p_ring1=2&density=compact")
        self.assertIn("Showing 11-20 of 25", page2)
        self.assertIn("Page 2 of 3", page2)
        titles2 = set(re.findall(r"Paged Role \d+", page2))
        self.assertTrue(titles1.isdisjoint(titles2))
        # Other params survive in pager links.
        self.assertIn("density=compact", page2)
        self.assertIn("p_ring1=3", page2)
        self.assertIn("p_ring1=1", page2)
        # Page size selector and clamping past the end.
        _, _, big = self.client.request("GET", "/review?per=50")
        self.assertIn("Showing 1-25 of 25", big)
        _, _, clamped = self.client.request("GET", "/review?p_ring1=99")
        self.assertIn("Page 3 of 3", clamped)
        _, _, bad = self.client.request("GET", "/review?per=7&p_ring1=x")
        self.assertIn("Showing 1-10 of 25", bad)

    def test_tracker_pagination_table_and_edit_cards(self):
        self._seed_many(30)
        _, _, page1 = self.client.request("GET", "/tracker")
        total = len(self.store.list_jobs())
        self.assertIn(f"Showing 1-25 of {total}", page1)
        self.assertEqual(page1.count("Edit tracker fields"), 25)
        _, _, page2 = self.client.request(
            "GET", "/tracker?p_tracker=2")
        self.assertIn(f"Showing 26-{total} of {total}", page2)
        self.assertEqual(page2.count("Edit tracker fields"),
                         total - 25)
        self.assertIn("tracker-panel", page1)
        self.assertIn("table.tracker td:nth-child(2)", page1)

    def test_pipeline_referrals_providers_pagination(self):
        for i in range(12):
            self.store.add_referral({
                "person_name": f"Paged Person {i:02d}",
                "company": "Example Co", "role": "Nurse",
                "status": "draft", "draft_message": "Hello."})
        _, _, page = self.client.request("GET", "/referrals")
        self.assertIn("Showing 1-10 of 13", page)
        _, _, page2 = self.client.request(
            "GET", "/referrals?p_referrals=2")
        self.assertIn("Showing 11-13 of 13", page2)
        cards = [{"name": f"Exec {i:02d}", "title": "Manager",
                  "company": "Example Co", "ownership_confidence": 0.5,
                  "do_not_contact": False, "email_verified": False}
                 for i in range(14)]
        self.store.set_setting("exec_cards", cards)
        _, _, providers = self.client.request("GET", "/providers")
        self.assertIn("Showing 1-10 of 14", providers)
        _, _, providers2 = self.client.request(
            "GET", "/providers?p_exec=2")
        self.assertIn("Exec 13", providers2)
        self.assertNotIn("Exec 00", providers2)
        self._seed_many(12)
        for job in self.store.list_jobs():
            if job["title"].startswith("Paged Role"):
                self.store.set_job_status(job["id"], "approved",
                                          decided_by="user")
                self.store.update_job(job["id"],
                                      workflow_stage="approved")
        _, _, pipeline = self.client.request("GET", "/pipeline")
        self.assertIn("Showing 1-10 of 12", pipeline)
        _, _, pipeline2 = self.client.request(
            "GET", "/pipeline?p_awaiting_tailoring=2")
        self.assertIn("Showing 11-12 of 12", pipeline2)

    def test_design_system_css_and_landmarks(self):
        _, _, page = self.client.request("GET", "/review")
        for needle in ('class="skip" href="#main"', 'id="main"',
                       'aria-label="Primary"', 'aria-current="page"',
                       'name="description"', 'name="theme-color"',
                       'name="color-scheme"', 'rel="icon"',
                       "data:image/svg+xml",
                       ":focus-visible{outline:3px",
                       "position:sticky;top:0",
                       ".scroll{overflow:auto;max-height:min(70dvh,640px)",
                       "thead th{position:sticky",
                       "prefers-color-scheme:dark",
                       "prefers-reduced-motion:reduce",
                       "text-wrap:balance", "tabular-nums",
                       "min-height:40px", "font-size:16px",
                       "env(safe-area-inset", "scale(.98)",
                       "transition:transform 150ms ease-out",
                       "overscroll-behavior:contain",
                       "-webkit-tap-highlight-color:transparent"):
            self.assertIn(needle, page)
        self.assertNotIn("transition:all", page)

    def test_density_and_theme_params_and_cookie(self):
        _, _, page = self.client.request(
            "GET", "/review?density=compact&theme=dark")
        self.assertIn('data-density="compact"', page)
        self.assertIn('data-theme="dark"', page)
        # Cookie carries the choice to the next page. The test
        # client keeps the last Set-Cookie, so pass it explicitly.
        self.client.cookie = "jaw_prefs=compact:dark"
        _, _, page = self.client.request("GET", "/pipeline")
        self.assertIn('data-density="compact"', page)
        self.assertIn('data-theme="dark"', page)
        _, _, page = self.client.request(
            "GET", "/review?density=bogus&theme=bogus")
        self.assertIn('data-density="comfortable"', page)
        self.assertIn('data-theme="auto"', page)

    def test_contrast_ratios_meet_wcag_aa(self):
        def lum(hex_color):
            channels = [int(hex_color[i:i + 2], 16) / 255
                        for i in (1, 3, 5)]
            channels = [c / 12.92 if c <= 0.03928
                        else ((c + 0.055) / 1.055) ** 2.4
                        for c in channels]
            return (0.2126 * channels[0] + 0.7152 * channels[1]
                    + 0.0722 * channels[2])
        def ratio(fg, bg):
            a, b = lum(fg), lum(bg)
            return (max(a, b) + 0.05) / (min(a, b) + 0.05)
        pairs = [("#4b5b6a", "#f6f7f9"), ("#4b5b6a", "#ffffff"),
                 ("#17202a", "#f6f7f9"), ("#ffffff", "#166534"),
                 ("#14532d", "#dcfce7"), ("#713f12", "#fef3c7"),
                 ("#7f1d1d", "#fee2e2"),
                 ("#a9bccb", "#0f141a"), ("#a9bccb", "#171e27"),
                 ("#e8eef4", "#0f141a"), ("#ffffff", "#15803d"),
                 ("#dcfce7", "#14532d"), ("#fef3c7", "#713f12"),
                 ("#fee2e2", "#7f1d1d"), ("#4ade80", "#171e27")]
        for fg, bg in pairs:
            self.assertGreaterEqual(ratio(fg, bg), 4.5, (fg, bg))

    # -- submission alerts and tracker deep link (v0.5.0) ----------
    def test_tracker_deep_link_jumps_page_opens_evidence(self):
        self._seed_many(30)
        # The demo applied role sits early; add a late applied role
        # so its row is past the first tracker page of 25.
        late_id = int(self.store.save_job({
            "company": "Example Late Co", "title": "Late Nurse",
            "location": "Lagos, Nigeria", "fit_score": 91,
            "apply_url": "https://example.com/jobs/late/apply",
            "status": "pending",
            "workflow_stage": "awaiting_approval"}))
        result = self.store.record_submission(late_id, {
            "cv_as_sent": "Demo CV as sent.",
            "cover_letter_as_sent": "Demo cover letter.",
            "screening_qa": [{"question": "Authorised?",
                              "answer": "Yes"}],
            "salary_answer": {"value": 90000, "currency": "USD",
                              "source": "benchmark"},
            "apply_route": "external_ats",
            "apply_url": "https://example.com/jobs/late/apply",
            "submitted_at": "2026-12-12T06:42:00+00:00",
            "confirmation_receipt": "Thank you for applying.",
            "attempt_chain": [{"event": "submitted"}]})
        evidence_id = result["evidence"]["id"]
        note = result["notification"]
        self.assertEqual(note["status"], "pending")
        self.assertIn(f"/tracker?job={late_id}#evidence-{evidence_id}",
                      note["payload"]["tracker_url"])
        _, _, page = self.client.request(
            "GET", f"/tracker?job={late_id}")
        total = len(self.store.list_jobs())
        self.assertIn(f"Showing 26-{total} of {total}", page)
        self.assertIn("Showing the submission for Late Nurse", page)
        self.assertIn(f'id="job-row-{late_id}" class="highlight"', page)
        self.assertIn(f'class="card highlight" id="job-{late_id}"', page)
        self.assertIn(f'<details id="evidence-{evidence_id}" open>',
                      page)
        self.assertIn("Confirmation receipt: Thank you", page)
        # An explicit page still wins over the deep link focus.
        _, _, first = self.client.request(
            "GET", f"/tracker?job={late_id}&p_tracker=1")
        self.assertIn("Showing 1-25 of", first)
        # A stale link says so plainly and still shows the tracker.
        _, _, stale = self.client.request("GET", "/tracker?job=99999")
        self.assertIn("not on this tracker", stale)

    def test_settings_submission_alerts_toggle(self):
        _, _, page = self.client.request("GET", "/settings")
        self.assertIn("Submission alerts", page)
        self.assertIn("ON by default", page)
        self.assertIn('action="/settings/notifications"', page)
        # Locked: the change is refused.
        _, location, _ = self.client.request(
            "POST", "/settings/notifications",
            {"csrf": csrf_of(page), "channel": "agent_chat"})
        self.assertIn("err=", location)
        self.unlock()
        _, _, page = self.client.request("GET", "/settings")
        _, location, _ = self.client.request(
            "POST", "/settings/notifications",
            {"csrf": csrf_of(page), "channel": "webhook",
             "webhook_url": "https://hooks.example.com/alerts",
             "quiet_hours_start": "22:00", "quiet_hours_end": "07:00",
             "timezone": "Africa/Lagos",
             "tracker_base_url": "http://localhost:8766"})
        self.assertIn("Submission+alerts+OFF", location)
        saved = self.store.get_notification_settings()
        self.assertFalse(saved["enabled"])
        self.assertEqual(saved["channel"], "webhook")
        self.assertEqual(saved["quiet_hours_start"], "22:00")
        # A bad quiet-hours pair is refused with the reason.
        _, _, page = self.client.request("GET", "/settings")
        _, location, _ = self.client.request(
            "POST", "/settings/notifications",
            {"csrf": csrf_of(page), "enabled": "1",
             "channel": "agent_chat", "quiet_hours_start": "22:00",
             "timezone": "Africa/Lagos",
             "tracker_base_url": "http://localhost:8766"})
        self.assertIn("err=", location)
        self.assertFalse(
            self.store.get_notification_settings()["enabled"])


if __name__ == "__main__":
    unittest.main()
