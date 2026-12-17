"""Phase 4 doctor and installer tests.

Doctor reports presence booleans only, never secret values. The
installer builder builds what the host can and labels the rest
unverified instead of claiming a build it did not make.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "state"))
sys.path.insert(0, str(ROOT / "tools"))


class DoctorTest(unittest.TestCase):
    def test_doctor_json_never_prints_secret_values(self):
        secret = "EXAMPLE-SECRET-VALUE-12345"
        env = dict(os.environ, JAW_USER_TOKEN=secret,
                   OPENAI_API_KEY=secret)
        with tempfile.TemporaryDirectory() as tmp:
            env["JAW_DB_PATH"] = os.path.join(tmp, "doctor.db")
            out = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "doctor.py"),
                 "--json"],
                capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn(secret, out.stdout)
        report = json.loads(out.stdout)
        names = {check["name"] for check in report["checks"]}
        self.assertIn("python", names)
        self.assertIn("database", names)
        self.assertIn("transition_log", names)
        self.assertIn("provider_routing", names)
        self.assertTrue(report["ok"])


class InstallerTest(unittest.TestCase):
    def test_build_labels_unverified_platforms(self):
        import build_installers
        with tempfile.TemporaryDirectory() as tmp:
            manifest = build_installers.build(Path(tmp), version="0.9.0")
            by_platform = {row["platform"]: row
                           for row in manifest["artifacts"]}
            self.assertEqual(set(by_platform),
                             {"linux", "windows", "macos"})
            for row in manifest["artifacts"]:
                self.assertIn(row["status"],
                              ("built", "script-only-unverified"))
                self.assertTrue((Path(tmp) / row["file"]).exists())
                self.assertEqual(len(row["sha256"]), 64)
            # This host is Linux in CI and here: linux must be built,
            # the others are honest script-only artifacts.
            if sys.platform.startswith("linux"):
                self.assertEqual(by_platform["linux"]["status"],
                                 "built")
                self.assertEqual(by_platform["windows"]["status"],
                                 "script-only-unverified")
                self.assertEqual(by_platform["macos"]["status"],
                                 "script-only-unverified")
            sums = (Path(tmp) / "SHA256SUMS.txt").read_text()
            self.assertIn("linux", sums)
            # Scan text members, not raw zip bytes: compressed binary
            # data can contain the byte sequence by chance.
            import tarfile
            import zipfile
            for row in manifest["artifacts"]:
                blob = Path(tmp) / row["file"]
                if zipfile.is_zipfile(blob):
                    with zipfile.ZipFile(blob) as zf:
                        for name in zf.namelist():
                            if name.endswith((".py", ".md", ".txt",
                                              ".sh", ".ps1", ".bat",
                                              ".json", ".toml")):
                                self.assertNotIn(
                                    "\u2014".encode(),
                                    zf.read(name), name)
                elif tarfile.is_tarfile(blob):
                    # Same rule as zip: scan text members, never raw
                    # compressed bytes, where the sequence can occur
                    # by chance and says nothing about prose.
                    with tarfile.open(blob) as tf:
                        for member in tf.getmembers():
                            if member.isfile() and member.name.endswith(
                                    (".py", ".md", ".txt", ".sh",
                                     ".ps1", ".bat", ".json", ".toml")):
                                self.assertNotIn(
                                    "\u2014".encode(),
                                    tf.extractfile(member).read(),
                                    member.name)
                else:
                    self.assertNotIn("\u2014".encode(),
                                     blob.read_bytes())


if __name__ == "__main__":
    unittest.main()
