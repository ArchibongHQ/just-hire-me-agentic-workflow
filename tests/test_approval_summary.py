"""Six-line approval summary (proposal Item 13).

Fixed six lines above the full 16-item checklist. Hard fails are
never folded into a count: each one gets its own line.
"""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))

from pipeline.approval_summary import approval_summary

PACKET = {"keywords_matched": ["dispatch", "sql"],
          "keywords_missing": ["kubernetes"],
          "diff_removed": [],
          "knockout_answers": [{"question": "Sponsorship?",
                                "answer": "Yes, required"}]}
JOB = {"salary_answer": 95000, "salary_answer_currency": "USD",
       "salary_answer_source": "posted range",
       "eligibility_tag": "worldwide"}
CHECKLIST = {"items": [{"item": f"Item {i}", "passed": True,
                        "detail": "ok"} for i in range(1, 17)],
             "passed_count": 16, "item_count": 16}


class SummaryTest(unittest.TestCase):
    def test_six_lines_when_all_pass(self):
        lines = approval_summary(PACKET, JOB, CHECKLIST)
        self.assertEqual(len(lines), 6)
        joined = "\n".join(lines)
        self.assertIn("dispatch", joined)
        self.assertIn("kubernetes", joined)
        self.assertIn("95000", joined)
        self.assertIn("posted range", joined)
        self.assertIn("worldwide", joined)
        self.assertIn("Sponsorship", joined)
        self.assertIn("16/16", joined)

    def test_hard_fails_never_folded(self):
        checklist = {"items": [
            {"item": "Writing gate", "passed": False,
             "detail": "banned dash present"},
            {"item": "Knockout answers", "passed": False,
             "detail": "unanswered question"},
        ] + CHECKLIST["items"][:14],
            "passed_count": 14, "item_count": 16}
        lines = approval_summary(PACKET, JOB, checklist)
        joined = "\n".join(lines)
        self.assertIn("HARD FAIL: Writing gate", joined)
        self.assertIn("banned dash present", joined)
        self.assertIn("HARD FAIL: Knockout answers", joined)
        self.assertGreater(len(lines), 6)

    def test_missing_data_named_not_hidden(self):
        lines = approval_summary({}, {}, None)
        joined = "\n".join(lines).lower()
        self.assertIn("not recorded", joined)
        self.assertEqual(len(lines), 6)


if __name__ == "__main__":
    unittest.main()
