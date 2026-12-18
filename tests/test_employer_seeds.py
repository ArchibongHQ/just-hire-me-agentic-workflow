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


class BoardListShapeTests(unittest.TestCase):
    """The {"source", "board", "top50"} shape large validated
    board lists ship in must load beside the flat shape."""

    def test_board_list_shape_normalises(self):
        from discovery.seeds import expand_to_sources, parse_seeds
        seeds = parse_seeds([
            {"source": "greenhouse",
             "board": {"company": "Acme", "slug": "acme"},
             "top50": True},
            {"source": "ashby",
             "board": {"company": "Beta", "slug": "beta.ai"},
             "top50": False},
            {"source": "workday",
             "board": {"company": "Gamma", "tenant": "gamma",
                       "shard": "wd5", "site": "External"},
             "top50": False},
            {"source": "lever",
             "board": {"company": "Delta", "slug": "delta",
                       "region": "eu"},
             "top50": False},
        ])
        by_company = {s.company: s for s in seeds}
        self.assertEqual(by_company["Acme"].config["board_token"], "acme")
        self.assertEqual(by_company["Acme"].priority, 1)
        self.assertEqual(by_company["Beta"].config["org"], "beta.ai")
        self.assertEqual(by_company["Beta"].priority, 5)
        self.assertEqual(by_company["Gamma"].config["tenant"], "gamma")
        self.assertEqual(by_company["Gamma"].config["wd_host"], "wd5")
        self.assertEqual(by_company["Delta"].config["site"], "delta")
        self.assertEqual(by_company["Delta"].config["region"], "eu")
        self.assertEqual(len(expand_to_sources(seeds)), 4)

    def test_board_list_bad_entry_names_problem(self):
        from discovery.seeds import SeedError, parse_seeds
        with self.assertRaises(SeedError):
            parse_seeds([{"source": "greenhouse",
                          "board": {"company": "Acme"},
                          "top50": False}])
