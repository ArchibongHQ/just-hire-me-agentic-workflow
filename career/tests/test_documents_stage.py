"""Phase 4 tests: story bank, cover angles, interview, offer, gambit."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "writing"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jaw_writing.cover_angles import build_brief, one_page_check
from career.gambit import LABEL, GambitError, build_gambit
from career.interview_suite import build_pack
from career.offer_stage import Offer, offer_brief, salary_gap
from jaw_writing.story_bank import Story, StoryBank, StoryError

VERIFIED = Story(
    title="Rebuilt onboarding", situation="Activation was flat",
    action="Cut the flow to three steps",
    result="Activation rose 18 percent in one quarter",
    source="master CV, growth role", verified=True,
    skills=("growth", "onboarding"), metrics=("18 percent",))


class StoryBankTests(unittest.TestCase):
    def test_provenance_required(self):
        bank = StoryBank()
        with self.assertRaises(StoryError):
            bank.add(Story(title="X", situation="", action="",
                           result="Did a thing", source=""))

    def test_unverified_numbers_refused(self):
        bank = StoryBank()
        with self.assertRaises(StoryError):
            bank.add(Story(title="Y", situation="", action="",
                           result="Grew revenue 40 percent",
                           source="owner note", verified=False))

    def test_export_verified_with_provenance(self):
        bank = StoryBank()
        bank.add(VERIFIED)
        bank.add(Story(title="Quiet win", situation="", action="",
                       result="Shipped the import tool",
                       source="owner note", verified=False))
        exported = bank.export()
        self.assertEqual(len(exported), 1)
        self.assertEqual(exported[0]["provenance"],
                         "master CV, growth role")


class CoverAngleTests(unittest.TestCase):
    def test_brief_uses_verified_facts_only(self):
        brief = build_brief(company="Acme", title="Product Manager",
                            role_text="growth and scale challenge",
                            stories=[VERIFIED])
        self.assertEqual(brief["facts"][0]["provenance"],
                         "master CV, growth role")
        self.assertEqual(brief["word_budget"], 350)

    def test_brief_refuses_without_verified_story(self):
        with self.assertRaises(ValueError):
            build_brief(company="Acme", title="PM", role_text="growth",
                        stories=[])

    def test_one_page_check(self):
        self.assertTrue(one_page_check("word " * 300)["fits_one_page"])
        self.assertFalse(one_page_check("word " * 400)["fits_one_page"])


class InterviewOfferGambitTests(unittest.TestCase):
    def test_pack_maps_stories_and_holds(self):
        pack = build_pack(company="Acme", title="Product Manager",
                          role_text="growth onboarding activation",
                          stories=[VERIFIED])
        self.assertEqual(pack["send_policy"], "hold")
        self.assertEqual(pack["behavioural"][0]["story"],
                         "Rebuilt onboarding")

    def test_offer_held_with_gap(self):
        offer = Offer(company="Acme", title="PM", base=90000,
                      bonus_target_pct=10)
        self.assertEqual(salary_gap(offer, 100000)["gap"], 10000)
        brief = offer_brief(offer, 100000)
        self.assertEqual(brief["state"], "hold_for_owner")
        self.assertFalse(brief["accept_allowed"])
        self.assertTrue(brief["contract_walk"])

    def test_gambit_labelled_manual_never_auto(self):
        draft = build_gambit(company="Acme",
                             problem_hypothesis="onboarding leaks users",
                             stories=[VERIFIED])
        self.assertIn(LABEL, draft["body"])
        self.assertTrue(draft["synthetic"])
        self.assertFalse(draft["auto_send"])
        with self.assertRaises(GambitError):
            build_gambit(company="Acme", problem_hypothesis="x",
                         stories=[VERIFIED], drafts_this_week=1)


if __name__ == "__main__":
    unittest.main()
