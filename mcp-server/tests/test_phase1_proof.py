"""Phase 1 proof spine tools (v0.8.0, PRD P1).

Ledger ingest, upsert, link, query, explain, profile, delete,
backfill dry-run, bounded fit feedback, and fit v2 surfacing in
list_jobs. Synthetic Alex Example data only.
"""

import base64
import unittest

from test_addendum import AddendumCase
from test_server import hours_ago

NURSE_TEXT = """Alex Example

Clinical Experience
- Ran ward rounds for surgical patients on a 30 bed unit
- Administered medication and recorded patient observations

Qualifications
- Registered Nurse licence, renewed 2025

Skills
Patient care, Triage, Wound care
"""


class LedgerToolsTest(AddendumCase):
    def ingest(self):
        return self.ok("ledger_ingest", {
            "kind": "manual", "label": "Alex notes",
            "text": NURSE_TEXT})

    def test_ingest_idempotent_and_profile(self):
        first = self.ingest()
        self.assertGreater(first["report"]["pulled"], 0)
        self.assertEqual(first["report"]["location_status"],
                         "not_stated")
        second = self.ingest()
        self.assertTrue(second["report"]["duplicate_source"])
        self.assertEqual(second["report"]["pulled"], 0)
        profile = self.ok("ledger_profile")
        self.assertEqual(len(profile["sources"]), 1)
        self.assertEqual(profile["counts"]["claims"],
                         first["report"]["pulled"])
        self.assertEqual(profile["counts"]["reviewed_claims"], 0)

    def test_ingest_json_resume_and_file(self):
        out = self.ok("ledger_ingest", {
            "kind": "json_resume", "label": "Alex JSON",
            "json_resume": {
                "basics": {"name": "Alex Example",
                           "location": {"city": "Leeds",
                                        "countryCode": "GB"}},
                "work": [{"position": "Staff Nurse",
                          "highlights": ["Ran ward rounds"]}],
                "skills": [{"name": "Care",
                            "keywords": ["Triage"]}]}})
        self.assertGreater(out["report"]["pulled"], 0)
        self.assertEqual(out["report"]["location"], "Leeds, GB")
        data = base64.b64encode(NURSE_TEXT.encode()).decode()
        filed = self.ok("ledger_ingest", {
            "kind": "file", "filename": "alex-cv.txt",
            "content_base64": data})
        self.assertGreater(filed["report"]["pulled"], 0)

    def test_upsert_link_query_explain(self):
        self.ingest()
        profile = self.ok("ledger_profile")
        source_id = profile["sources"][0]["id"]
        claim = self.ok("ledger_upsert_claim", {
            "source_id": source_id, "kind": "experience",
            "text": "Led discharge planning for surgical patients",
            "reviewed": True})["claim"]
        for row in profile["claims"]:
            self.ok("ledger_upsert_claim", {
                "source_id": source_id, "kind": row["kind"],
                "text": row["text"], "reviewed": True})
        linked = self.ok("ledger_link", {
            "from_claim_id": claim["id"],
            "to_claim_id": profile["claims"][0]["id"],
            "relation": "supports"})
        self.assertEqual(linked["edge"]["relation"], "supports")
        found = self.ok("ledger_query", {"query": "ward rounds"})
        self.assertTrue(found["claims"])
        job_id = self.ok("save_discovered_jobs", {"jobs": [{
            "title": "Staff Nurse", "company": "Example Health",
            "url": "https://example.com/jobs/nurse-1",
            "posted_at": hours_ago(2),
            "description": (
                "Worldwide remote. Ward experience required. "
                "You must hold a Registered Nurse licence. "
                "Experience with paediatric intensive care "
                "required."),
            "fit_score": 82}]})["saved"][0]["id"]
        explained = self.ok("ledger_explain_role",
                            {"job_id": job_id})
        self.assertFalse(explained["insufficient_evidence"],
                         explained)
        self.assertGreaterEqual(len(explained["cited_claim_ids"]), 2)
        self.assertTrue(explained["what_is_missing"])
        self.assertTrue(explained["requirements"])

    def test_explain_insufficient_without_review(self):
        self.ingest()
        job_id = self.save_job()
        explained = self.ok("ledger_explain_role",
                            {"job_id": job_id})
        self.assertTrue(explained["insufficient_evidence"])

    def test_delete_source_cascades(self):
        self.ingest()
        profile = self.ok("ledger_profile")
        out = self.ok("ledger_delete_source", {
            "source_id": profile["sources"][0]["id"]})
        self.assertGreater(out["claims_deleted"], 0)
        after = self.ok("ledger_profile")
        self.assertEqual(after["sources"], [])
        self.assertEqual(after["claims"], [])

    def test_backfill_dry_run_default(self):
        out = self.ok("ledger_backfill_master")
        self.assertTrue(out["dry_run"])
        self.assertIn("would_pull", out)
        profile = self.ok("ledger_profile")
        self.assertEqual(profile["sources"], [])

    def test_fit_v2_in_list_jobs_and_feedback_bounded(self):
        self.ingest()
        profile = self.ok("ledger_profile")
        source_id = profile["sources"][0]["id"]
        for row in profile["claims"]:
            self.ok("ledger_upsert_claim", {
                "source_id": source_id, "kind": row["kind"],
                "text": row["text"], "reviewed": True})
        job_id = self.save_job()
        rows = {r["id"]: r for r in self.ok("list_jobs")["jobs"]}
        fit = rows[job_id]["fit_v2"]
        self.assertEqual(fit["fit_model_version"],
                         "fit-v2-rules-hash-1")
        self.assertEqual(
            fit["components"]["semantic"]["method"],
            "offline_hash_rules_only_no_model")
        # Stored fit score and bar untouched by surfacing.
        self.assertEqual(rows[job_id]["fit_score"], 95)
        for _ in range(20):
            out = self.ok("record_fit_feedback", {
                "job_id": job_id, "signal": "user_good"})
        for value in out["feedback"]["adjustments"].values():
            self.assertLessEqual(abs(value), 5.0)

    def test_tools_list_is_80_with_ledger_tools(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        tools = response["result"]["tools"]
        self.assertEqual(len(tools), 80)
        names = {t["name"] for t in tools}
        self.assertTrue({
            "ledger_ingest", "ledger_upsert_claim", "ledger_link",
            "ledger_query", "ledger_explain_role", "ledger_profile",
            "ledger_delete_source", "ledger_backfill_master",
            "record_fit_feedback"} <= names)


if __name__ == "__main__":
    unittest.main()
