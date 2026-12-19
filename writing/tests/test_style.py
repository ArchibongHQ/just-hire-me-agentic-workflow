"""Style tests: STE checker, humanizer, variation, guards, keyword cap.

Run from the package root:  python3 -m unittest discover writing/tests
or from writing/:           python3 -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jaw_writing import (  # noqa: E402
    check_keyword_synonym_cap, check_no_detector_promise, check_ste,
    check_writing_genre, WRITING_TEACHERS,
    humanize, pick_variant, variation_plan, variation_seed, voice_profile)

MASTER = ("Candidate Name\ncandidate@example.com\n\nExperience\n"
          "- Led a team of 6 and cut report time by 42% in 2025.\n"
          "- Built SQL dashboards used by 300 staff each week.\n")


class SteTests(unittest.TestCase):
    def test_long_passive_filler_hedge_plain_word(self):
        text = ("The report was written by the team over a very long "
                "period of time by everyone who was involved in the "
                "project from the start until the end of it all. "
                "We just utilize synergy, and maybe it helps.")
        result = check_ste(text)
        kinds = {i["kind"] for i in result["issues"]}
        self.assertFalse(result["passed"])
        self.assertIn("sentence_too_long", kinds)
        self.assertIn("passive_voice", kinds)
        self.assertIn("filler", kinds)
        self.assertIn("hedge", kinds)
        self.assertIn("plain_word", kinds)
        self.assertGreater(result["passive_ratio"], 0)

    def test_clean_text_passes(self):
        result = check_ste("I led a team of 6. We cut report time by 42%. "
                           "The board used the report each week.")
        self.assertTrue(result["passed"], result["issues"])

    def test_cover_and_email_over_25_words_no_ste_fail(self):
        text = ("Thank you for reading my application for the analyst "
                "role because the work matches the reporting projects "
                "I led for the operations team during the last two "
                "years in a busy regional service centre.")
        self.assertGreater(len(text.split()), 25)
        for genre in ("cover_letter", "email", "official", "resume"):
            result = check_writing_genre(text, genre=genre)
            self.assertTrue(result["passed"], (genre, result))
            self.assertFalse(result["ste_applies"], genre)
            self.assertNotIn("sentence_too_long",
                             {i["kind"] for i in result["issues"]})

    def test_technical_instruction_over_20_words_flagged(self):
        text = ("Open the settings page and select the export option "
                "then choose the file format and confirm the folder "
                "before you start the download for the full archive.")
        self.assertGreater(len(text.split()), 20)
        result = check_writing_genre(text, genre="technical")
        self.assertTrue(result["ste_applies"])
        self.assertFalse(result["passed"])
        self.assertIn("sentence_too_long",
                      {i["kind"] for i in result["issues"]})

    def test_stock_warmth_flagged_bounded_warmth_clean(self):
        stock = check_writing_genre(
            "I hope this email finds you well. I am thrilled to apply.",
            genre="email")
        self.assertIn("stock_warmth", {i["kind"] for i in stock["issues"]})
        bounded = check_writing_genre(
            "Thank you for the interview on Tuesday. I led the report.",
            genre="email")
        self.assertNotIn("stock_warmth",
                         {i["kind"] for i in bounded["issues"]})

    def test_five_teachers_exact_urls(self):
        urls = {t["name"]: t["url"] for t in WRITING_TEACHERS}
        self.assertEqual(
            urls["George Orwell"],
            "https://www.orwellfoundation.com/the-orwell-foundation/"
            "orwell/essays-and-other-works/politics-and-the-english-language/")
        self.assertEqual(
            urls["Harvard Writing Center"],
            "https://writingcenter.fas.harvard.edu/pages/"
            "brief-guides-writing-disciplines")
        self.assertEqual(len(WRITING_TEACHERS), 5)

    def test_adjective_participle_is_not_passive(self):
        result = check_ste("The role is based in the main office.")
        self.assertNotIn("passive_voice",
                         {i["kind"] for i in result["issues"]})


class HumanizerTests(unittest.TestCase):
    def test_pattern_groups_found_and_fixed_numbers_kept(self):
        text = ("I am writing to express my interest in the role. "
                "Furthermore, we delve into cutting-edge tools that "
                "serve as proof. Revenue grew 42% in 2025.")
        result = humanize(text)
        groups = {t["group"] for t in result["tells_found"]}
        self.assertTrue({"stock_opening", "formulaic_transitions",
                         "promotional_adjectives"} <= groups)
        self.assertTrue(result["tells_fixed"])
        self.assertIn("42%", result["text"])
        self.assertIn("2025", result["text"])
        self.assertNotIn("delve", result["text"].lower())
        self.assertIsNone(result["detector_promise"])

    def test_master_lines_never_rewritten_add_only(self):
        master_line = "Led a team of 6 and cut report time by 42% in 2025."
        # A tell inside a master sentence: reported, not fixed.
        master = MASTER + "- We delve into data for the weekly board pack.\n"
        text = ("We delve into data for the weekly board pack. "
                "Furthermore, I apply for this role.")
        result = humanize(text, master=master)
        self.assertIn("We delve into data for the weekly board pack.",
                      result["text"])
        self.assertNotIn("Furthermore", result["text"])
        self.assertTrue(any(s["reason"].startswith("master line")
                            for s in result["tells_not_fixed"]))
        self.assertIn(master_line.split(" and ")[0], MASTER)

    def test_voice_sample_override(self):
        sample = ("Furthermore, I write short notes. Moreover, I keep "
                  "them plain. I don't pad them out.")
        profile = voice_profile(sample)
        self.assertIn("formulaic_transitions",
                      profile["allowed_pattern_groups"])
        self.assertTrue(profile["uses_contractions"])
        result = humanize("Furthermore, I led the work.",
                          voice_sample=sample)
        self.assertIn("Furthermore", result["text"])
        self.assertTrue(any("voice sample" in s["reason"]
                            for s in result["tells_not_fixed"]))

    def test_report_only_patterns_not_invented_away(self):
        result = humanize("Experts say this is not just a tool, but a "
                          "platform for teams.")
        groups = {t["group"] for t in result["tells_found"]}
        self.assertIn("vague_attribution", groups)
        self.assertIn("negative_parallelism", groups)
        self.assertTrue(result["tells_not_fixed"])


class VariationTests(unittest.TestCase):
    def test_seed_reproducible_and_varies_per_application(self):
        a = variation_seed("Example Ltd", "Analyst", "app-1")
        b = variation_seed("Example Ltd", "Analyst", "app-1")
        c = variation_seed("Example Ltd", "Analyst", "app-2")
        self.assertEqual(a, b)
        self.assertNotEqual(a["seed"], c["seed"])

    def test_pick_variant_avoids_recent(self):
        openings = ["Opening one.", "Opening two.", "Opening three."]
        seed = variation_seed("Example Ltd", "Analyst", "app-1")
        first = pick_variant(openings, seed)
        second = pick_variant(openings, seed, avoid=[first])
        self.assertNotEqual(first, second)
        plan = variation_plan("Example Ltd", "Analyst", "app-1",
                              openings=openings, structures=["a", "b"])
        self.assertIn(plan["opening"], openings)
        self.assertIn("never facts", plan["rule"])


class GuardTests(unittest.TestCase):
    def test_detector_promise_flagged_disclaimer_clean(self):
        bad = check_no_detector_promise(
            "This text will pass any AI detector, guaranteed human score.")
        self.assertFalse(bad["passed"])
        good = check_no_detector_promise(
            "We do not promise to pass any AI detector.")
        self.assertTrue(good["passed"], good["issues"])

    def test_keyword_synonym_cap_advisory_not_gate(self):
        text = " ".join(["SQL"] * 6 + ["structured query language"] * 2)
        result = check_keyword_synonym_cap(
            text, {"sql": ["structured query language"]}, master=MASTER)
        self.assertFalse(result["passed"])
        self.assertFalse(result["is_gate"])
        kinds = {i["kind"] for i in result["issues"]}
        self.assertIn("keyword_over_cap", kinds)
        self.assertIn("synonym_group_over_cap", kinds)

    def test_unsupported_keyword_flagged_never_claimed(self):
        result = check_keyword_synonym_cap(
            "Deep Kubernetes experience.", ["kubernetes"], master=MASTER)
        self.assertIn("unsupported_keyword",
                      {i["kind"] for i in result["issues"]})
        ok = check_keyword_synonym_cap("SQL dashboards.", ["sql"],
                                       master=MASTER)
        self.assertTrue(ok["passed"], ok["issues"])


if __name__ == "__main__":
    unittest.main()


class MandatoryWritingPassTests(unittest.TestCase):
    def test_banned_dash_zero_tolerance_no_voice_override(self):
        from jaw_writing import mandatory_writing_pass
        banned = chr(0x2014)
        sample = f"I write like this {banned} short notes {banned} plain."
        result = mandatory_writing_pass(
            f"Furthermore, seamless work {banned} done well {banned} "
            "unlocks 42% growth in 2025.",
            kind="prose", voice_sample=sample)
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["text"].count(banned), 0)
        self.assertIn("42%", result["text"])
        self.assertNotIn("seamless", result["text"].lower())
        self.assertNotIn("unlock", result["text"].lower())

    def test_unslop_interface_copy(self):
        from jaw_writing import mandatory_writing_pass
        result = mandatory_writing_pass(
            "Welcome back!\nUnlock seamless growth!",
            kind="ui")
        self.assertNotIn("!", result["text"])
        self.assertNotIn("welcome back", result["text"].lower())
