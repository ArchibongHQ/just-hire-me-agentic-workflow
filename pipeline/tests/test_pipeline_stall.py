"""Pipeline stall fixes (v0.6.8).

Four stalls, one test group each:
1. Absence statements recorded as knockout questions hard-blocked
   packets. Absence of wording is not a question.
2. Auto-apply excluded unclear eligibility, so fitting roles with
   no restriction evidence never auto-approved.
3. Self-heal and dispatch requeued unhealable blocks every pass
   and started no agents for passing work behind them.
4. Ready counts included discarded and superseded packets.
"""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipeline.auto_apply import (
    AutomaticApplications, evaluate_automatic_application,
)
from pipeline.checklist_checks import knockout_verdict, self_heal_plan
from pipeline.dispatch import plan_dispatch
from pipeline.queue_triage import heal_candidates, triage_queues

NOW = datetime(2026, 12, 14, 1, 48, tzinfo=timezone.utc)

JOB = {"id": 7, "title": "Product Manager", "company": "Acme",
       "status": "awaiting_approval", "fit_score": 90,
       "ring": "ring1", "eligibility": "unclear",
       "apply_url": "https://boards.greenhouse.io/acme/jobs/7"}


def preset(**kw):
    base = {"enabled": True, "fit_threshold": 76,
            "rings": ["ring1", "ring2", "ring3"],
            "allowed_eligibility": ["nigeria", "emea_africa",
                                    "worldwide",
                                    "relocation_sponsorship"]}
    base.update(kw)
    return AutomaticApplications.from_dict(base)


class KnockoutAbsenceTest(unittest.TestCase):
    def test_absence_statements_are_not_questions(self):
        verdict = knockout_verdict([
            "No sponsorship wording shown",
            "No work authorisation wording shown",
            "No job description wording shown",
            "Sponsorship not mentioned in the posting",
            {"question": "No right-to-work wording recorded",
             "verdict": "knockout"},
            {"question": "Work authorisation wording absent",
             "verdict": "ambiguous"},
        ])
        self.assertTrue(verdict["passed"], verdict)
        self.assertEqual(verdict["unanswered"], [])
        self.assertEqual(len(verdict["absence"]), 6)

    def test_explicit_no_sponsor_wording_still_gates(self):
        for text in (
                "No visa sponsorship available.",
                "We are unable to sponsor visas.",
                "Applicants must have the right to work in the US.",
                "US citizens only.",
                "Will you now or in the future require sponsorship?",
                "Are you legally authorised to work in this country?"):
            verdict = knockout_verdict([text])
            self.assertFalse(verdict["passed"], text)
            self.assertEqual(verdict["unanswered"], [text], text)

    def test_ambiguous_only_for_real_wording_unclear_country(self):
        verdict = knockout_verdict(
            ["Applicants must have work authorisation."])
        self.assertFalse(verdict["passed"])
        self.assertEqual(verdict["ambiguous"],
                         ["Applicants must have work authorisation."])
        explicit = knockout_verdict(
            ["Applicants must have work authorisation for Germany."])
        self.assertFalse(explicit["passed"])
        self.assertEqual(explicit["ambiguous"], [])

    def test_answered_real_question_passes(self):
        question = "Will you require sponsorship?"
        verdict = knockout_verdict(
            ["No sponsorship wording shown", question],
            {question: "Yes, sponsorship needed"})
        self.assertTrue(verdict["passed"], verdict)

    def test_store_error_entry_fails_closed(self):
        verdict = knockout_verdict(
            ["knockout answers unverified (store error: boom)"])
        self.assertFalse(verdict["passed"])


class AutoApplyUnclearTest(unittest.TestCase):
    def test_existing_settings_without_unclear_now_pass_unclear(self):
        # The live board preset: fit 76, rings 1-3, four tags, no
        # unclear. Unclear means no restriction evidence, so it
        # passes the auto gate. The checklist still gates sending.
        decision = evaluate_automatic_application(preset(), JOB)
        self.assertTrue(decision.auto_approved, decision.reasons)
        proof = {p["parameter"]: p
                 for p in decision.parameter_match}
        self.assertTrue(proof["eligibility"]["passed"])

    def test_fit_threshold_not_lowered(self):
        decision = evaluate_automatic_application(
            preset(), {**JOB, "fit_score": 75})
        self.assertFalse(decision.auto_approved)
        self.assertTrue(any("fit_below_threshold" in r
                            for r in decision.reasons))

    def test_country_restricted_still_excluded(self):
        decision = evaluate_automatic_application(
            preset(), {**JOB, "eligibility": "country_restricted"})
        self.assertFalse(decision.auto_approved)
        self.assertTrue(any("eligibility" in r
                            for r in decision.reasons))

    def test_explicit_exclude_list_can_exclude_unclear(self):
        decision = evaluate_automatic_application(
            preset(excluded_eligibility=["unclear"]), JOB)
        self.assertFalse(decision.auto_approved)
        self.assertTrue(any("eligibility_excluded" in r
                            for r in decision.reasons))
        stored = preset(excluded_eligibility=["unclear"]).to_dict()
        self.assertEqual(stored["excluded_eligibility"], ["unclear"])

    def test_default_settings_include_unclear(self):
        self.assertIn("unclear",
                      AutomaticApplications().allowed_eligibility)


