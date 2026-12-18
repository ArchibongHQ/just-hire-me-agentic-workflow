"""Windows CI on every PR (proposal Item 7).

Test workflow only: no deploy, no Pages, no release publishing from
CI. GitHub holds code; releases stay a deliberate human step.
"""
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
WORKFLOW = PACKAGE / ".github" / "workflows" / "test.yml"


class CiWorkflowTest(unittest.TestCase):
    def test_windows_and_linux_test_jobs(self):
        self.assertTrue(WORKFLOW.exists())
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("windows-latest", text)
        self.assertIn("ubuntu-latest", text)
        self.assertIn("pull_request", text)
        self.assertIn("unittest", text)
        self.assertIn("run_conformance", text)

    def test_every_python_test_suite_runs_in_ci(self):
        # A suite left out of CI is how a shipped bug hides. Every
        # tests directory in the tree must be named in the workflow.
        text = WORKFLOW.read_text(encoding="utf-8")
        suites = sorted(
            path.relative_to(PACKAGE).as_posix()
            for path in PACKAGE.glob("*/tests")
            if any(path.glob("test_*.py")))
        suites.append("tests")
        for suite in suites:
            self.assertIn(suite, text, f"{suite} not run in CI")

    def test_no_deploy_anywhere_in_workflows(self):
        folder = PACKAGE / ".github" / "workflows"
        for path in folder.glob("*.yml"):
            text = path.read_text(encoding="utf-8").lower()
            for banned in ("deploy", "pages", "gh release",
                           "softprops/action-gh-release"):
                self.assertNotIn(banned, text, f"{path.name}: {banned}")


if __name__ == "__main__":
    unittest.main()
