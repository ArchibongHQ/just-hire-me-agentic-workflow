"""Queue triage: no double counts, honest caps ETA, heal scope."""

import unittest
from datetime import datetime, timedelta, timezone

from pipeline.queue_triage import heal_candidates, triage_queues
from pipeline.tiers import classify_submission

NOW = datetime(2026, 12, 11, 19, 21, tzinfo=timezone.utc)


def job(jid, stage="packet_approved", host="jobs.lever.co", **kw):
    base = {"id": jid, "status": "approved", "workflowStage": stage,
            "company": f"Co{jid}", "jobUrl": f"https://{host}/x/{jid}",
            "createdAt": (NOW - timedelta(hours=3)).isoformat()}
    base.update(kw)
    return base


def packet(jid, passed=False):
    return {"jobId": jid, "status": "approved",
            "checklistPassed": passed}


class ReadyBucketsTest(unittest.TestCase):
    def test_buckets_sum_to_ready_and_headline_is_submittable(self):
        jobs = (
            [job(i, failedKeys=["submission_caps"]) for i in range(17)]
            + [job(100 + i, failedKeys=["knockout"]) for i in range(5)]
            + [job(200, failedKeys=["writing_compliance"]),
               job(201, failedKeys=["eligibility"]),
               job(202, failedKeys=["no_duplicate", "submission_caps"])]
        )
        out = triage_queues(jobs, now=NOW, today="2026-12-11")
        self.assertEqual(out["ready_total"], 25)
        self.assertEqual(
            sum(b["count"] for b in out["ready"].values()), 25)
        self.assertEqual(out["ready"]["caps_deferred"]["count"], 17)
        self.assertEqual(
            out["ready"]["knockout_awaiting_review"]["count"], 5)
        self.assertEqual(
            out["ready"]["writing_or_eligibility"]["count"], 2)
        self.assertEqual(out["ready"]["duplicate_blocked"]["count"], 1)
        self.assertEqual(out["headline_ready"], 0)

    def test_caps_eta_uses_five_per_hour_not_batch_capacity(self):
        jobs = [job(i, failedKeys=["submission_caps"])
                for i in range(17)]
        attempts = [{"host": "jobs.lever.co", "outcome": "started",
                     "createdAt": (NOW - timedelta(minutes=20 + i))
                     .isoformat()} for i in range(5)]
        out = triage_queues(jobs, attempts=attempts, now=NOW)
        caps = out["ready"]["caps_deferred"]
        # 17 at 5/hour needs 4 hourly windows, never 17/90 of an hour.
        self.assertEqual(caps["eta_hours"], 4)
        self.assertEqual(caps["hosts"][0]["cap_per_hour"], 5)
        self.assertTrue(caps["hosts"][0]["cap_frees_at"])

    def test_host_cap_full_defers_even_without_failed_key(self):
        attempts = [{"host": "jobs.lever.co", "outcome": "started",
                     "createdAt": (NOW - timedelta(minutes=5 + i))
                     .isoformat()} for i in range(5)]
        out = triage_queues([job(1), job(2, host="boards.greenhouse.io")],
                            attempts=attempts, now=NOW)
        self.assertEqual(out["ready"]["caps_deferred"]["count"], 1)
        self.assertEqual(out["headline_ready"], 1)


class HealScopeTest(unittest.TestCase):
    def test_needs_handoff_discards_not_heals(self):
        # Addendum: needs-handoff roles are discarded, not parked.
        # Heal covers the ready stage only; the handoff role counts
        # once as a discard candidate, in no active queue.
        jobs = [job(1), job(2, stage="needs_handoff"),
                job(3, stage="submitted", status="applied")]
        packets = [packet(1), packet(2), packet(3)]
        found = heal_candidates(jobs, packets)
        self.assertEqual([f["job"]["id"] for f in found], [1])
        out = triage_queues(jobs, packets, now=NOW)
        self.assertEqual(out["checklist_blocked"]["total"], 1)
        self.assertEqual(out["checklist_blocked"]["ready_stage"], 1)
        self.assertEqual(
            out["checklist_blocked"]["needs_handoff_stage"], 1)
        self.assertEqual(out["heal_queue"]["total"], 1)
        self.assertEqual(out["handoff_discard"]["job_ids"], [2])
        self.assertEqual(out["ready_total"], 1)

    def test_discarded_excluded_from_every_total(self):
        jobs = [job(1),
                job(2, stage="discarded", status="discarded",
                    discarded_at=NOW.isoformat(),
                    discard_reason="captcha"),
                job(3, stage="submitting", claimedNow=True,
                    status="discarded")]
        out = triage_queues(jobs, [packet(1), packet(2)], now=NOW,
                            today="2026-12-11")
        self.assertEqual(out["ready_total"], 1)
        self.assertEqual(out["discarded"]["total"], 2)
        self.assertEqual(out["movement"]["in_flight"], 0)
        self.assertEqual(out["movement"]["discarded_total"], 2)
        self.assertNotIn(2, out["sitting_totals"]["by_stage"].values())
        self.assertEqual(
            out["sitting_totals"]["discarded_total"], 2)


