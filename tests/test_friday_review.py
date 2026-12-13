"""Friday review inside the existing digest (proposal Item 14)."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from jaw_platform.digest import build_digest


class FridayTest(unittest.TestCase):
    def test_friday_digest_asks_three_questions(self):
        friday = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
        self.assertEqual(friday.weekday(), 4)
        text = build_digest([], now=friday)["text"]
        self.assertIn("Friday review", text)
        self.assertIn("skip", text.lower())
        self.assertIn("replies", text.lower())
        self.assertIn("change", text.lower())

    def test_other_days_no_review(self):
        monday = datetime(2026, 12, 14, 8, tzinfo=timezone.utc)
        self.assertNotIn("Friday review",
                         build_digest([], now=monday)["text"])


if __name__ == "__main__":
    unittest.main()
