"""YC no-date exception through the MCP server (save, hold, checklist).

Roles from the Y Combinator source (Work at a Startup) that match the
user's preferred title family and state no posting date enter the
pipeline instead of manual browse. Non-matching titles and other
sources keep the old hold. The checklist freshness item passes only
under the named exception label, and duplicates are guarded by
company plus title plus location and by URL.
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent
sys.path.insert(0, str(SERVER_DIR))

import server  # noqa: E402

TOKEN = "test-user-token"
USER = {"user_token": TOKEN, "user_initiated": True}
JD = ("Worldwide remote role. Own the roadmap, ship with "
      "stakeholders, move metrics and show shipped work. " * 3)


class YcCase(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("JAW_RUNNER")
        os.environ["JAW_RUNNER"] = "off"
        tmp = tempfile.mkdtemp(prefix="jaw-yc-")
        self.srv = server.build_server(
            db_path=str(Path(tmp) / "test.db"), user_token=TOKEN)
        self.ok("update_profile", {"profile": {
            "name": "Alex Example", "email": "alex@example.com",
            "home_country": "Nigeria", "regions": ["EMEA", "Africa"],
            "preferred_title": "Product Manager",
            "whitelist": ["Associate Product Manager"],
            "blacklist": ["gambling"]}})

    def tearDown(self):
        if self._old is None:
            os.environ.pop("JAW_RUNNER", None)
        else:
            os.environ["JAW_RUNNER"] = self._old

    def ok(self, name, args=None):
        response = self.srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}})
        result = response["result"]
        self.assertFalse(result["isError"],
                         f"{name}: {result['content'][0]['text']}")
        return json.loads(result["content"][0]["text"])

    def save(self, **overrides):
        job = {"title": "Senior Product Manager", "company": "Acme",
               "location": "Remote", "source": "yc_work_at_a_startup",
               "url": "https://www.workatastartup.com/jobs/11",
               "description": JD, "fit_score": 90}
        job.update(overrides)
        return self.ok("save_discovered_jobs", {"jobs": [job]})


class TestSaveClassification(YcCase):
    def test_yc_no_date_matching_title_not_held(self):
        saved = self.save()
        row = saved["saved"][0]
        self.assertEqual(row["ring"], "unknown")
        self.assertEqual(row["status"], "awaiting_approval")
        evidence = row["yc_no_date_exception"]
        self.assertTrue(evidence["applied"])
        self.assertEqual(evidence["label"], "YC no-date exception")
        stored = self.srv.ctx.db.get_job(row["id"])
        self.assertEqual(stored["workflow_stage"], "awaiting_approval")
        self.assertTrue(stored["yc_no_date_exception"]["applied"])
        self.assertEqual(server.job_status(stored), "awaiting_approval")

    def test_non_matching_yc_title_stays_manual_browse(self):
        saved = self.save(title="Engineering Manager")
        row = saved["saved"][0]
        self.assertEqual(row["status"], "manual_browse")
        self.assertNotIn("yc_no_date_exception", row)

    def test_no_date_other_source_stays_manual_browse(self):
        saved = self.save(
            source="greenhouse",
            url="https://boards.greenhouse.io/acme/jobs/11")
        self.assertEqual(saved["saved"][0]["status"], "manual_browse")

    def test_blacklist_still_filters_exception_role(self):
        saved = self.save(
            description=JD + " We run gambling products.")
        self.assertEqual(saved["saved"][0]["status"], "filtered")

    def test_same_company_title_location_distinct_opening_saved(self):
        # Distinct openings both stay on the board at save time. The
        # company+title+location and URL guard blocks a second
        # application, proven in the checklist test below.
        self.save()
        again = self.save(
            url="https://www.workatastartup.com/jobs/99")
        self.assertEqual(again["saved_count"], 1)

    def test_duplicate_by_url(self):
        self.save()
        again = self.save(location="Lagos, Nigeria")
        self.assertEqual(again["saved_count"], 0)
        self.assertEqual(len(again["duplicates"]), 1)

    def test_distinct_location_and_url_saved(self):
        self.save()
        other = self.save(
            location="Lagos, Nigeria",
            url="https://www.workatastartup.com/jobs/99")
        self.assertEqual(other["saved_count"], 1)


class TestHeldReleaseAndChecklist(YcCase):
    def seed_held(self, title="Senior Product Manager", n=77):
        """A held row as older code saved it: manual browse, no marker."""
        ctx = self.srv.ctx
        job_id = ctx.db.save_job({
            "title": title, "company": "HeldCo", "location": "Remote",
            "source": "yc_work_at_a_startup",
            "url": f"https://www.workatastartup.com/jobs/{n}",
            "apply_url": f"https://www.workatastartup.com/jobs/{n}",
            "ring": "unknown", "status": "pending",
            "workflow_stage": "manual_browse", "fit_score": 90,
            "eligibility": "worldwide", "description": JD})
        return int(job_id)

    def test_recheck_releases_held_matching_role_only(self):
        held_id = self.seed_held()
        other_id = self.seed_held(title="Engineering Manager", n=78)
        moved = server.recheck_keyword_lists(self.srv.ctx)
        moved_ids = {m["job_id"] for m in moved}
        self.assertIn(held_id, moved_ids)
        self.assertNotIn(other_id, moved_ids)
        held = self.srv.ctx.db.get_job(held_id)
        self.assertEqual(server.job_status(held), "awaiting_approval")
        self.assertTrue(held["yc_no_date_exception"]["applied"])
        other = self.srv.ctx.db.get_job(other_id)
        self.assertEqual(server.job_status(other), "manual_browse")

    def test_checklist_freshness_item_labelled_exception(self):
        saved = self.save()
        job = self.srv.ctx.db.get_job(saved["saved"][0]["id"])
        job["status"] = "approved"
        job["workflow_stage"] = "approved"
        items = server.run_checklist(self.srv.ctx, job, {})
        item9 = items[8]
        self.assertEqual(item9["name"],
                         "posting_open_ring_from_real_date")
        self.assertTrue(item9["passed"], item9)
        self.assertIn("YC no-date exception", item9["detail"])

    def test_checklist_duplicate_guard_company_title_location(self):
        saved = self.save()
        job = self.srv.ctx.db.get_job(saved["saved"][0]["id"])
        twin_id = self.srv.ctx.db.save_job({
            "title": job["title"], "company": job["company"],
            "location": "Lagos, Nigeria", "source": "yc_work_at_a_startup",
            "url": "https://www.workatastartup.com/jobs/55",
            "apply_url": "https://www.workatastartup.com/jobs/55",
            "ring": "unknown", "status": "applied",
            "workflow_stage": "applied", "fit_score": 90,
            "eligibility": "worldwide", "description": JD})
        self.assertTrue(twin_id)
        job["status"] = "approved"
        job["workflow_stage"] = "approved"
        items = server.run_checklist(self.srv.ctx, job, {})
        # Same company and title in a different place, different URL:
        # not a duplicate under the company+title+location and URL guard.
        self.assertTrue(items[7]["passed"], items[7])
        # Same company, title and location, different URL: duplicate.
        self.srv.ctx.db.update_job({
            "id": int(twin_id), "location": job["location"]})
        items = server.run_checklist(self.srv.ctx, job, {})
        self.assertFalse(items[7]["passed"], items[7])


if __name__ == "__main__":
    unittest.main()
