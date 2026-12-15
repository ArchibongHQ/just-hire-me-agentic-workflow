import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "writing"))

from pipeline.dispatch import plan_dispatch
from pipeline.form_guide import DEFAULT_FORM_FILLING_GUIDE, guide_version
from jaw_writing.master_cover import tailor_master_cover
from jaw_writing.master_file import master_copied_filename


class MasterCoverFormGuideTests(unittest.TestCase):
    def test_filename_copied_from_master_stem(self):
        master = {"filename": "Alex-Example-PM-Resume-2026.docx"}
        self.assertEqual(
            master_copied_filename(master, "pdf"),
            "Alex-Example-PM-Resume-2026.pdf")
        self.assertEqual(
            master_copied_filename(master, "docx"),
            "Alex-Example-PM-Resume-2026.docx")

    def test_tailor_slots_preserves_tone(self):
        out = tailor_master_cover(
            "Dear [Company Name] Hiring Team, I'm applying for "
            "[Exact Job Title]. Warm regards, [Your Name]",
            company="Acme", role="Product Manager", name="Alex")
        self.assertIn("Acme", out["text"])
        self.assertIn("I'm applying", out["text"])
        self.assertEqual(out["removed_from_master"], "nothing")
        self.assertTrue(out["tone_preserved"])

    def test_header_block_autofills_company_date(self):
        out = tailor_master_cover(
            "Dear [Company Name] Hiring Team, body. Warm regards,",
            company="Acme", name="Alex Example",
            email="alex@example.com", date="15 December 2026")
        self.assertTrue(out["text"].startswith("Alex Example"))
        self.assertIn("15 December 2026", out["text"])
        self.assertIn("Acme", out["text"].split("\n\n")[0])

    def test_finished_master_flagged_not_sent_as_is(self):
        out = tailor_master_cover("Dear Acme team, finished letter.")
        self.assertTrue(any("never" in f for f in out["flags"]))

    def test_dispatch_carries_form_guide_version(self):
        plan = plan_dispatch([{"job_id": 1, "status": "queued",
                               "site": "example.com",
                               "form_filling_guide": "Custom guide."}])
        instruction = plan["assignments"][0]["agent_instruction"]
        self.assertIn("Custom guide.", instruction)
        self.assertIn(guide_version("Custom guide."), instruction)
        self.assertIn("PDF only", DEFAULT_FORM_FILLING_GUIDE)


if __name__ == "__main__":
    unittest.main()
