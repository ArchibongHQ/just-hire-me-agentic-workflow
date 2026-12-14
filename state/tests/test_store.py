"""Tests for jaw_state.Store. Run from the state/ directory:

    python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jaw_state import Store, assign_ring, canonicalize_url  # noqa: E402


def iso(days_ago=0, hours_ago=0):
    moment = datetime.now(timezone.utc) - timedelta(days=days_ago, hours=hours_ago)
    return moment.isoformat().replace("+00:00", "Z")


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.tmp.name) / "test.db")
        self.store = Store(self.db_path)
        self.store.seed_defaults()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def make_job(self, **overrides):
        job = {
            "company": "Acme",
            "title": "Associate Product Manager",
            "location": "Remote",
            "work_mode": "remote",
            "source": "greenhouse",
            "job_url": "https://boards.example.com/acme/jobs/1?utm_source=x",
            "apply_url": "https://boards.example.com/acme/jobs/1/apply",
            "date_posted": iso(hours_ago=3),
            "fit_score": 82,
            "fit": "strong",
            "eligibility": "worldwide",
        }
        job.update(overrides)
        return job


class TestSchemaAndMigrations(StoreTestCase):
    def test_init_db_idempotent(self):
        version = self.store.init_db()
        self.assertEqual(version, self.store.init_db())
        tables = {
            row[0] for row in self.store._conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        for table in ("settings", "jobs", "packets", "referrals", "events",
                      "scan_runs", "checklist_results", "screening_answers",
                      "salary_benchmark", "cursors", "schema_migrations"):
            self.assertIn(table, tables)

    def test_reopen_same_file_keeps_data(self):
        job_id = self.store.save_job(self.make_job())
        self.store.close()
        self.store = Store(self.db_path)
        self.store.init_db()
        self.assertEqual(self.store.get_job(int(job_id))["company"], "Acme")

    def test_env_path(self):
        env_path = str(Path(self.tmp.name) / "env.db")
        old = os.environ.get("JAW_DB_PATH")
        os.environ["JAW_DB_PATH"] = env_path
        try:
            store = Store()
            store.set_setting("k", "v")
            store.close()
        finally:
            if old is None:
                del os.environ["JAW_DB_PATH"]
            else:
                os.environ["JAW_DB_PATH"] = old
        self.assertTrue(Path(env_path).exists())


class TestSettingsAndSeeds(StoreTestCase):
    def test_seed_defaults(self):
        self.assertEqual(self.store.get_whitelist(), ["Associate Product Manager"])
        self.assertEqual(self.store.get_blacklist(), ["intern", "unpaid", "commission-only", "sales representative"])
        self.assertEqual(self.store.get_submit_mode(), "packet_review")
        benchmark = self.store.get_salary_benchmark()
        self.assertEqual(len(benchmark), 35)  # 7 regions x 5 levels
        self.assertEqual(len({row["region"] for row in benchmark}), 7)
        nigeria_pm = [
            r for r in benchmark
            if r["region"] == "Nigeria" and r["level"] == "Mid"
        ][0]
        self.assertEqual(
            (nigeria_pm["currency"], nigeria_pm["period"],
             nigeria_pm["floor"], nigeria_pm["target"], nigeria_pm["stretch"]),
            ("NGN", "month", 600_000, 900_000, 1_200_000),
        )
        us_director = [
            r for r in benchmark
            if r["region"] == "US" and r["level"] == "Director/VP"
        ][0]
        self.assertEqual(
            (us_director["floor"], us_director["target"], us_director["stretch"]),
            (220_000, 270_000, 340_000),
        )

    def test_seed_defaults_never_overwrites_user_edits(self):
        self.store.set_whitelist(["Product Manager"])
        self.store.set_submit_mode("auto")
        self.store.set_salary_benchmark(
            "Nigeria", "Mid", "NGN", "month", 700_000, 950_000, 1_300_000)
        self.store.seed_defaults()
        self.assertEqual(self.store.get_whitelist(), ["Product Manager"])
        self.assertEqual(self.store.get_submit_mode(), "auto")
        row = [r for r in self.store.get_salary_benchmark("Nigeria")
               if r["level"] == "Mid"][0]
        self.assertEqual(row["floor"], 700_000)

    def test_setting_round_trip_types(self):
        self.store.set_setting("profile", {"name": "Test User", "years": 5})
        self.assertEqual(self.store.get_setting("profile")["years"], 5)
        self.store.set_setting("flag", True)
        self.assertIs(self.store.get_setting("flag"), True)
        self.assertEqual(self.store.get_setting("missing", "fallback"), "fallback")


class TestRings(unittest.TestCase):
    def test_assign_ring(self):
        self.assertEqual(assign_ring(iso(hours_ago=2)), "ring1")
        self.assertEqual(assign_ring(iso(days_ago=3)), "ring2")
        self.assertEqual(assign_ring(iso(days_ago=7)), "ring2")
        self.assertEqual(assign_ring(iso(days_ago=10)), "ring3")
        self.assertEqual(assign_ring(iso(days_ago=30)), "ring3")
        self.assertEqual(assign_ring(iso(days_ago=31)), "stale")
        self.assertEqual(assign_ring(None), "unknown")
        self.assertEqual(assign_ring("not a date"), "unknown")


class TestJobs(StoreTestCase):
    def test_save_and_get_job(self):
        result = self.store.save_job(self.make_job())
        self.assertFalse(result.merged)
        job = self.store.get_job(int(result))
        self.assertEqual(job["ring"], "ring1")
        self.assertEqual(job["status"], "pending")
        self.assertEqual(
            job["canonical_url"], "https://boards.example.com/acme/jobs/1")

    def test_dedupe_by_canonical_url_merges(self):
        first = self.store.save_job(self.make_job())
        second = self.store.save_job(self.make_job(
            job_url="https://boards.example.com/acme/jobs/1?utm_campaign=y#top",
            notes="found again",
        ))
        self.assertTrue(second.merged)
        self.assertEqual(int(first), int(second))
        job_id, merged = second  # unpacks as (id, merged)
        self.assertTrue(merged)
        self.assertEqual(len(self.store.list_jobs()), 1)
        self.assertEqual(self.store.get_job(job_id)["notes"], "found again")

    def test_dedupe_by_company_and_title(self):
        self.store.save_job(self.make_job(job_url=None, apply_url=None))
        again = self.store.save_job(self.make_job(
            company="acme", job_url=None, apply_url=None, fit_score=90))
        self.assertTrue(again.merged)
        self.assertEqual(len(self.store.list_jobs()), 1)

    def test_merge_never_overwrites_user_decision(self):
        job_id = int(self.store.save_job(self.make_job()))
        self.store.set_job_status(job_id, "approved", decided_by="user")
        self.store.save_job(self.make_job(status="pending"))
        job = self.store.get_job(job_id)
        self.assertEqual(job["status"], "approved")
        self.assertEqual(job["decided_by"], "user")

    def test_list_jobs_filters(self):
        self.store.save_job(self.make_job())
        self.store.save_job(self.make_job(
            company="Beta", title="Product Manager",
            job_url="https://example.com/beta/2", date_posted=iso(days_ago=4)))
        self.assertEqual(len(self.store.list_jobs(ring="ring1")), 1)
        self.assertEqual(len(self.store.list_jobs(ring="ring2")), 1)
        self.assertEqual(len(self.store.list_jobs(status="pending")), 2)
        self.assertEqual(len(self.store.list_jobs(status="approved")), 0)

    def test_canonicalize_url(self):
        self.assertEqual(
            canonicalize_url("HTTPS://Example.com/jobs/1/?utm_source=a&b=2#x"),
            "https://example.com/jobs/1?b=2",
        )
        self.assertIsNone(canonicalize_url(None))


class TestApprovalGuard(StoreTestCase):
    def test_automation_approval_refused_and_logged(self):
        job_id = int(self.store.save_job(self.make_job()))
        with self.assertRaises(PermissionError):
            self.store.set_job_status(job_id, "approved", decided_by="automation")
        with self.assertRaises(PermissionError):
            self.store.set_job_status(job_id, "approved")  # no decider
        self.assertEqual(self.store.get_job(job_id)["status"], "pending")
        refusals = self.store.list_events(type="approval_refused")
        self.assertEqual(len(refusals), 2)

    def test_user_approval_works(self):
        job_id = int(self.store.save_job(self.make_job()))
        job = self.store.set_job_status(job_id, "approved", decided_by="user")
        self.assertEqual(job["status"], "approved")
        self.assertEqual(job["decided_by"], "user")
        self.assertIsNotNone(job["decided_at"])

    def test_automation_can_filter_and_skip(self):
        job_id = int(self.store.save_job(self.make_job()))
        job = self.store.set_job_status(job_id, "filtered", decided_by="automation")
        self.assertEqual(job["status"], "filtered")

    def test_save_job_already_approved_by_automation_refused(self):
        with self.assertRaises(PermissionError):
            self.store.save_job(self.make_job(
                status="approved", decided_by="automation"))
        self.assertEqual(self.store.list_jobs(), [])


class TestPacketsAndChecklist(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.job_id = int(self.store.save_job(self.make_job()))
        self.store.set_job_status(self.job_id, "approved", decided_by="user")

    def make_packet(self, **overrides):
        packet = {
            "job_id": self.job_id,
            "tailored_resume": "Resume text",
            "cover_letter": "Dear team, ...",
            "ats_score": 88.5,
            "keywords_matched": ["roadmap", "metrics"],
            "keywords_missing": ["sql"],
            "diff_proof": {
                "additions": ["added roadmap keyword"],
                "rewordings": ["reworded bullet 2"],
                "removed": [],
            },
            "requirement_evidence_map": {
                "3 years PM": {"status": "Evidence found", "line": "PM, 2021-2024"},
                "SQL": {"status": "Evidence not found"},
            },
            "reviewer_notes": "looks good",
        }
        packet.update(overrides)
        return packet

    def test_save_and_get_packet(self):
        packet_id = self.store.save_packet(self.make_packet())
        packet = self.store.get_packet(packet_id)
        self.assertEqual(packet["status"], "ready")
        self.assertEqual(packet["keywords_matched"], ["roadmap", "metrics"])
        self.assertEqual(packet["diff_proof"]["removed"], [])
        self.assertEqual(
            packet["requirement_evidence_map"]["SQL"]["status"],
            "Evidence not found")
        self.assertEqual(len(self.store.list_packets(job_id=self.job_id)), 1)
        self.assertEqual(len(self.store.list_packets(status="ready")), 1)

    def test_packet_automation_approval_refused_outside_auto_mode(self):
        packet_id = self.store.save_packet(self.make_packet())
        with self.assertRaises(PermissionError):
            self.store.set_packet_status(
                packet_id, "approved", decided_by="automation")
        self.store.set_submit_mode("auto")
        packet = self.store.set_packet_status(
            packet_id, "approved", decided_by="automation")
        self.assertEqual(packet["status"], "approved")

    def test_checklist_result_round_trip(self):
        packet_id = self.store.save_packet(self.make_packet())
        self.assertIsNone(self.store.latest_checklist(packet_id))
        items = [{"item": f"check {n}", "passed": n < 16, "detail": ""}
                 for n in range(1, 17)]
        self.store.save_checklist_result(packet_id, items)
        latest = self.store.latest_checklist(packet_id)
        self.assertEqual(latest["item_count"], 16)
        self.assertEqual(latest["passed_count"], 15)
        self.assertEqual(latest["failed_count"], 1)
        self.assertFalse(latest["all_passed"])
        self.store.save_checklist_result(
            packet_id, [{"item": f"check {n}", "passed": True}
                        for n in range(1, 17)])
        latest = self.store.latest_checklist(packet_id)
        self.assertTrue(latest["all_passed"])
        self.assertEqual(latest["job_id"], self.job_id)


class TestEventsReferralsCursors(StoreTestCase):
    def test_events(self):
        job_id = int(self.store.save_job(self.make_job()))
        self.store.add_event("scan", "found 1 role", job_id=job_id)
        events = self.store.list_events(limit=10)
        self.assertEqual(events[0]["type"], "scan")
        self.assertEqual(events[0]["job_id"], job_id)

    def test_referrals(self):
        job_id = int(self.store.save_job(self.make_job()))
        referral_id = self.store.add_referral({
            "job_id": job_id, "person_name": "Sam Example", "company": "Acme",
            "role": "Product Manager", "status": "drafted",
        })
        referrals = self.store.list_referrals(job_id=job_id)
        self.assertEqual(referrals[0]["id"], referral_id)
        self.assertEqual(referrals[0]["person_name"], "Sam Example")

    def test_cursors(self):
        self.assertIsNone(self.store.get_cursor("tailoring"))
        self.assertEqual(self.store.get_cursor("tailoring", 0), 0)
        self.store.set_cursor("tailoring", {"last_job_id": 42})
        self.assertEqual(
            self.store.get_cursor("tailoring"), {"last_job_id": 42})
        self.store.set_cursor("tailoring", 7)
        self.assertEqual(self.store.get_cursor("tailoring"), 7)

    def test_scan_runs_and_screening_answers(self):
        job_id = int(self.store.save_job(self.make_job()))
        self.store.add_scan_run({"source": "email", "status": "done",
                                 "found_count": 3, "saved_count": 2,
                                 "summary": "tailored 0, queued 2"})
        self.assertEqual(self.store.list_scan_runs()[0]["saved_count"], 2)
        self.store.save_screening_answer({
            "job_id": job_id, "question": "Authorised to work in the US?",
            "answer": "No, sponsorship needed", "category": "work_authorisation",
            "country": "US", "is_knockout": True, "flagged": True,
        })
        answers = self.store.list_screening_answers(job_id=job_id)
        self.assertTrue(answers[0]["is_knockout"])
        self.assertTrue(answers[0]["flagged"])


class TestExportImport(StoreTestCase):
    def test_round_trip(self):
        job_id = int(self.store.save_job(self.make_job()))
        self.store.set_job_status(job_id, "approved", decided_by="user")
        packet_id = self.store.save_packet({
            "job_id": job_id, "tailored_resume": "R", "cover_letter": "C",
            "diff_removed": [],
        })
        self.store.save_checklist_result(
            packet_id, [{"item": "check 1", "passed": True}])
        self.store.add_referral({"job_id": job_id, "person_name": "Sam Example",
                                 "company": "Acme", "status": "asked"})
        self.store.add_event("note", "hello", job_id=job_id)
        self.store.set_cursor("sending", 3)

        bundle_path = Path(self.tmp.name) / "bundle.json"
        self.store.export_json(bundle_path)

        other = Store(str(Path(self.tmp.name) / "other.db"))
        try:
            counts = other.import_json(bundle_path)
            self.assertEqual(counts["jobs"], 1)
            self.assertEqual(counts["packets"], 1)
            self.assertEqual(counts["salary_benchmark"], 35)
            jobs = other.list_jobs()
            self.assertEqual(jobs[0]["company"], "Acme")
            self.assertEqual(jobs[0]["status"], "approved")
            self.assertEqual(jobs[0]["decided_by"], "user")
            packets = other.list_packets()
            self.assertEqual(packets[0]["job_id"], jobs[0]["id"])
            self.assertIsNotNone(other.latest_checklist(packets[0]["id"]))
            self.assertEqual(other.get_whitelist(),
                             ["Associate Product Manager"])
            self.assertEqual(other.get_cursor("sending"), 3)
            self.assertEqual(len(other.list_referrals()), 1)
        finally:
            other.close()

    def test_secret_stripping_on_export(self):
        self.store.set_setting("gmail_password", "hunter2")
        self.store.set_setting("api_token", "abc123")
        self.store.set_setting("profile", {
            "name": "Test User",
            "nested": {"client_secret": "shh", "city": "Lagos"},
            "credentials": {"user": "x"},
        })
        bundle_path = Path(self.tmp.name) / "bundle.json"
        self.store.export_json(bundle_path)
        text = bundle_path.read_text(encoding="utf-8")
        for leaked in ("hunter2", "abc123", "shh", "gmail_password",
                       "api_token", "client_secret", "credentials"):
            self.assertNotIn(leaked, text)
        bundle = json.loads(text)
        self.assertEqual(bundle["settings"]["profile"]["name"], "Test User")
        self.assertEqual(
            bundle["settings"]["profile"]["nested"]["city"], "Lagos")



class TestTrackerDetailMigration(StoreTestCase):
    def test_v3_columns_present_and_editable(self):
        job_id = self.store.save_job(self.make_job())
        job = self.store.get_job(int(job_id))
        for column in ("connections", "cover_letter_mode",
                       "resume_variant", "resume_upload",
                       "resume_form_filled", "latest_word",
                       "latest_word_date", "contact_name",
                       "contact_email", "shade", "priority", "flag"):
            self.assertIn(column, job)
        updated = self.store.update_job(
            int(job_id), connections=["Ref A", "Exec B"],
            cover_letter_mode="no option", resume_variant="light",
            resume_upload="yes", resume_form_filled="indeed",
            latest_word="Phone screen booked",
            latest_word_date="2026-12-10", contact_name="Ref A",
            contact_email="ref@example.com",
            shade="Hiring froze, then reopened.", priority="high",
            flag="referral pending")
        self.assertEqual(updated["connections"], "Ref A; Exec B")
        self.assertEqual(updated["cover_letter_mode"], "no option")
        self.assertEqual(updated["resume_form_filled"], "Indeed")
        self.assertEqual(updated["shade"],
                         "Hiring froze, then reopened.")
        self.assertEqual(updated["priority"], "high")

    def test_v3_validation(self):
        job_id = self.store.save_job(self.make_job())
        for fields in ({"cover_letter_mode": "maybe"},
                       {"resume_upload": "sort of"},
                       {"resume_form_filled": "glassdoor"},
                       {"priority": "urgent"},
                       {"contact_email": "not-an-email"}):
            with self.assertRaises(ValueError, msg=str(fields)):
                self.store.update_job(int(job_id), **fields)
        cleared = self.store.update_job(int(job_id), priority="")
        self.assertIsNone(cleared["priority"])

    def test_existing_v2_database_migrates_and_backfills(self):
        # Build a v2-shaped database by hand, then open it: migration
        # v3 must add the columns and backfill from packet/referral.
        import sqlite3
        from jaw_state.store import _SCHEMA_V1, _SCHEMA_V2
        path = str(Path(self.tmp.name) / "old.db")
        conn = sqlite3.connect(path)
        conn.executescript(_SCHEMA_V1)
        conn.executescript(_SCHEMA_V2)
        conn.execute("INSERT INTO schema_migrations VALUES (1, 'x')")
        conn.execute("INSERT INTO schema_migrations VALUES (2, 'x')")
        conn.execute(
            "INSERT INTO jobs(company, title, status, applied_at, "
            "application_method, confirmation_text, created_at, "
            "updated_at) VALUES ('Acme', 'PM', 'applied', "
            "'2026-12-01', 'indeed', 'Received', 'x', 'x')")
        conn.execute(
            "INSERT INTO packets(job_id, tailored_resume, "
            "cover_letter, ats_score, status, created_at, updated_at) "
            "VALUES (1, 'CV', 'Dear team', 80, 'submitted', 'x', 'x')")
        conn.execute(
            "INSERT INTO referrals(job_id, person_name, company, "
            "created_at, updated_at) VALUES (1, 'Ref A', 'Acme', "
            "'x', 'x')")
        conn.commit()
        conn.close()
        store = Store(path)
        try:
            self.assertGreaterEqual(store.init_db(), 13)
            self.assertGreaterEqual(store.init_db(), 13)
            job = store.get_job(1)
            self.assertEqual(job["connections"], "Ref A")
            self.assertEqual(job["contact_name"], "Ref A")
            self.assertIsNone(job["contact_email"])
            self.assertEqual(job["cover_letter_mode"], "website")
            self.assertEqual(job["resume_variant"],
                             "tailored packet v1 (ATS 80)")
            self.assertEqual(job["resume_upload"], "no")
            self.assertEqual(job["resume_form_filled"], "Indeed")
            self.assertEqual(job["latest_word"],
                             "Application confirmed")
            self.assertEqual(job["latest_word_date"], "2026-12-01")
            self.assertEqual(job["priority"], "normal")
            # Reopening is clean and keeps user edits.
            store.update_job(1, shade="Real story.")
        finally:
            store.close()
        store = Store(path)
        try:
            self.assertEqual(store.get_job(1)["shade"], "Real story.")
            counts = store.backfill_tracker_details()
            self.assertEqual(counts["jobs"], 1)
            self.assertEqual(store.get_job(1)["shade"], "Real story.")
        finally:
            store.close()

if __name__ == "__main__":
    unittest.main()
