"""Filter fixes and self-improve MCP tools (v0.6.0).

Anonymised fixtures. Legit PM roles with unclear eligibility stay
in Review; explicit US-only roles filter out with evidence.
"""

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent
sys.path.insert(0, str(SERVER_DIR))

import server  # noqa: E402

TOKEN = "test-user-token"
USER = {"user_token": TOKEN, "user_initiated": True}
JD = ("Own the roadmap, ship with stakeholders, move metrics, run "
      "a/b tests and show shipped work. " * 4)


def hours_ago(hours):
    return (datetime.now(timezone.utc)
            - timedelta(hours=hours)).isoformat()


class FilterCase(unittest.TestCase):
    def setUp(self):
        self._old = os.environ.get("JAW_RUNNER")
        os.environ["JAW_RUNNER"] = "off"
        tmp = tempfile.mkdtemp(prefix="jaw-filter-")
        self.srv = server.build_server(
            db_path=str(Path(tmp) / "test.db"), user_token=TOKEN)
        self.ok("update_profile", {"profile": {
            "name": "Alex Example", "email": "alex@example.com",
            "home_country": "Nigeria", "regions": ["EMEA", "Africa"],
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

    def save(self, title, company, description=JD, **extra):
        job = {"title": title, "company": company,
               "url": f"https://example.com/{company}-{extra.get('n', 1)}",
               "posted_at": hours_ago(2), "description": description}
        job.update({k: v for k, v in extra.items() if k != "n"})
        return self.ok("save_discovered_jobs", {"jobs": [job]})


class TestClassifyFilters(FilterCase):
    def test_legit_pm_unclear_eligibility_not_filtered(self):
        saved = self.save("Senior Product Manager", "Acme",
                          fit_score=30, location="Remote")
        row = saved["saved"][0]
        self.assertEqual(row["status"], "awaiting_approval")
        self.assertEqual(row["eligibility"], "unclear")
        self.assertTrue(row["fit_reasons"])

    def test_pm_variants_low_fit_kept(self):
        for index, title in enumerate(
                ["Growth PM", "Head of Product", "AI PM",
                 "Product Owner", "Platform PM"]):
            saved = self.save(title, f"Co{index}", fit_score=25,
                              location="Remote - global", n=index)
            self.assertEqual(saved["saved"][0]["status"],
                             "awaiting_approval", title)

    def test_explicit_us_only_filtered_with_evidence(self):
        saved = self.save(
            "Senior Product Manager", "Stateside",
            description=JD + " US citizens only. No visa sponsorship.",
            location="Austin, US", fit_score=90)
        row = saved["saved"][0]
        self.assertEqual(row["status"], "filtered")
        self.assertEqual(row["eligibility"], "country_restricted")
        self.assertIn("US citizens only", row["fit_reason"])

    def test_negated_blacklist_mention_not_filtered(self):
        saved = self.save(
            "Senior Product Manager", "BankCo",
            description=JD + " We serve banks. No gambling clients.",
            location="Remote - EMEA", fit_score=80)
        self.assertEqual(saved["saved"][0]["status"],
                         "awaiting_approval")

    def test_distinct_roles_same_title_both_saved(self):
        first = self.save("Product Manager", "Acme",
                          location="Remote - EMEA", n=1)
        second = self.save("Product Manager", "Acme",
                           location="Lagos, Nigeria", n=2)
        self.assertEqual(first["saved_count"], 1)
        self.assertEqual(second["saved_count"], 1)
        self.assertEqual(second["duplicates"], [])

    def test_non_pm_low_fit_still_filtered(self):
        saved = self.save("Account Executive", "SalesCo",
                          fit_score=10, location="Remote")
        self.assertEqual(saved["saved"][0]["status"], "filtered")


class TestSelfImproveTools(FilterCase):
    def test_tools_listed_and_report_runs(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        names = {t["name"] for t in response["result"]["tools"]}
        self.assertTrue({"self_improve_report", "self_improve_run",
                         "self_improve_calibrate",
                         "self_improve_audit"} <= names)
        self.save("Senior Product Manager", "Acme", fit_score=80)
        report = self.ok("self_improve_report")
        self.assertEqual(report["metrics"]["discovery"]["total_jobs"], 1)
        audit = self.ok("self_improve_audit")
        self.assertIn("false_filter_labels", audit)
        calibration = self.ok("self_improve_calibrate")
        self.assertEqual(calibration["status"], "insufficient_data")

    def test_run_without_fixes_changes_no_safety(self):
        result = self.ok("self_improve_run", {"apply_fixes": False})
        self.assertFalse(result["safety_rules_changed"])
        self.assertEqual(result["applied_fixes"], [])
        self.assertIn("one_line_log", result)


if __name__ == "__main__":
    unittest.main()
