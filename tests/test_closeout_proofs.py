"""Closeout proofs for rows 12, 26, 84, 85 and 86.

Fixture and mock proof, labelled as such. Nothing here calls a
live service, installs into a real browser profile, or claims a
hosted deploy.
"""
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


class JSearchFixtureProofTest(unittest.TestCase):
    def test_fixture_is_labelled_and_parseable(self):
        payload = json.loads(read("discovery", "fixtures",
                                  "jsearch.json"))
        self.assertTrue(payload.get("data"))
        ledger = read("docs", "PROOF-LEDGER.md")
        self.assertIn("| 12 |", ledger)
        self.assertIn("fixture, labelled mock", ledger)
        self.assertIn("Never run with a real key", ledger)


class ExtensionInstallFixtureTest(unittest.TestCase):
    """Load-unpacked structure a browser would accept, as a fixture.

    This proves the folder shape, not a live install on a job site.
    """

    def test_manifest_referenced_files_exist(self):
        manifest = json.loads(read("extension", "manifest.json"))
        referenced = [manifest["action"]["default_popup"]]
        for script in manifest["content_scripts"]:
            referenced.extend(script["js"])
        referenced.append("popup.js")
        for name in referenced:
            self.assertTrue(
                os.path.isfile(os.path.join(ROOT, "extension", name)),
                name)
        popup = read("extension", "popup.html")
        self.assertIn("popup.js", popup)
        readme = read("extension", "README.md")
        self.assertIn("Load unpacked", readme)
        self.assertIn("never submits", readme.lower())

    def test_ci_runs_extension_node_tests(self):
        workflow = read(".github", "workflows", "test.yml")
        self.assertIn("extension/tests/fill-core.test.js", workflow)


class PublicFaceDeployDocsTest(unittest.TestCase):
    def test_generic_deploy_docs_cover_landing_video_demo(self):
        docs = read("docs", "DEPLOY-STATIC.md")
        for marker in ("any static host", "landing/", "demo/",
                       "demo-video.mp4", "demo-poster.jpg",
                       "mock", "fictional", "HTTPS", "Verify"):
            self.assertIn(marker, docs)
        for vendor in ("netlify", "vercel", "github pages"):
            self.assertNotIn(vendor, docs.lower())

    def test_relative_links_resolve_in_repo_shape(self):
        landing = read("landing", "index.html")
        self.assertIn("../demo/", landing)
        self.assertIn("demo-video.mp4", landing)
        self.assertIn("demo-poster.jpg", landing)
        demo = read("demo", "index.html")
        self.assertIn("../landing/", demo)

    def test_proof_ledger_names_every_closeout_row(self):
        ledger = read("docs", "PROOF-LEDGER.md")
        for row in (12, 14, 26, 32, 37, 38, 51, 70, 72, 73, 75, 76,
                    81, 84, 85, 86):
            self.assertIn(f"| {row} |", ledger, row)
        self.assertIn("WhatsApp and the desktop app are out", ledger)


if __name__ == "__main__":
    unittest.main()
