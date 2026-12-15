"""Throughput and checklist precision tests. Stdlib unittest only."""

import sys
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline import checklist_checks as cc  # noqa: E402
from pipeline import throughput as tp  # noqa: E402

BANNED = ["delve", "passionate about", "utilize", "synergy"]


class ThroughputTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(tp.BATCH_SIZE, 30)  # raised 15 Dec 2026, throughput reverse
        self.assertEqual(tp.MAX_WORKERS, 10)
        self.assertEqual(tp.CADENCE_MINUTES, 5)  # halved 15 Dec 2026
        self.assertIn("*/5", tp.SCHEDULER_DEFAULTS["tailoring"]["cron"])
        self.assertEqual(
            tp.SCHEDULER_DEFAULTS["submission"]["offset_minutes"], 2)

    def test_batch_at_least_15_and_parallel(self):
        items = [{"id": i} for i in range(20)]
        seen = []

        def work(item):
            time.sleep(0.05)
            seen.append(item["id"])
            return item["id"]

        start = time.monotonic()
        out = tp.run_pass(items, work, claims=tp.ClaimRegistry())
        elapsed = time.monotonic() - start
        self.assertEqual(len(out["processed"]), 20)  # batch 30 since 15 Dec 2026
        self.assertEqual(len(out["queued"]), 0)
        self.assertLess(elapsed, 0.6)
        self.assertEqual(len(seen), len(set(seen)))

    def test_claim_stops_double_processing(self):
        claims = tp.ClaimRegistry()
        token = claims.claim(7)
        self.assertIsNotNone(token)
        out = tp.run_pass([{"id": 7}, {"id": 8}], lambda i: i["id"],
                          claims=claims)
        self.assertEqual([p["item"]["id"] for p in out["processed"]], [8])
        self.assertEqual([q["id"] for q in out["queued"]], [7])
        self.assertTrue(claims.release(7, token))

    def test_timeout_leaves_queued_not_failed(self):
        def slow(item):
            time.sleep(0.4)
            return item["id"]

        out = tp.run_pass([{"id": 1}], slow, timeout_seconds=0.05,
                          claims=tp.ClaimRegistry())
        self.assertEqual(out["failed"], [])
        self.assertEqual([q["id"] for q in out["queued"]], [1])

    def test_worker_error_is_failed_not_queued(self):
        def boom(item):
            raise ValueError("nope")

        out = tp.run_pass([{"id": 1}], boom, claims=tp.ClaimRegistry())
        self.assertEqual(len(out["failed"]), 1)
        self.assertEqual(out["queued"], [])

    def test_cursor_resumes_and_round_trips(self):
        cursor = tp.PassCursor.from_dict(
            tp.PassCursor(last_item_id=3, processed_total=3).to_dict())
        rotated = cursor.rotate([{"id": i} for i in range(1, 7)])
        self.assertEqual(rotated[0]["id"], 4)
        self.assertEqual(len(rotated), 6)

    def test_queue_metrics(self):
        now = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
        queued = [{"id": 1, "queued_at": now - timedelta(hours=3)},
                  {"id": 2, "queued_at": now - timedelta(minutes=30)}]
        done = [now - timedelta(minutes=m) for m in (5, 15, 25, 35)]
        metrics = tp.queue_metrics(queued, done, now=now)
        self.assertEqual(metrics["queued_count"], 2)
        self.assertEqual(metrics["oldest_age"], "3h")
        self.assertEqual(metrics["items_per_hour"], 4)
        self.assertAlmostEqual(metrics["eta_hours"], 0.5)


