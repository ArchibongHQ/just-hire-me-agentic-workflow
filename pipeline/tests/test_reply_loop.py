"""Phase 3 tests: reply tiers, cadence, patterns, golden replay."""

import json
import unittest
from datetime import date
from pathlib import Path

from pipeline.followup_cadence import next_step
from pipeline.patterns import calibrate, channel_patterns
from pipeline.reply_classify import classify_reply

GOLDEN = Path(__file__).parent / "golden" / "reply_golden.json"


class GoldenReplayTests(unittest.TestCase):
    def test_golden_replay(self):
        cases = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 7)
        for case in cases:
            with self.subTest(case=case["name"]):
                verdict = classify_reply(
                    case["subject"], case["body"],
                    company=case["company"], title=case["title"],
                    sender=case["sender"])
                self.assertEqual(verdict.category, case["category"])
                self.assertEqual(verdict.tier, case["tier"])
                self.assertTrue(verdict.evidence or
                                case["category"] == "unknown")


class ReplyTierTests(unittest.TestCase):
    def test_assessment_and_info_hold(self):
        for body in ("Please complete an assessment this week.",
                     "Please provide your right to work documents."):
            verdict = classify_reply("Product Manager at Acme", body,
                                     company="Acme",
                                     title="Product Manager")
            self.assertEqual(verdict.tier, "hold")

    def test_sender_domain_exact_match(self):
        verdict = classify_reply(
            "Update", "We regret to inform you about the "
            "Product Manager role.", company="Acme",
            title="Product Manager", sender="jobs@acme.example")
        self.assertTrue(verdict.exact_match)
        self.assertEqual(verdict.tier, "auto")


class CadenceTests(unittest.TestCase):
    def step(self, today, **kwargs):
        defaults = dict(date_applied=date(2026, 12, 1), today=today,
                        status="Submitted", drafts_created=0)
        defaults.update(kwargs)
        return next_step(**defaults)

    def test_reminder_then_drafts(self):
        self.assertEqual(self.step(date(2026, 12, 8)).step.kind, "reminder")
        first = self.step(date(2026, 12, 11))
        self.assertEqual(first.step.kind, "draft_1")
        self.assertEqual(first.send_policy, "hold")  # default conservative
        auto = self.step(date(2026, 12, 11), auto_send_first=True)
        self.assertEqual(auto.send_policy, "auto")
        second = self.step(date(2026, 12, 18), drafts_created=1,
                           auto_send_first=True)
        self.assertEqual(second.step.kind, "draft_2")
        self.assertEqual(second.send_policy, "hold")

    def test_stop_conditions(self):
        self.assertFalse(self.step(date(2026, 12, 20), replied=True).due)
        self.assertFalse(self.step(date(2026, 12, 20),
                                   status="Rejected").due)
        self.assertEqual(self.step(date(2026, 12, 20),
                                   status="Interview").send_policy, "hold")
        self.assertFalse(self.step(date(2026, 12, 20),
                                   drafts_created=2).due)


class PatternTests(unittest.TestCase):
    def test_channel_patterns_small_sample_labelled(self):
        rows = [{"source": "board-a", "status": "Rejected"}] * 3
        report = channel_patterns(rows)
        self.assertFalse(report[0]["sufficient_data"])
        self.assertIn("too few", report[0]["advisory"])

    def test_calibrate_advisory_only(self):
        rows = ([{"fit_score": 85, "status": "Rejected"}] * 25)
        result = calibrate(rows)
        self.assertTrue(result["advisory_only"])
        self.assertFalse(result["mutates_scores"])
        band = [b for b in result["bands"] if b["band"] == "80-89"][0]
        self.assertIn("overstates", band["advisory"])


if __name__ == "__main__":
    unittest.main()