class MovementTest(unittest.TestCase):
    def test_applied_today_is_not_attempts_started(self):
        jobs = [job(1, stage="submitted", status="applied",
                    appliedAt=NOW.isoformat()),
                job(2, stage="submitting"),
                job(3, claimedNow=True)]
        attempts = [{"host": "jobs.lever.co", "outcome": "started",
                     "createdAt": NOW.isoformat()} for _ in range(3)]
        out = triage_queues(jobs, attempts=attempts, now=NOW,
                            today="2026-12-11")
        move = out["movement"]
        self.assertEqual(move["applied_today"], 1)
        self.assertEqual(move["attempts_started_today"], 3)
        self.assertEqual(move["attempts_today"],
                         {"started": 3, "submitted": 0,
                          "blocked": 0, "failed": 0})
        self.assertEqual(move["in_flight"], 2)
        self.assertEqual(move["claimed_now"], 1)


class WorkableTierTest(unittest.TestCase):
    def test_workable_is_clean_like_greenhouse_and_lever(self):
        for url in ("https://apply.workable.com/acme/j/ABC/apply/",
                    "https://boards.greenhouse.io/acme/jobs/1",
                    "https://jobs.lever.co/acme/1"):
            decision = classify_submission(url)
            self.assertEqual(decision.tier, "clean", url)
            self.assertFalse(decision.requires_user, url)

    def test_workable_preflight_blocker_still_hands_off(self):
        decision = classify_submission(
            "https://apply.workable.com/acme/j/ABC/apply/",
            preflight_blockers=[{"code": "captcha"}])
        self.assertEqual(decision.tier, "handoff")


if __name__ == "__main__":
    unittest.main()


class AttemptsSplitTest(unittest.TestCase):
    def test_attempts_today_splits_outcomes(self):
        outcomes = ["started", "started", "submitted",
                    "checklist_blocked", "blocked", "failed",
                    "handoff"]
        attempts = [{"host": "jobs.lever.co", "outcome": o,
                     "createdAt": NOW.isoformat()} for o in outcomes]
        attempts.append({"host": "jobs.lever.co", "outcome": "failed",
                         "createdAt": "2026-12-10T10:00:00+00:00"})
        out = triage_queues([], attempts=attempts, now=NOW,
                            today="2026-12-11")
        self.assertEqual(out["movement"]["attempts_today"],
                         {"started": 2, "submitted": 1,
                          "blocked": 2, "failed": 1})
        self.assertEqual(out["movement"]["attempts_started_today"], 2)


class PresetDefaultsTest(unittest.TestCase):
    def test_fit_60_and_unknown_ring_are_the_preset_defaults(self):
        from pipeline.auto_apply import (AutomaticApplications,
                                         DEFAULT_FIT_THRESHOLD,
                                         DEFAULT_RINGS)
        from pipeline.consent import DEFAULT_MIN_FIT
        from pipeline.throughput import CADENCE_MINUTES
        self.assertEqual(DEFAULT_FIT_THRESHOLD, 60.0)
        self.assertEqual(DEFAULT_MIN_FIT, 60)
        self.assertEqual(DEFAULT_RINGS, ("ring1", "ring2", "unknown"))
        preset = AutomaticApplications()
        self.assertFalse(preset.enabled)
        self.assertEqual(preset.fit_threshold, 60.0)
        self.assertIn("unknown", preset.rings)
        self.assertEqual(CADENCE_MINUTES, 5)
