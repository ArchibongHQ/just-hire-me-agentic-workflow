"""Phase 3 reach tools: lanes, closed roles, ingest, onboarding."""

import base64
import io
import unittest
import zipfile
from datetime import datetime, timezone

from test_addendum import AddendumCase

NOW = datetime.now(timezone.utc).isoformat()


class ReachToolsTest(AddendumCase):
    def test_reach_sweep_payloads_and_reddit_manual(self):
        out = self.ok("run_reach_sweep", {
            "lanes": ["github_jobs", "reddit_jobs", "hn_who_is_hiring"],
            "payloads": {
                "github_jobs": {"items": [{
                    "id": 1, "title": "Hiring: Product Manager",
                    "body": "Acme remote product role",
                    "html_url": "https://github.com/acme/jobs/issues/1",
                    "created_at": NOW,
                    "repository_url":
                        "https://api.github.com/repos/acme/jobs",
                    "user": {"login": "acmehr"},
                    "labels": [{"name": "hiring"}]}]},
                "hn_who_is_hiring": {"hits": [{
                    "objectID": "9", "author": "beta",
                    "parent_id": 5,
                    "comment_text": "Beta | Product Manager | Remote"
                                    "<p>Apply https://beta.example/j"
                                    "</p>",
                    "created_at": NOW}]},
            },
            "story_id": 5})
        self.assertEqual(out["lanes"]["reddit_jobs"]["status"],
                         "manual")
        self.assertIn("deep_link", out["lanes"]["reddit_jobs"])
        self.assertGreaterEqual(out["saved_count"], 1)
        board = self.ok("list_jobs")
        self.assertEqual(board["count"], len(board["jobs"]))

    def test_closed_role_two_sweeps_leaves_board(self):
        job_id = self.save_job()
        first = self.ok("record_sweep_presence",
                        {"seen_job_ids": [], "sweep_id": "s1"})
        self.assertEqual(first["closed_now"], [])
        self.assertEqual(self.ok("list_jobs")["count"], 1)
        second = self.ok("record_sweep_presence",
                         {"seen_job_ids": [], "sweep_id": "s2"})
        self.assertIn(job_id, second["closed_now"])
        board = self.ok("list_jobs")
        self.assertEqual(board["count"], 0)
        self.assertEqual(board["closed_count"], 1)
        state = self.ok("get_workflow_state")
        self.assertEqual(state["closed_count"], 1)
        self.assertEqual(state["awaiting_approval"], [])
        reopened = self.ok("record_sweep_presence",
                           {"seen_job_ids": [job_id],
                            "sweep_id": "s3"})
        self.assertIn(job_id, reopened["reopened"])
        self.assertEqual(self.ok("list_jobs")["count"], 1)

    def test_profile_ingest_kinds_and_ssrf(self):
        out = self.ok("profile_ingest", {
            "kind": "github",
            "user": {"login": "ada", "name": "Ada Example",
                     "bio": "Product manager", "location": "Lagos",
                     "html_url": "https://github.com/ada"},
            "repos": [{"name": "tool",
                       "description": "Built a roadmap tool",
                       "language": "Python",
                       "html_url": "https://github.com/ada/tool"}]})
        self.assertGreater(out["report"]["pulled"], 0)
        self.err("profile_ingest", {
            "kind": "portfolio", "url": "https://127.0.0.1/admin",
            "html": "Experience\n- secret"})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as archive:
            archive.writestr(
                "Positions.csv",
                "Company Name,Title,Description\n"
                "Acme,Senior Product Manager,Led payments launch\n")
        out = self.ok("profile_ingest", {
            "kind": "linkedin_zip",
            "content_base64": base64.b64encode(
                buf.getvalue()).decode()})
        self.assertGreater(out["report"]["pulled"], 0)
        profile = self.ok("ledger_profile")
        kinds = {row["kind"] for row in profile["sources"]}
        self.assertIn("github", kinds)
        self.assertIn("linkedin_zip", kinds)

    def test_onboarding_dry_run_and_calibration(self):
        answers = {
            "identity": {"name": "Ada Example",
                         "email": "ada@example.com"},
            "target_roles": {"titles": ["Product Manager"]},
            "locations": {"home_country": "Nigeria",
                          "remote": True},
            "sources": {"lanes": ["lever", "github_jobs"]},
            "profile_sources": {"github": "ada"},
            "review": {"confirm": True}}
        dry = self.ok("onboarding_run",
                      {"answers": answers, "dry_run": True})
        self.assertTrue(dry["complete"])
        self.assertFalse(dry["saved"])
        real = self.ok("onboarding_run",
                       {"answers": answers, "dry_run": False})
        self.assertTrue(real["saved"])
        cal = self.ok("source_calibration", {"outcomes": (
            [{"source": "ats:lever", "outcome": "interview"}] * 6)})
        self.assertLessEqual(
            abs(cal["sources"]["ats:lever"]["adjustment"]), 5)


if __name__ == "__main__":
    unittest.main()
