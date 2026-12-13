"""Missed-hunt catch-up (proposal Item 2).

Expected hunts come from the hunt_times setting. A slot counts as run
when a scan run starts near it. Missed slots show in the digest, and
one catch-up rerun per start is allowed, respecting source rate caps.
"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))

from discovery.catchup import (catchup_decision, format_gap,
                               missed_slots)


def at(hour, minute=0):
    return datetime(2026, 12, 13, hour, minute, tzinfo=timezone.utc)


class MissedSlotsTest(unittest.TestCase):
    TIMES = "06:00, 09:00, 12:00, 15:00, 18:00"

    def test_past_slots_without_scan_run_are_missed(self):
        missed = missed_slots(at(13), self.TIMES, [])
        self.assertEqual(missed, ["06:00", "09:00", "12:00"])

    def test_scan_run_near_slot_covers_it(self):
        runs = [{"started_at": "2026-12-13T06:05:00+00:00"},
                {"created_at": "2026-12-13T09:40:00+00:00"}]
        self.assertEqual(missed_slots(at(13), self.TIMES, runs), ["12:00"])

    def test_future_and_grace_slots_not_missed_yet(self):
        self.assertEqual(missed_slots(at(6, 20), self.TIMES, []), [])
        self.assertEqual(missed_slots(at(5), self.TIMES, []), [])

    def test_yesterday_runs_do_not_cover_today(self):
        runs = [{"started_at": "2026-12-12T06:05:00+00:00"}]
        self.assertEqual(missed_slots(at(7), self.TIMES, runs), ["06:00"])


class DecisionTest(unittest.TestCase):
    def test_one_catchup_when_missed_and_caps_allow(self):
        decision = catchup_decision(missed=["06:00"], runs_today=0,
                                    catchups_today=0)
        self.assertTrue(decision["run"])
        self.assertEqual(decision["reason"], "missed_hunts")

    def test_no_second_catchup_same_day(self):
        decision = catchup_decision(missed=["06:00"], runs_today=3,
                                    catchups_today=1)
        self.assertFalse(decision["run"])
        self.assertEqual(decision["reason"], "already_caught_up")

    def test_rate_cap_blocks_catchup(self):
        decision = catchup_decision(missed=["06:00"], runs_today=10,
                                    catchups_today=0, daily_run_cap=10)
        self.assertFalse(decision["run"])
        self.assertEqual(decision["reason"], "rate_cap")

    def test_nothing_missed_no_run(self):
        decision = catchup_decision(missed=[], runs_today=2,
                                    catchups_today=0)
        self.assertFalse(decision["run"])


class DigestGapTest(unittest.TestCase):
    def test_gap_line_names_slots(self):
        line = format_gap(["06:00", "09:00"])
        self.assertIn("06:00", line)
        self.assertIn("09:00", line)
        self.assertIn("missed", line.lower())

    def test_no_gap_no_line(self):
        self.assertEqual(format_gap([]), "")

    def test_digest_carries_gap(self):
        sys.path.insert(0, str(PACKAGE / "jaw_platform"))
        from jaw_platform.digest import build_digest
        digest = build_digest([], missed_hunts=["06:00"])
        self.assertIn("06:00", digest["text"])
        clean = build_digest([])
        self.assertNotIn("missed", clean["text"].lower())


if __name__ == "__main__":
    unittest.main()
