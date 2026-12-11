import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.export_notion import (  # noqa: E402
    notion_ready_export, write_notion_export,
)
from pipeline.followup import (  # noqa: E402
    due_followups, schedule_followups, thank_you_draft,
)
from pipeline.inbox import (  # noqa: E402
    apply_approved_proposals, propose_status_updates,
)
from pipeline.interview import evaluate_take_home, generate_interview_pack  # noqa: E402
from pipeline.metrics import funnel_metrics, weekly_review  # noqa: E402
from pipeline.tracker import (  # noqa: E402
    DISPLAY_STATUS, STATUS_VOCABULARY, TRACKER_FIELDS, build_display_row,
    can_transition, display_status_for, expand_tracker_row,
    suggest_next_action, validate_tracker_row,
)

APPLIED = {"id": 1, "title": "Analyst", "company": "Example Co",
           "status": "applied", "applied_at": "2026-12-01",
           "candidate_name": "Example Candidate"}


class FollowupTests(unittest.TestCase):
    def test_heartbeat_day7_14_21_drafts_only(self):
        items = schedule_followups(APPLIED)
        self.assertEqual([i.kind for i in items],
                         ["day7_nudge", "day14_nudge",
                          "day21_close_proposal"])
        self.assertEqual([i.due_date for i in items],
                         ["2026-12-08", "2026-12-15", "2026-12-22"])
        self.assertTrue(all(i.requires_user_approval and not i.sendable
                            for i in items))

    def test_no_heartbeat_once_answered(self):
        for status in ("interview", "rejected", "responded", "offer"):
            self.assertEqual(schedule_followups(
                {**APPLIED, "status": status}), [])

    def test_due_latest_stage_and_sent_skipped(self):
        due = due_followups([APPLIED], today="2026-12-20")
        self.assertEqual([i.kind for i in due], ["day14_nudge"])
        due = due_followups([{**APPLIED, "followups_sent": ["day14_nudge"]}],
                            today="2026-12-20")
        self.assertEqual([i.kind for i in due], ["day7_nudge"])
        self.assertEqual(due_followups([APPLIED], today="2026-12-05"), [])

    def test_thank_you_draft(self):
        draft = thank_you_draft(APPLIED, interview_date="2026-12-10",
                                topics=["the reporting work"])
        self.assertIn("Thank you", draft["subject"])
        self.assertIn("reporting work", draft["body"])
        self.assertTrue(draft["requires_user_approval"])
        self.assertFalse(draft["sendable"])


ROWS = [
    {"id": 1, "status": "applied", "source": "ats", "fit_score": 88,
     "applied_at": "2026-12-01"},
    {"id": 2, "status": "interview", "source": "ats", "fit_score": 92,
     "applied_at": "2026-12-02", "responded_at": "2026-12-05",
     "interview_at": "2026-12-09"},
    {"id": 3, "status": "rejected", "source": "board", "fit_score": 74,
     "applied_at": "2026-12-03", "responded_at": "2026-12-04",
     "rejected_at": "2026-12-04"},
    {"id": 4, "status": "offer", "source": "referral", "fit_score": 95,
     "applied_at": "2026-11-20", "responded_at": "2026-11-22",
     "offer_at": "2026-12-10"},
    {"id": 5, "status": "pending_review", "source": "board",
     "fit_score": 65},
]


class MetricsTests(unittest.TestCase):
    def test_funnel(self):
        metrics = funnel_metrics(ROWS)
        self.assertEqual(metrics["applied"], 4)
        self.assertEqual(metrics["responded"], 3)
        self.assertEqual(metrics["interviews"], 2)
        self.assertEqual(metrics["offers"], 1)
        self.assertEqual(metrics["response_rate"], 0.75)
        self.assertEqual(metrics["median_days_to_response"], 2)
        self.assertEqual(metrics["by_fit_band"]["90+"], 2)

    def test_empty_funnel_rates_none(self):
        metrics = funnel_metrics([])
        self.assertIsNone(metrics["response_rate"])
        self.assertIsNone(metrics["median_days_to_response"])

    def test_weekly_review(self):
        review = weekly_review(ROWS, week_start="2026-12-07",
                               week_end="2026-12-13")
        self.assertEqual(review["week"]["interviews"], 1)
        self.assertEqual(review["week"]["offers"], 1)
        self.assertIn("Weekly review", review["markdown"])
        self.assertTrue(review["next_actions"])
        with self.assertRaises(ValueError):
            weekly_review(ROWS, week_start="2026-12-13",
                          week_end="2026-12-07")


