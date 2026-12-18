"""Seed build and validation scripts (row 14), offline fixture proof."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "tools"))

import seed_list  # noqa: E402


class SeedListCliTest(unittest.TestCase):
    def test_build_merges_csv_and_json_sorted(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "a.csv"
            csv_path.write_text(
                "company,ats,board_token,priority\n"
                "Beta,greenhouse,beta,2\n", encoding="utf-8")
            json_path = Path(tmp) / "b.json"
            json_path.write_text(json.dumps([
                {"company": "Acme", "ats": "lever", "site": "acme",
                 "priority": 1},
                {"company": "Gamma", "ats": "manual"},
            ]), encoding="utf-8")
            out = Path(tmp) / "seeds.json"
            report = seed_list.build(
                [str(csv_path), str(json_path)], str(out))
            self.assertEqual(report["seeds"], 3)
            self.assertEqual(report["fetchable"], 2)
            self.assertEqual(report["manual"], 1)
            built = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([row["company"] for row in built],
                             ["Acme", "Beta", "Gamma"])
            self.assertEqual(seed_list.validate(str(out)), report)

    def test_duplicate_across_files_refused_nothing_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            entry = {"company": "Acme", "ats": "lever", "site": "acme"}
            paths = []
            for name in ("a.json", "b.json"):
                path = Path(tmp) / name
                path.write_text(json.dumps([entry]), encoding="utf-8")
                paths.append(str(path))
            out = Path(tmp) / "seeds.json"
            with self.assertRaises(Exception):
                seed_list.build(paths, str(out))
            self.assertFalse(out.exists())

    def test_validate_names_missing_token_and_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text(json.dumps(
                [{"company": "Acme", "ats": "greenhouse"}]),
                encoding="utf-8")
            self.assertEqual(
                seed_list.main(["validate", str(bad)]), 1)
            good = Path(tmp) / "good.json"
            good.write_text(json.dumps(
                [{"company": "Acme", "ats": "greenhouse",
                  "board_token": "acme"}]), encoding="utf-8")
            self.assertEqual(
                seed_list.main(["validate", str(good), "--json"]), 0)


if __name__ == "__main__":
    unittest.main()
