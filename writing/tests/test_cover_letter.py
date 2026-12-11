"""Cover-letter standard tests: builder, renderer, structure gate.

The defective fragment case is the live failure this standard closes:
a pitch paragraph plus a name and email, with no greeting, header,
date, closing, thanks, interview invite, or sign-off. It must fail.
A compliant letter must pass. Stdlib unittest only.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jaw_writing import (  # noqa: E402
    build_cover_letter, check_cover_letter_spelling,
    check_cover_letter_structure, cover_letter_body_paragraphs,
    cover_letter_subject, render_cover_letter)

PROFILE = {"full_name": "Peter Example",
           "email": "peter@example.com",
           "phone": "+234 801 234 5678", "location": "Lagos"}
JOB = {"title": "Product Manager", "company": "OmniRetail"}
DATE = "2026-12-11"

# The defective body: starts with the pitch, ends with name and
# contact. No greeting, header, date, company or position line,
# closing, thanks, interview invite, sign-off, or enclosure.
DEFECTIVE = (
    "I rebuilt a marketplace dispatch and pricing engine that cut "
    "late deliveries by a fifth and lifted repeat orders across "
    "three cities. The work matches the operations problems in "
    "your posting.\n\n"
    "Peter Example\npeter@example.com")


def compliant(**kwargs):
    packet = {"wins": [
        "I rebuilt a marketplace dispatch and pricing engine that "
        "cut late deliveries by a fifth.",
        "I led the pricing work that lifted repeat orders across "
        "three cities."]}
    return build_cover_letter(packet, PROFILE, JOB, date_value=DATE,
                              **kwargs)


class BuilderTests(unittest.TestCase):
    def test_built_letter_is_compliant_and_complete(self):
        out = compliant()
        text = out["text"]
        self.assertTrue(out["structure"]["passed"], out["structure"])
        self.assertEqual(out["missing_fields"], [])
        for needle in ("Peter Example", "peter@example.com",
                       "11 December 2026", "Company: OmniRetail",
                       "Position: Product Manager",
                       "Dear Hiring Manager,",
                       "Product Manager role at OmniRetail",
                       "Thank you", "interview", "Sincerely,",
                       "Resume Encl."):
            self.assertIn(needle, text)
        self.assertEqual(out["subject"],
                         "Application: Product Manager - Peter Example")
        self.assertEqual(len(cover_letter_body_paragraphs(text)), 4)
        self.assertEqual(text.count(chr(0x2014)), 0)
        self.assertEqual(text.count(chr(0x2013)), 0)

    def test_named_greeting_and_referral(self):
        out = compliant(hiring_manager="Adaeze Okafor",
                        referral="Chidi Bello")
        self.assertIn("Dear Adaeze Okafor,", out["text"])
        self.assertIn("Chidi Bello referred me", out["text"])
        self.assertTrue(out["structure"]["passed"], out["structure"])

    def test_fragment_draft_is_wrapped_never_sent_as_is(self):
        out = build_cover_letter({"cover_letter": DEFECTIVE}, PROFILE,
                                 JOB, date_value=DATE)
        self.assertTrue(out["structure"]["passed"], out["structure"])
        self.assertIn("Dear Hiring Manager,", out["text"])
        self.assertIn("dispatch and pricing engine", out["text"])
        self.assertNotEqual(out["text"].strip(), DEFECTIVE)

    def test_compliant_supplied_letter_is_kept(self):
        letter = compliant()["text"]
        out = build_cover_letter({"cover_letter": letter}, PROFILE,
                                 JOB, date_value=DATE)
        self.assertEqual(out["source"], "supplied_letter")
        self.assertTrue(out["structure"]["passed"])

    def test_subject_clean_unless_jd_dictates(self):
        self.assertEqual(
            cover_letter_subject("Analyst", "Example Candidate"),
            "Application: Analyst - Example Candidate")
        self.assertEqual(
            cover_letter_subject("Analyst", "Example Candidate",
                                 jd_subject="Ref 42: Analyst"),
            "Ref 42: Analyst")
        out = build_cover_letter(
            {"wins": ["I cut report time by 42 percent."]}, PROFILE,
            {**JOB, "jd_subject": "OmniRetail PM application"},
            date_value=DATE)
        self.assertEqual(out["subject"], "OmniRetail PM application")

    def test_salary_only_when_asked(self):
        plain = compliant(salary_line="My salary expectation is "
                                      "NGN 1,500,000 per month.")
        self.assertNotIn("salary", plain["text"].casefold())
        asked = compliant(salary_asked=True,
                          salary_line="My salary expectation is "
                                      "NGN 1,500,000 per month.")
        self.assertIn("salary expectation", asked["text"])
        self.assertTrue(asked["structure"]["passed"],
                        asked["structure"])

    def test_wins_capped_at_two_and_not_copied_from_resume(self):
        resume = "Peter Example\n- Led pricing work in three cities.\n"
        out = build_cover_letter(
            {"wins": ["Led pricing work in three cities.",
                      "I cut late deliveries by a fifth.",
                      "I shipped the driver app."]},
            PROFILE, JOB, date_value=DATE, resume_text=resume)
        self.assertEqual(
            out["wins_dropped_verbatim_from_resume"],
            ["Led pricing work in three cities."])
        self.assertEqual(len(out["wins_used"]), 2)
        self.assertTrue(out["structure"]["passed"], out["structure"])

    def test_missing_facts_listed_not_invented(self):
        out = build_cover_letter({}, {}, {}, date_value=DATE)
        self.assertIn("candidate_name", out["missing_fields"])
        self.assertIn("company", out["missing_fields"])
        self.assertIn("wins", out["missing_fields"])

    def test_render_returns_text(self):
        text = render_cover_letter(
            {"wins": ["I cut late deliveries by a fifth."]},
            PROFILE, JOB, date_value=DATE)
        self.assertTrue(check_cover_letter_structure(
            text, company="OmniRetail",
            title="Product Manager")["passed"])


class StructureGateTests(unittest.TestCase):
    def test_defective_fragment_fails_with_named_gaps(self):
        result = check_cover_letter_structure(
            DEFECTIVE, company="OmniRetail", title="Product Manager")
        self.assertFalse(result["passed"])
        for failure in ("header_contact", "date_present",
                        "company_line", "position_line", "greeting",
                        "opening_names_role_company",
                        "body_wins_present", "closing_thanks",
                        "closing_interest", "interview_invite",
                        "sign_off_sincerely", "resume_encl"):
            self.assertIn(failure, result["failures"])

    def test_compliant_letter_passes_without_caller_facts(self):
        # Company and role are read back from the header lines and
        # must be repeated in the opening.
        result = check_cover_letter_structure(compliant()["text"])
        self.assertTrue(result["passed"], result["failures"])

    def test_wrong_company_in_opening_fails(self):
        text = compliant()["text"].replace(
            "role at OmniRetail. The role excites",
            "role at OtherRetail. The role excites")
        result = check_cover_letter_structure(
            text, company="OmniRetail", title="Product Manager")
        self.assertIn("opening_names_role_company",
                      result["failures"])

    def test_generic_greeting_fails(self):
        text = compliant()["text"].replace("Dear Hiring Manager,",
                                           "Dear team,")
        result = check_cover_letter_structure(text)
        self.assertIn("greeting", result["failures"])

    def test_over_one_page_fails(self):
        text = compliant()["text"].replace(
            "Thank you for considering",
            (" ".join(["word"] * 500)
             + " Thank you for considering"))
        result = check_cover_letter_structure(text)
        self.assertIn("length_one_page", result["failures"])

    def test_salary_wording_fails_unless_asked(self):
        text = compliant()["text"].replace(
            "Thank you for considering",
            "My salary expectation is firm. Thank you for considering")
        self.assertIn("no_salary_unless_asked",
                      check_cover_letter_structure(text)["failures"])
        self.assertNotIn(
            "no_salary_unless_asked",
            check_cover_letter_structure(
                text, salary_asked=True)["failures"])

    def test_banned_dashes_fail(self):
        for dash in (chr(0x2014), chr(0x2013)):
            text = compliant()["text"].replace(
                "Thank you", f"Thank you {dash} truly")
            result = check_cover_letter_structure(text)
            self.assertIn("banned_dash_zero", result["failures"])

    def test_spelling_check_flags_common_typos(self):
        result = check_cover_letter_spelling(
            "I will recieve teh interveiw invite.")
        self.assertFalse(result["passed"])
        words = {t["word"] for t in result["typos"]}
        self.assertEqual(words, {"recieve", "teh", "interveiw"})
        self.assertTrue(check_cover_letter_spelling(
            compliant()["text"])["passed"])


if __name__ == "__main__":
    unittest.main()