class InterviewTests(unittest.TestCase):
    def test_pack_marks_missing_never_invents(self):
        built = generate_interview_pack(
            {"title": "Analyst", "company": "Example Co",
             "requirements": [{"requirement": "SQL",
                               "evidence": "Built weekly reports."},
                              "Stakeholder updates"]},
            evidence=["Cut reporting time by 30%."])
        self.assertIn("Cut reporting time", built["markdown"])
        self.assertIn("Stakeholder updates: Not provided",
                      built["markdown"])
        self.assertEqual(built["pack"]["logistics"]["when"], "Not provided")

    def test_take_home_guardrails(self):
        reasonable = evaluate_take_home(
            {"estimated_hours": 2, "deadline_hours": 96, "unpaid": True,
             "scope_defined": True, "feedback_promised": True})
        self.assertEqual(reasonable["recommendation"],
                         "reasonable_to_proceed")
        self.assertFalse(reasonable["auto_accept"])
        risky = evaluate_take_home(
            {"estimated_hours": 16, "deadline_hours": 24, "unpaid": True,
             "production_work": True, "ip_assignment": True,
             "scope_defined": False, "feedback_promised": False})
        codes = {f["code"] for f in risky["flags"]}
        self.assertTrue({"excessive_hours", "production_work",
                         "ip_assignment", "tight_deadline"} <= codes)
        self.assertEqual(risky["recommendation"], "clarify_or_decline")
        self.assertTrue(risky["requires_user_decision"])


class TrackerTests(unittest.TestCase):
    def test_field_expansion_spec(self):
        names = {f["name"] for f in TRACKER_FIELDS}
        for expected in ("industry", "role_family", "ghost_risk",
                         "priority", "flag", "next_action", "connections",
                         "referral_status", "salary_normalised_amount",
                         "salary_normalised_currency",
                         "salary_normalised_period", "application_form"):
            self.assertIn(expected, names)
        row = expand_tracker_row({"id": 1, "status": "pending",
                                  "custom": "kept"})
        self.assertEqual(row["status"], "pending_review")
        self.assertEqual(row["connections"], [])
        self.assertIsNone(row["ghost_risk"])
        self.assertEqual(row["custom"], "kept")
        self.assertEqual(validate_tracker_row(row), [])
        self.assertTrue(validate_tracker_row({"status": "made_up"}))

    def test_status_vocabulary_and_transitions(self):
        for status in ("applied", "interview", "offer", "rejected",
                       "ghosted_presumed_closed", "blocked_needs_user"):
            self.assertIn(status, STATUS_VOCABULARY)
        self.assertTrue(can_transition("applied", "interview"))
        self.assertTrue(can_transition("pending", "approved"))
        self.assertFalse(can_transition("rejected", "interview"))
        self.assertFalse(can_transition("applied", "offer"))

    def test_next_action_suggester(self):
        action = suggest_next_action(APPLIED, today="2026-12-09")
        self.assertIn("day-7", action["next_action"])
        self.assertEqual(action["next_action_date"], "2026-12-08")
        action = suggest_next_action(
            {**APPLIED, "followups_sent": ["day7_nudge"]},
            today="2026-12-09")
        self.assertIn("day-14", action["next_action"])
        self.assertEqual(suggest_next_action(
            {"status": "rejected"}, today="2026-12-09")["next_action"],
            "None - closed")
        self.assertIn("Approve", suggest_next_action(
            {"status": "pending_review"}, today="2026-12-09")
            ["next_action"])