def ready_job(jid, **kw):
    base = {"id": jid, "status": "approved",
            "workflowStage": "packet_approved",
            "company": f"Co{jid}",
            "jobUrl": f"https://boards.example.com/{jid}"}
    base.update(kw)
    return base


def blocked_packet(jid, **kw):
    base = {"jobId": jid, "status": "approved",
            "checklistPassed": False}
    base.update(kw)
    return base


class HealWaitingTest(unittest.TestCase):
    def test_unhealable_blocks_wait_not_heal(self):
        jobs = [ready_job(1, failedKeys=["knockout"]),
                ready_job(2, failedKeys=["no_duplicate"]),
                ready_job(3, failedKeys=["eligibility"]),
                ready_job(4, failedKeys=["writing_compliance"]),
                ready_job(5, failedKeys=["knockout",
                                          "writing_compliance"])]
        packets = [blocked_packet(i) for i in range(1, 6)]
        found = heal_candidates(jobs, packets)
        self.assertEqual([f["job"]["id"] for f in found], [4, 5])
        out = triage_queues(jobs, packets, now=NOW)
        self.assertEqual(out["heal_queue"]["total"], 2)
        self.assertEqual(out["heal_queue"]["waiting_unhealable"], 3)
        self.assertEqual(
            out["heal_queue"]["waiting_job_ids"], [1, 2, 3])

    def test_self_heal_plan_marks_waiting_items(self):
        plan = self_heal_plan([
            {"name": "knockout_questions_checked", "passed": False},
            {"name": "no_duplicate_application", "passed": False},
            {"name": "eligibility_tag_present_not_restricted",
             "passed": False},
            {"name": "writing_plain", "passed": False},
        ])
        by_item = {p["item"]: p for p in plan}
        for name in ("knockout_questions_checked",
                     "no_duplicate_application",
                     "eligibility_tag_present_not_restricted"):
            self.assertTrue(by_item[name]["waiting"], name)
            self.assertFalse(by_item[name]["healable"], name)
            self.assertFalse(by_item[name]["waived"], name)
        self.assertTrue(by_item["writing_plain"]["healable"])
        self.assertFalse(by_item["writing_plain"]["waiting"])

    def test_dispatch_waiting_never_dispatched_or_queued(self):
        records = [
            {"job_id": 1, "status": "waiting",
             "wait_reason": "waiting: knockout review",
             "apply_url": "https://boards.example.com/1"},
            {"job_id": 2, "status": "queued",
             "apply_url": "https://boards.example.com/2"},
        ]
        plan = plan_dispatch(records, {}, now=NOW, cpu_count=4,
                             load1=0)
        by_id = {a["job_id"]: a for a in plan["assignments"]}
        self.assertEqual(by_id[1]["status"], "waiting")
        self.assertEqual(by_id[2]["status"], "dispatched")
        self.assertEqual(plan["report"]["waiting"], 1)
        self.assertEqual(plan["report"]["queued"], 0)
        self.assertEqual(plan["report"]["dispatched"], 1)


class ReadyCountsTest(unittest.TestCase):
    def test_discarded_and_superseded_packets_not_ready(self):
        jobs = [ready_job(1),
                ready_job(2, status="discarded",
                          workflowStage="discarded",
                          discarded_at=NOW.isoformat()),
                ready_job(3),
                ready_job(4, discarded_at=NOW.isoformat())]
        packets = [
            {"jobId": 1, "status": "approved",
             "checklistPassed": True},
            {"jobId": 2, "status": "approved",
             "checklistPassed": True},
            {"jobId": 3, "status": "superseded",
             "checklistPassed": True},
            {"jobId": 4, "status": "approved",
             "checklistPassed": True},
        ]
        out = triage_queues(jobs, packets, now=NOW)
        self.assertEqual(out["ready_total"], 1)
        self.assertEqual(out["headline_ready"], 1)
        self.assertEqual(
            out["ready"]["submittable_now"]["job_ids"], [1])


if __name__ == "__main__":
    unittest.main()