class ChecklistPrecisionTests(unittest.TestCase):
    def test_contact_normalised_phone_email_linkedin(self):
        profile = {"email": "First.Last+Jobs@Gmail.com",
                   "phone": "+234 801 234 5678",
                   "linkedin": "https://www.linkedin.com/in/First-Last/"}
        packet = ("firstlast@gmail.com | 0801-234-5678 | "
                  "linkedin.com/in/first-last")
        self.assertTrue(cc.contact_match(profile, packet)["passed"])

    def test_contact_real_mismatch_fails(self):
        profile = {"email": "a@example.com", "phone": "+2348012345678",
                   "linkedin": "linkedin.com/in/right-person"}
        packet = "a@example.com 08012345678 linkedin.com/in/other-person"
        result = cc.contact_match(profile, packet)
        self.assertFalse(result["passed"])
        self.assertIn("linkedin_mismatch", result["missing"])

    def test_linkedin_route_is_hunt_not_permanent_fail(self):
        route = cc.apply_route("https://www.linkedin.com/jobs/view/123")
        self.assertFalse(route["passed"])
        self.assertFalse(route["permanent_fail"])
        self.assertEqual(route["action"], "hunt_external_link")
        self.assertTrue(cc.apply_route(
            "https://boards.greenhouse.io/acme/jobs/1")["passed"])

    COMPLIANT_COVER = (
        "Example Candidate\n"
        "candidate@example.com | +100 555 0100\n"
        "11 December 2026\n"
        "Company: Acme\n"
        "Position: Product Manager\n\n"
        "Dear Hiring Manager,\n\n"
        "I am applying for the Product Manager role at Acme. The "
        "role excites me because the work matches my record.\n\n"
        "I built the payments roadmap at Acme and cut failed "
        "payments by a fifth.\n\n"
        "Thank you for considering my application. I remain keen "
        "on the Product Manager role at Acme, and I would welcome "
        "an interview to discuss the fit.\n\n"
        "Sincerely,\nExample Candidate\n\n"
        "Resume Encl.")

    def test_writing_ignores_master_only_banned_phrase(self):
        cover = self.COMPLIANT_COVER
        resume = "Passionate about payments. Led roadmap work for years."
        result = cc.writing_check(cover, resume, BANNED,
                                  company="Acme",
                                  title="Product Manager")
        self.assertTrue(result["passed"], result["detail"])
        bad = cover.replace("I built the payments roadmap",
                            "I am passionate about the payments roadmap")
        self.assertFalse(cc.writing_check(
            bad, resume, BANNED, company="Acme",
            title="Product Manager")["passed"])

    def test_writing_item_hard_fails_pitch_fragment(self):
        # The defective body: pitch first, name and contact last, no
        # greeting, header, date, closing, thanks, invite, sign-off.
        fragment = (
            "I rebuilt a marketplace dispatch and pricing engine "
            "that cut late deliveries by a fifth.\n\n"
            "Alex Example\nalex@example.com")
        result = cc.writing_check(fragment, "resume", BANNED,
                                  company="OmniRetail",
                                  title="Product Manager")
        self.assertFalse(result["passed"])
        for failure in ("greeting", "date_present", "closing_thanks",
                        "interview_invite", "sign_off_sincerely"):
            self.assertIn(failure, result["structure_failures"])
        self.assertIn("pitch fragment", result["detail"])

    def test_writing_item_salary_and_length_gates(self):
        cover = self.COMPLIANT_COVER.replace(
            "Thank you for considering",
            "My salary expectation is firm. Thank you for considering")
        result = cc.writing_check(cover, "resume", BANNED,
                                  company="Acme",
                                  title="Product Manager")
        self.assertFalse(result["passed"])
        self.assertIn("no_salary_unless_asked",
                      result["structure_failures"])
        asked = cc.writing_check(cover, "resume", BANNED,
                                 company="Acme",
                                 title="Product Manager",
                                 salary_asked=True)
        self.assertTrue(asked["passed"], asked["detail"])

    def test_writing_banned_dash_fails_anywhere(self):
        cover = "Dear team,\n\nRoadmap " + chr(0x2014) + " payments.\n\nRegards"
        self.assertFalse(cc.writing_check(cover, "resume", BANNED)["passed"])

    def test_banned_phrase_word_boundary(self):
        self.assertEqual(cc.banned_phrases_precise("delved deep", BANNED), [])
        self.assertEqual(cc.banned_phrases_precise("we delve deep", BANNED),
                         ["delve"])

    def test_anti_sameness_greeting_is_not_copying(self):
        one = "Dear Hiring Manager,\n\nI led payments at Acme for years."
        two = "Dear Hiring Manager,\n\nI led onboarding at Beta for years."
        self.assertTrue(cc.anti_sameness(
            one, [two], ["payments", "Acme"], BANNED)["passed"])
        copied = "Hello,\n\nI led payments at Acme for years."
        self.assertFalse(cc.anti_sameness(
            one, [copied], ["payments", "Acme"], BANNED)["passed"])

    def test_resume_removed_normalised_and_reworded(self):
        master = ("- Led payments roadmap " + chr(0x2013) + " 2021 to 2024\n"
                  "- Grew activation by 18 percent in six months\n"
                  "- Mentored four product managers across two teams")
        tailored = ("Led payments roadmap - 2021 to 2024. "
                    "Activation grew 18 percent over six months. "
                    "Mentored four product managers across two teams.")
        self.assertEqual(cc.resume_removed(master, tailored), [])
        gutted = "Led payments roadmap - 2021 to 2024."
        self.assertEqual(len(cc.resume_removed(master, gutted)), 2)

    def test_self_heal_never_waives(self):
        items = [{"name": "writing_plain", "passed": False},
                 {"name": "external_apply_page_only", "passed": False},
                 {"name": "no_duplicate_application", "passed": True}]
        plan = cc.self_heal_plan(items)
        self.assertEqual([p["action"] for p in plan],
                         ["reword_cover_letter", "hunt_external_link"])
        self.assertTrue(all(p["waived"] is False for p in plan))

    def test_legacy_packet_cleaned_and_rechecked(self):
        packet = {"cover_letter": "Roadmap " + chr(0x2014) + " payments",
                  "tailored_resume": "Led work " + chr(0x2014) + " Acme"}
        out = cc.clean_legacy_packet(
            packet, recheck=lambda p: chr(0x2014) not in p["cover_letter"])
        self.assertEqual(out["banned_dash_removed"], 2)
        self.assertEqual(out["banned_dash_remaining"], 0)
        self.assertTrue(out["recheck"])
        self.assertIn(chr(0x2014), packet["cover_letter"])


