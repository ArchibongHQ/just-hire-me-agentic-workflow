"""Cover template bank and one-page hard gate."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jaw_writing import cover_bank as bank
from pipeline import checklist_checks as cc


class BankTests(unittest.TestCase):
    def test_bank_shape(self):
        self.assertEqual(bank.COVER_BANK_VERSION, 1)
        self.assertEqual(len(bank.COVER_BANK_SOURCES), 20)
        self.assertEqual(len(bank.COVER_TEMPLATE_BANK), 10)
        ids = [t["id"] for t in bank.COVER_TEMPLATE_BANK]
        self.assertEqual(len(set(ids)), 10)
        for t in bank.COVER_TEMPLATE_BANK:
            self.assertTrue(250 <= t["word_cap"] <= 350)
            self.assertTrue(t["banned_stock_phrases"])

    def test_selection(self):
        cases = [
            ({"title": "Product Manager", "company": "Acme"}, "core-us"),
            ({"title": "AI Product Manager", "company": "Acme"}, "ai-product"),
            ({"title": "Senior Product Manager, Payments", "company": "Bankly"},
             "fintech-product"),
            ({"title": "Head of Product", "company": "Acme"},
             "bullet-executive"),
            ({"title": "Analyst", "company": "Ministry of Works"},
             "government"),
            ({"title": "Product Manager", "company": "Acme",
              "location": "London"}, "uk-formal"),
        ]
        for job, expected in cases:
            selected = bank.select_cover_templates(job)
            self.assertEqual(selected[0]["id"], expected, job)
            if expected != "core-us":
                self.assertEqual(selected[-1]["id"], "core-us")

    def test_instruction_names_browse_humanizer_one_page(self):
        text = bank.cover_bank_instruction(
            {"title": "AI Product Manager", "company": "Acme"})
        self.assertIn("Browse the bank before drafting", text)
        self.assertIn("ai-product", text)
        self.assertIn("humanizer plus unslop", text)
        self.assertIn("exactly one page", text)

    def test_problems(self):
        self.assertEqual(
            bank.cover_template_problems(["core-us"], 1), [])
        self.assertTrue(bank.cover_template_problems([], 1))
        self.assertTrue(bank.cover_template_problems(["nope"], 1))
        self.assertTrue(bank.cover_template_problems(["core-us"], 0))
        self.assertTrue(bank.cover_template_problems(["core-us"], None))

    def test_rendered_pages_counts_real_pdf(self):
        self.assertEqual(
            bank.cover_rendered_pages("Dear Hiring Manager,\n\nShort."), 1)
        long_letter = "\n\n".join(["word " * 60] * 30)
        self.assertGreater(bank.cover_rendered_pages(long_letter), 1)
        self.assertTrue(
            bank.render_cover_pdf_bytes("Hello").startswith(b"%PDF-"))

    def test_page_gate(self):
        self.assertIsNone(bank.cover_page_problem(1))
        for pages in (0, 2, 3, None):
            self.assertIn("not exactly 1 page",
                          bank.cover_page_problem(pages))


class ChecklistGateTests(unittest.TestCase):
    def _cover(self):
        # Reuse the structure-valid letter shape from the cover
        # letter suite by building one through the builder.
        from jaw_writing.cover_letter import build_cover_letter
        packet = {"wins": [
            "Cut onboarding drop-off by 18 percent in one quarter "
            "by fixing the first-run checklist.",
            "Shipped a billing retry flow that recovered 9 percent "
            "of failed payments."]}
        profile = {"full_name": "Alex Example",
                   "email": "alex@example.com",
                   "phone": "+44 7000 000000"}
        job = {"title": "Product Manager", "company": "Acme"}
        return build_cover_letter(packet, profile, job)["text"]

    def test_two_page_cover_hard_fails_writing_item(self):
        cover = self._cover()
        ok = cc.writing_check(
            cover, "resume", [], company="Acme",
            title="Product Manager",
            cover_template_ids=["core-us"], cover_bank_version=1,
            cover_rendered_pages=1)
        self.assertTrue(ok["passed"], ok["detail"])
        bad = cc.writing_check(
            cover, "resume", [], company="Acme",
            title="Product Manager",
            cover_template_ids=["core-us"], cover_bank_version=1,
            cover_rendered_pages=2)
        self.assertFalse(bad["passed"])
        self.assertIn("not exactly 1 page", bad["detail"])

    def test_missing_template_record_hard_fails(self):
        cover = self._cover()
        bad = cc.writing_check(
            cover, "resume", [], company="Acme",
            title="Product Manager",
            cover_template_ids=[], cover_bank_version=None,
            cover_rendered_pages=1)
        self.assertFalse(bad["passed"])
        self.assertIn("template", bad["detail"])


if __name__ == "__main__":
    unittest.main()
