"""Phase 2 artifact suite tools (v0.9.0, PRD P2).

Sample packet end to end: PDF master by reference, reviewed
claims, all six artifacts ready, coverage, interlock complete,
versioning on regenerate, failure records, no X DM, checklist
still 16 items with the extension folded in.
Synthetic Alex Example data only.
"""

import base64
import hashlib
import unittest

from test_addendum import AddendumCase
from test_master_cv import master_pdf
from test_server import USER

CLAIM_TEXT = """Alex Example

Experience
- Built roadmap and backlog process for a payments product used by 40000 users
- Ran a/b testing and analytics dashboards with sql

Skills
Roadmap, SQL, Analytics, Stakeholders
"""


class ArtifactToolsTest(AddendumCase):
    def sample_packet(self):
        pdf = master_pdf()
        self.ok("set_allow_text_fallback",
                {"allowed": False, **USER})
        self.ok("set_master_file", {
            "filename": "Alex-Example-Resume.pdf",
            "content_base64": base64.b64encode(pdf).decode()})
        self.ok("set_voice_sample", {
            "voice_sample": "I keep notes short. I check the "
                            "numbers twice before I send anything."})
        self.ok("ledger_ingest", {
            "kind": "manual", "label": "Alex claims",
            "text": CLAIM_TEXT, "reviewed": True})
        job_id = self.save_job()
        self.ok("approve_all_roles", USER)
        packet = self.ok("prepare_packet", {"job_id": job_id})
        return job_id, packet["packet_id"], pdf

    def test_sample_packet_all_six_ready(self):
        job_id, packet_id, pdf = self.sample_packet()
        out = self.ok("artifact_generate", {
            "job_id": job_id, "packet_id": packet_id})
        self.assertEqual(out["failures"], [], out)
        kinds = [row["kind"] for row in out["artifacts"]]
        self.assertEqual(kinds, [
            "tailored_resume_pdf", "full_cv_pdf", "cover_letter",
            "cold_email", "linkedin_note", "founder_three_liner"])
        for row in out["artifacts"]:
            self.assertEqual(row["status"], "ready", row)
            self.assertEqual(row["version"], 1, row)
            self.assertTrue(row["sha256"], row)
            self.assertEqual(row["model_or_rules"],
                             "rules_only_no_model_v1")
            self.assertIn("matched", row["coverage"])
            self.assertIn("missing", row["coverage"])
            self.assertIn("injected", row["coverage"])
            self.assertNotIn(chr(0x2014), row["content_text"])
            self.assertEqual(
                row["writing"]["humanizer_plus_unslop"], "ran")
        by_kind = {row["kind"]: row for row in out["artifacts"]}
        self.assertEqual(by_kind["full_cv_pdf"]["sha256"],
                         hashlib.sha256(pdf).hexdigest())
        self.assertEqual(by_kind["tailored_resume_pdf"]["sha256"],
                         hashlib.sha256(pdf).hexdigest())
        self.assertTrue(by_kind["linkedin_note"]["draft_only"])
        self.assertIn("never sent in LinkedIn",
                      by_kind["linkedin_note"]["content_text"])
        self.assertTrue(out["interlock"]["complete"], out)
        self.assertIsNone(out["interlock"]["next_blocker"])
        listed = self.ok("artifact_list", {"packet_id": packet_id})
        self.assertEqual(len(listed["artifacts"]), 6)
        self.assertTrue(listed["interlock"]["complete"])
        self.assertTrue(listed["checklist_extension"]["passed"],
                        listed["checklist_extension"])

    def test_regenerate_versions_up(self):
        job_id, packet_id, _pdf = self.sample_packet()
        self.ok("artifact_generate", {
            "job_id": job_id, "packet_id": packet_id,
            "kind": "cold_email"})
        again = self.ok("artifact_generate", {
            "job_id": job_id, "packet_id": packet_id,
            "kind": "cold_email"})
        self.assertEqual(again["artifacts"][0]["version"], 2)
        listed = self.ok("artifact_list", {
            "packet_id": packet_id, "include_versions": True})
        versions = [row["version"] for row in listed["artifacts"]
                    if row["kind"] == "cold_email"]
        self.assertEqual(versions, [1, 2])

    def test_x_dm_refused_and_failure_recorded(self):
        job_id, packet_id, _pdf = self.sample_packet()
        message = self.err("artifact_generate", {
            "job_id": job_id, "packet_id": packet_id,
            "kind": "x_dm"})
        self.assertIn("x_dm", message)
        # No reviewed claims: outreach fails permanent, recorded,
        # never ready, and the interlock names it.
        profile = self.ok("ledger_profile")
        self.ok("ledger_delete_source", {
            "source_id": profile["sources"][0]["id"]})
        out = self.ok("artifact_generate", {
            "job_id": job_id, "packet_id": packet_id,
            "kind": "cold_email"})
        self.assertEqual(out["artifacts"], [])
        self.assertEqual(len(out["failures"]), 1)
        failure = out["failures"][0]
        self.assertEqual(failure["status"], "failed")
        self.assertEqual(failure["failure_class"], "permanent")
        listed = self.ok("artifact_list", {"packet_id": packet_id})
        self.assertFalse(listed["interlock"]["complete"])
        # Legacy tailored resume and cover migrate by reference
        # on list, so the single next blocker is the full CV.
        self.assertEqual(
            listed["interlock"]["next_blocker"]["kind"],
            "full_cv_pdf")

    def test_checklist_still_16_with_extension_detail(self):
        job_id, packet_id, _pdf = self.sample_packet()
        self.ok("artifact_generate", {
            "job_id": job_id, "packet_id": packet_id})
        self.ok("decide_packet", {"packet_id": packet_id,
                                  "decision": "approved", **USER})
        result = self.ok("request_submission", {"job_id": job_id})
        checklist = result["checklist"]
        self.assertEqual(len(checklist), 16, checklist)
        details = " ".join(item["detail"] for item in checklist)
        self.assertIn("artifact", details.lower())
        self.assertTrue(all(item["passed"] for item in checklist),
                        checklist)

    def test_tool_count(self):
        names = [tool[0] for tool in __import__("server").TOOLS]
        self.assertIn("artifact_generate", names)
        self.assertIn("artifact_list", names)
        self.assertNotIn("x_dm", names)


if __name__ == "__main__":
    unittest.main()