class DisplayRowTests(unittest.TestCase):
    def test_display_status_mapping(self):
        cases = {
            "applied": "sent", "awaiting_response": "sent",
            "screening": "phone call", "rejected": "rejection",
            "pending_review": "pending", "approved": "pending",
            "tailoring": "pending", "packet_ready": "pending",
            "interview": "interview", "final_interview": "interview",
            "offer": "offer", "accepted": "offer",
        }
        for status, pill in cases.items():
            self.assertEqual(display_status_for(status), pill, status)
            self.assertEqual(DISPLAY_STATUS[status], pill, status)
        self.assertEqual(
            display_status_for("pending", "awaiting_approval"),
            "pending")

    def test_field_set_covers_screenshot_columns(self):
        names = {f["name"] for f in TRACKER_FIELDS}
        for expected in (
                "title", "company", "industry", "role_family",
                "location", "date_posted", "applied_at", "connections",
                "cover_letter", "resume_upload", "resume_variant",
                "resume_form_filled", "salary_range", "notes",
                "display_status", "latest_word", "latest_word_date",
                "contact_name", "contact_email", "shade", "priority",
                "flag", "fit_score", "ring", "ats_score", "eligibility",
                "source", "follow_up_date"):
            self.assertIn(expected, names)

    def test_build_display_row_fills_from_packet_and_people(self):
        job = {"id": 1, "title": "Analyst", "company": "Example Co",
               "status": "applied", "applied_at": "2026-12-01",
               "date_posted": "2026-11-28", "location": "Remote",
               "application_method": "external_form",
               "salary_min": 90000, "salary_max": 110000,
               "salary_currency": "USD", "salary_period": "year",
               "confirmation_text": "Application received",
               "shade": "Referred after the team froze hiring.",
               "priority": "high", "flag": "referral pending"}
        packet = {"id": 3, "cover_letter": "Dear team",
                  "tailored_resume": "CV text", "ats_score": 86}
        row = build_display_row(
            job, packet=packet,
            referrals=[{"person_name": "Ref A"}],
            exec_contacts=[
                {"name": "Exec B", "email": "b@example.com",
                 "email_verified": True},
                {"name": "Exec C", "email": "c@example.com"}])
        self.assertEqual(row["connections"],
                         ["Ref A", "Exec B", "Exec C"])
        self.assertEqual(row["cover_letter"], "website")
        self.assertEqual(row["cover_letter_mode"], "website")
        self.assertEqual(row["resume_variant"],
                         "tailored packet v3 (ATS 86)")
        self.assertEqual(row["resume_upload"], "yes")
        self.assertEqual(row["resume_form_filled"], "yes")
        self.assertEqual(row["salary_range"],
                         "USD 90,000 to 110,000 / year")
        self.assertEqual(row["display_status"], "sent")
        self.assertEqual(row["latest_word"], "Application confirmed")
        self.assertEqual(row["latest_word_date"], "2026-12-01")
        self.assertEqual(row["contact_email"], "b@example.com")
        self.assertEqual(row["industry"], "unknown")
        self.assertEqual(row["role_family"], "unknown")
        self.assertEqual(row["shade"],
                         "Referred after the team froze hiring.")
        self.assertEqual(validate_tracker_row(row), [])

    def test_build_display_row_never_guesses(self):
        row = build_display_row(
            {"id": 2, "title": "Analyst", "company": "Example Co",
             "status": "pending_review"},
            exec_contacts=[{"name": "Exec C",
                            "email": "c@example.com"}])
        self.assertEqual(row["cover_letter"], "unknown")
        self.assertEqual(row["resume_variant"], "unknown")
        self.assertEqual(row["resume_upload"], "unknown")
        self.assertEqual(row["resume_form_filled"], "unknown")
        self.assertEqual(row["salary_range"], "unknown")
        self.assertEqual(row["contact_name"], "Exec C")
        self.assertEqual(row["contact_email"], "")
        self.assertEqual(row["display_status"], "pending")

    def test_indeed_and_benchmark_and_latest_word(self):
        job = {"id": 3, "status": "rejected",
               "applied_at": "2026-12-01",
               "application_method": "indeed",
               "responded_at": "2026-12-09",
               "salary_answer": 95000,
               "salary_answer_currency": "USD",
               "salary_answer_source": "Benchmark: US / Mid"}
        packet = {"id": 4, "cover_letter": "",
                  "tailored_resume": "CV", "ats_score": 70}
        row = build_display_row(job, packet=packet)
        self.assertEqual(row["cover_letter"], "no")
        self.assertEqual(row["resume_upload"], "no")
        self.assertEqual(row["resume_form_filled"], "Indeed")
        self.assertEqual(row["salary_range"], "Benchmark: USD 95,000")
        self.assertEqual(row["latest_word"], "Rejection received")
        self.assertEqual(row["latest_word_date"], "2026-12-09")
        self.assertEqual(row["display_status"], "rejection")
        bench = build_display_row(
            {"id": 4, "status": "applied"},
            benchmark={"floor": 80000, "target": 95000,
                       "stretch": 110000, "currency": "USD",
                       "period": "year"})
        self.assertEqual(bench["salary_range"],
                         "Benchmark: USD 80,000 to 110,000 / year")

    def test_validation_rejects_bad_selects(self):
        problems = validate_tracker_row({
            "status": "applied", "cover_letter": "maybe",
            "resume_upload": "sort of", "resume_form_filled": "glassdoor",
            "display_status": "vibes", "priority": "urgent",
            "contact_email": "not-an-email",
            "latest_word_date": "next week"})
        self.assertEqual(len(problems), 7)

