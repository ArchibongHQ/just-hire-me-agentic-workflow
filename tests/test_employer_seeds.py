"""Bundled employer seeds: verified tokens only (Item 10)."""
import json
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from discovery.seeds import parse_seeds


class SeedsTest(unittest.TestCase):
    def test_seed_file_parses_40_to_60(self):
        text = (PACKAGE / "discovery" / "employer-seeds.json") \
            .read_text(encoding="utf-8")
        seeds = parse_seeds(json.loads(text))
        self.assertGreaterEqual(len(seeds), 40)
        self.assertLessEqual(len(seeds), 60)
        for seed in seeds:
            self.assertIn("Verified live 2026-12-13", seed.notes)


if __name__ == "__main__":
    unittest.main()
