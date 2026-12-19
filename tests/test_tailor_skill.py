"""Tailor skill agrees with the rulebook (proposal Item 11).

The versioned skill is what agents load; RULEBOOK.md is the source of
truth. If one changes without the other, this test fails.
"""
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
SKILL = PACKAGE / "skills" / "jhm-tailor" / "SKILL.md"

SHARED_RULES = [
    "Removed from master: nothing",
    "450 words",
    "Resume Encl",
    "Humanizer plus unslop",
    "Never invented",
    "Requirement-evidence map",
    "ASD-STE100",
    "technical writing only",
    "bounded warmth",
    "https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/",
    "https://writingcenter.fas.harvard.edu/pages/brief-guides-writing-disciplines",
]


class TailorSkillTest(unittest.TestCase):
    def test_skill_exists_versioned(self):
        self.assertTrue(SKILL.exists())
        text = SKILL.read_text(encoding="utf-8")
        self.assertIn("version:", text)
        self.assertIn("name: jhm-tailor", text)

    def test_skill_and_rulebook_agree(self):
        skill = " ".join(SKILL.read_text(encoding="utf-8").lower().split())
        rulebook = " ".join((PACKAGE / "RULEBOOK.md").read_text(
            encoding="utf-8").lower().split())
        for rule in SHARED_RULES:
            self.assertIn(rule.lower(), skill, rule)
            self.assertIn(rule.lower(), rulebook, rule)

    def test_output_schema_named(self):
        text = SKILL.read_text(encoding="utf-8")
        for field in ("tailored_resume", "cover_letter", "diff_proof",
                      "evidence_map", "knockout_answers"):
            self.assertIn(field, text)


if __name__ == "__main__":
    unittest.main()
