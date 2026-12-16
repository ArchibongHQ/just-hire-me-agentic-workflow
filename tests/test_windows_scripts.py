"""Windows helper scripts match the current tree and tool contract."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class WindowsScriptsTest(unittest.TestCase):
    def read(self, name):
        path = ROOT / name
        self.assertTrue(path.exists(), f"{name} missing")
        return path.read_text(encoding="utf-8")

    def test_doctor_adapted_to_current_files_dynamic_tools(self):
        text = self.read("jaw-doctor.ps1")
        for needle in ("pipeline\\proof_ledger.py",
                       "pipeline\\artifacts.py",
                       "discovery\\reach.py", "tools\\doctor.py",
                       "detect_closed_roles", "py"):
            self.assertIn(needle, text)
        self.assertNotIn("jaw_platform\\proof.py", text)
        # Tool count is read live, never hard-coded.
        self.assertIn("len(server.TOOLS)", text)
        self.assertIsNone(re.search(r'-eq\s*"\d+"', text))
        self.assertNotIn("\u2014", text)

    def test_run_jaw_starts_current_board(self):
        text = self.read("run-jaw.ps1")
        for needle in ("ui\\server.py", "JAW_DB_PATH", "JAW_UI_PORT",
                       "8766", "jaw.db"):
            self.assertIn(needle, text)
        self.assertNotIn("\u2014", text)

    def test_scripts_never_print_secret_values(self):
        for name in ("jaw-doctor.ps1", "run-jaw.ps1"):
            text = self.read(name)
            self.assertNotIn("Write-Host $env:JAW_USER_TOKEN", text)
            self.assertNotIn("Write-Host $UserToken", text)


if __name__ == "__main__":
    unittest.main()