class AddOnlyHardeningTests(unittest.TestCase):
    MASTER = ("Candidate Name\ncandidate@example.com\n\n"
              "Professional Experience\n"
              "- Led payments roadmap delivery across three regions "
              "and two product teams in 2024\n"
              "- Grew activation by 18 percent in six months\n\n"
              "Core Competencies\nSQL, Python\n\n"
              "Education\nBSc Statistics, Example University, 2019\n")

    def test_cut_cv_fails(self):
        cut = self.MASTER.replace(
            "- Grew activation by 18 percent in six months\n", "")
        self.assertEqual(cc.resume_removed(self.MASTER, cut),
                         ["Grew activation by 18 percent in six months"])

    def test_renamed_heading_fails(self):
        renamed = self.MASTER.replace("Professional Experience",
                                      "Work History")
        self.assertIn("Professional Experience",
                      cc.resume_removed(self.MASTER, renamed))
        short = self.MASTER.replace("Education\n", "Schooling\n")
        self.assertIn("Education", cc.resume_removed(self.MASTER, short))

    def test_eighty_percent_survival_line_fails(self):
        # 8 of 10 content tokens survive: the old 0.8 bar passed this.
        master = ("- Led payments roadmap delivery across three "
                  "regions and two product teams")
        tailored = "- Led payments roadmap delivery across three regions"
        self.assertEqual(cc.resume_removed(master, tailored),
                         [master[2:]])

    def test_metric_and_contact_tokens_must_survive_exactly(self):
        dropped = self.MASTER.replace("18 percent", "a lot")
        self.assertTrue(cc.resume_removed(self.MASTER, dropped))
        changed = self.MASTER.replace("candidate@example.com",
                                      "other@example.com")
        self.assertIn("candidate@example.com",
                      cc.resume_removed(self.MASTER, changed))

    def test_compliant_add_only_cv_passes(self):
        tailored = (self.MASTER
                    + "\nRelevant skills for this role: payments.\n")
        self.assertEqual(cc.resume_removed(self.MASTER, tailored), [])
        reworded = self.MASTER.replace(
            "Grew activation by 18 percent in six months",
            "Activation grew 18 percent over six months")
        self.assertEqual(cc.resume_removed(self.MASTER, reworded), [])

    def test_format_check_over_length_warns_plain_tiny_fails(self):
        over = cc.resume_format_check(self.MASTER, self.MASTER,
                                      rendered_pages=3, master_pages=2)
        self.assertTrue(over["passed"])  # flagged, never cut
        self.assertTrue(over["over_length"])
        self.assertTrue(any("never cut" in w for w in over["warnings"]))
        plain = cc.resume_format_check(
            self.MASTER, "Candidate Name\nSome plain text only.",
            rendered_pages=3, master_pages=2,
            rendered_bytes=9144, master_bytes=164406)
        self.assertFalse(plain["passed"])
        self.assertTrue(any("plain regenerated" in f
                            for f in plain["failures"]))
        self.assertIn("Professional Experience",
                      plain["missing_headings"])


if __name__ == "__main__":
    unittest.main()