class InboxTests(unittest.TestCase):
    EVIDENCE = [
        {"kind": "interview_invite", "company": "Example Co",
         "title": "Analyst", "subject": "Next steps",
         "snippet": "We would like to invite you to interview.",
         "message_id": "<m1@example.com>", "sender": "hr@example.com",
         "date": "2026-12-10"},
        {"kind": "rejection", "company": "Other Co", "title": "Analyst",
         "snippet": "We are not moving forward.",
         "message_id": "<m2@example.com>"},
        {"kind": "confirmation", "company": "Example Co",
         "title": "Analyst", "snippet": "", "message_id": "<m3>"},
    ]

    def test_proposals_with_citation_never_auto_apply(self):
        proposals = propose_status_updates(self.EVIDENCE, [APPLIED])
        self.assertEqual(len(proposals), 1)
        proposal = proposals[0]
        self.assertEqual(proposal["proposed_status"], "interview")
        self.assertEqual(proposal["citation"]["message_id"],
                         "<m1@example.com>")
        self.assertIn("invite you to interview",
                      proposal["citation"]["snippet"])
        self.assertTrue(proposal["requires_user_approval"])
        self.assertFalse(proposal["applied"])
        self.assertEqual(APPLIED["status"], "applied")  # untouched

    def test_apply_only_user_approved_batch(self):
        proposals = propose_status_updates(self.EVIDENCE, [APPLIED])
        with self.assertRaises(ValueError):
            apply_approved_proposals([APPLIED], proposals,
                                     [proposals[0]["proposal_id"]])
        unchanged = apply_approved_proposals([APPLIED], proposals, [],
                                             user_approved=True)
        self.assertEqual(unchanged[0]["status"], "applied")
        updated = apply_approved_proposals(
            [APPLIED], proposals, [proposals[0]["proposal_id"]],
            user_approved=True)
        self.assertEqual(updated[0]["status"], "interview")
        self.assertIn("<m1@example.com>", updated[0]["notes"])


class NotionExportTests(unittest.TestCase):
    def test_csv_json_schema(self):
        export = notion_ready_export([
            {**APPLIED, "industry": "Finance", "ghost_risk": "low",
             "connections": ["Contact A", "Contact B"],
             "job_url": "https://example.com/job/1",
             "salary_normalised_amount": 90000,
             "salary_normalised_currency": "USD",
             "salary_normalised_period": "year"}])
        rows = list(csv.DictReader(io.StringIO(export["csv_text"])))
        self.assertEqual(rows[0]["company"], "Example Co")
        self.assertEqual(rows[0]["connections"], "Contact A; Contact B")
        payload = json.loads(export["json_text"])
        self.assertEqual(payload["records"][0]["ghost_risk"], "low")
        self.assertEqual(export["property_schema"]["title"]["type"],
                         "title")
        self.assertEqual(export["property_schema"]["applied_at"]["type"],
                         "date")
        self.assertIn("not_configured", export["live_sync"])
        for column in ("location", "date_posted", "cover_letter",
                       "resume_variant", "resume_upload",
                       "resume_form_filled", "salary_range",
                       "display_status", "latest_word", "contact_name",
                       "contact_email", "shade", "priority", "flag"):
            self.assertIn(column, rows[0])
            self.assertIn(column, payload["records"][0])

    def test_write_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = write_notion_export([APPLIED], tmp)
            for path in paths.values():
                self.assertTrue(Path(path).is_file())


if __name__ == "__main__":
    unittest.main()
