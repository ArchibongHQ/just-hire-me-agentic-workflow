"""Regression tests for the prose banned dash check.

Fixtures are written with the actual characters at runtime. This file
builds them with chr() so the test source itself stays clean.
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "check_writing.py"
EM_DASH = chr(0x2014)
EN_DASH = chr(0x2013)


def run_check(path):
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )


class CheckWritingTest(unittest.TestCase):
    def write_fixture(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "README.md"
        path.write_text(text, encoding="utf-8")
        return path

    def test_real_em_dash_fails(self):
        path = self.write_fixture(f"Alpha {EM_DASH} beta.\n")
        result = run_check(path)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("U+2014 count 1", result.stdout)

    def test_real_en_dash_fails(self):
        path = self.write_fixture(f"Open 9{EN_DASH}5.\n")
        result = run_check(path)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("U+2013 count 1", result.stdout)

    def test_clean_prose_passes(self):
        path = self.write_fixture("Alpha, beta. Open 9 to 5.\n")
        result = run_check(path)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("U+2014 count 0, U+2013 count 0", result.stdout)

    def test_repo_readme_passes(self):
        result = run_check(ROOT / "README.md")
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_ci_runs_writing_check(self):
        workflow = (
            ROOT / ".github" / "workflows" / "test.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("python tools/check_writing.py", workflow)


if __name__ == "__main__":
    unittest.main()
