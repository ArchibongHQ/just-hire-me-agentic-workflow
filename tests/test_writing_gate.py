"""Gate test: U+2014 banned everywhere, writing pass mandatory.

Fails if the U+2014 character appears in any repo text file, or in
generated packet, outreach, follow-up, or digest output. The character
is built with chr() here so this file stays clean itself.
"""

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from writing_gate import (  # noqa: E402
    check_banned_dash,
    mandatory_writing_pass,
    rewrite_banned_dash,
    unslop_copy,
)

BANNED = chr(0x2014)
TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".toml", ".yaml",
                 ".yml", ".html", ".css", ".js", ".sh", ".gitignore"}
HERO = (
    "Introducing job search for ChatGPT, Claude and personal agents.\n"
    "\u2192 Match your resume to 7.5M+ roles\n"
    "\u2192 Find the best paying jobs for your location and skills\n"
    "\u2192 Find hiring managers from 250M+ people\n"
    "Run your job hunt from any harness with Just Hire Me agentic "
    "workflow."
)


class TestBannedDashGate(unittest.TestCase):
    def test_no_banned_dash_anywhere_in_repo_files(self):
        offenders = []
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames
                           if d not in (".git", "__pycache__",
                                        "screenshots")]
            for name in filenames:
                path = Path(dirpath) / name
                if path.suffix.lower() not in TEXT_SUFFIXES \
                        and name != ".gitignore":
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                if BANNED in text:
                    offenders.append(
                        f"{path.relative_to(ROOT)}: "
                        f"{text.count(BANNED)} occurrence(s)")
        self.assertEqual(offenders, [],
                         "U+2014 found in repo files: "
                         + "; ".join(offenders))

    def test_readme_hero_statement_byte_exact(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(HERO, readme)

    def test_rewrite_keeps_grammar(self):
        cases = [
            (f"Alpha {BANNED} beta.", "Alpha, beta."),
            (f"Alpha {BANNED} beta {BANNED} gamma.",
             "Alpha, beta, gamma."),
            (f"Alpha {BANNED} Beta.", "Alpha. Beta."),
            (f"well{BANNED}known", "well-known"),
            (f"# Title {BANNED} subtitle", "# Title: subtitle"),
        ]
        for raw, expected in cases:
            self.assertEqual(rewrite_banned_dash(raw), expected, raw)

    def test_mandatory_pass_zero_on_generated_output(self):
        samples = [
            f"Furthermore, this seamless role {BANNED} a great fit "
            f"{BANNED} unlocks growth!",
            f"Dear team, I led the work {BANNED} 40% faster.",
            f"Digest {BANNED} 3 roles waiting. Unlock your pipeline!",
        ]
        for sample in samples:
            result = mandatory_writing_pass(sample, kind="prose")
            self.assertTrue(result["passed"], result)
            self.assertEqual(result["text"].count(BANNED), 0)
            self.assertTrue(check_banned_dash(result["text"])["passed"])

    def test_unslop_copy_rules(self):
        result = unslop_copy("Welcome back!\nUnlock seamless growth!",
                             surface="ui")
        self.assertNotIn("!", result["text"])
        self.assertNotIn("seamless", result["text"].lower())
        self.assertNotIn("unlock", result["text"].lower())

    def test_numbers_survive_the_pass(self):
        text = f"Cut costs 40% in 2025 {BANNED} saved $2.6M across 5 markets."
        result = mandatory_writing_pass(text, kind="prose")
        for number in ("40%", "2025", "$2.6M", "5"):
            self.assertIn(number, result["text"])


if __name__ == "__main__":
    unittest.main()
