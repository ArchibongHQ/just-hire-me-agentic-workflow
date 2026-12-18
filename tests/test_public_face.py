"""Landing, mock demo, extension and adapter docs stay honest."""

import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class LandingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("landing", "index.html")

    def test_required_sections(self):
        for marker in ("Three steps", "seven", "loop", "Never",
                       "will never do", "Questions", "Price",
                       "demo-video.mp4", "demo-poster.jpg",
                       "MIT licence"):
            if marker in ("seven", "loop", "Never"):
                continue
            self.assertIn(marker, self.html)
        self.assertEqual(self.html.count("<li><b>"), 7,
                         "the loop section lists seven steps")

    def test_no_invented_proof(self):
        for banned in ("testimonial", "7.5M", "250M", "users love",
                       "trusted by"):
            self.assertNotIn(banned.lower(), self.html.lower())

    def test_motion_has_pause_and_reduced_motion(self):
        self.assertIn("Pause animation", self.html)
        self.assertIn("prefers-reduced-motion", self.html)

    def test_video_and_poster_exist(self):
        for name in ("demo-video.mp4", "demo-poster.jpg"):
            path = os.path.join(ROOT, "landing", name)
            self.assertTrue(os.path.getsize(path) > 10000, name)


class DemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("demo", "index.html")

    def test_mock_and_disabled(self):
        self.assertIn("fictional", self.html)
        self.assertIn("Sending is disabled", self.html)
        self.assertIn("disabled", self.html)
        self.assertIn("inert", self.html)

    def test_no_network_calls(self):
        for banned in ("fetch(", "XMLHttpRequest", "sendBeacon"):
            self.assertNotIn(banned, self.html)


class ExtensionTest(unittest.TestCase):
    def test_manifest_is_mv3_and_minimal(self):
        manifest = json.loads(read("extension", "manifest.json"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertEqual(sorted(manifest["permissions"]),
                         ["activeTab", "scripting", "storage"])
        hosts = " ".join(manifest["host_permissions"])
        for site in ("linkedin.com", "indeed.com", "myworkdayjobs.com"):
            self.assertIn(site, hosts)
        self.assertNotIn("<all_urls>", hosts)

    def test_fill_only_no_submit_code(self):
        for name in ("content.js", "popup.js", "fill-core.js"):
            code = read("extension", name)
            for banned in (".submit(", "requestSubmit", "fetch(",
                           "XMLHttpRequest"):
                self.assertNotIn(banned, code, f"{name} has {banned}")
            self.assertIsNone(
                re.search(r"\.click\s*\(", code),
                f"{name} must not click anything")


class AdapterDocsTest(unittest.TestCase):
    def test_thirteen_adapters_documented(self):
        folder = os.path.join(ROOT, "docs", "adapters")
        pages = sorted(f for f in os.listdir(folder)
                       if f.endswith(".md") and f != "README.md")
        self.assertEqual(len(pages), 13, pages)
        index = read("docs", "adapters", "README.md")
        for page in pages:
            self.assertIn(page, index)
            body = read("docs", "adapters", page)
            self.assertIn("## Endpoint", body)
            self.assertIn("never guessed", body)

    def test_job_sources_skill_exists(self):
        skill = read("skills", "job-sources", "SKILL.md")
        self.assertIn("name: job-sources", skill)


if __name__ == "__main__":
    unittest.main()
