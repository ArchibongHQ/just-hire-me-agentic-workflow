"""Phase 2 artifact suite logic tests (v0.9.0, PRD P2).

Six artifacts, no X DM. Rules only, reviewed claims only,
coverage with injected-into section and line, failure classes,
checklist extension subchecks, interlock single next blocker.
Synthetic Alex Example data only.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "writing"))

from pipeline import artifacts  # noqa: E402
from writing_gate import mandatory_writing_pass  # noqa: E402

JOB = {"id": 7, "title": "Staff Nurse", "company": "Example Health",
       "job_description": "Ward rounds, triage and wound care required."}
PACKET = {"id": 3, "job_id": 7,
          "tailored_resume": "Alex Example\nExperience\n"
                             "Ran ward rounds and triage.",
          "cover_letter": "Dear Hiring Manager,\n\nI ran ward "
                          "rounds at Example Health.\n\nSincerely,\n"
                          "Alex Example",
          "diff_removed": [],
          "requirement_evidence_map": [
              {"requirement": "ward rounds", "evidence": "claim 1"}]}
PROFILE = {"name": "Alex Example", "email": "alex@example.com"}
CLAIMS = [
    {"id": 1, "kind": "experience", "reviewed": True,
     "text": "Ran ward rounds for surgical patients on a 30 bed unit"},
    {"id": 2, "kind": "skill", "reviewed": True,
     "text": "Triage and wound care for acute admissions"},
    {"id": 3, "kind": "experience", "reviewed": False,
     "text": "Secret unreviewed claim about neurosurgery"},
]
MASTER = ("Alex Example\nExperience\nRan ward rounds for surgical "
          "patients. Triage and wound care.")
PACKET_FILE = {"filename": "Alex-Example-Staff-Nurse-Resume.pdf",
               "format": "pdf", "source": "pdf_master_unchanged",
               "sha256": "a" * 64, "master_sha256": "b" * 64,
               "size_bytes": 120000, "page_count": 2}
MASTERS = {"pdf": {"filename": "Alex-Example-Resume.pdf",
                   "format": "pdf", "sha256": "b" * 64,
                   "size_bytes": 120000, "page_count": 2},
           "docx": None}
KEYWORDS = ["ward rounds", "triage", "wound care", "neurosurgery"]


def generate(kind, **overrides):
    args = dict(job=JOB, packet=PACKET, profile=PROFILE,
                claims=CLAIMS, master_text=MASTER,
                packet_file=PACKET_FILE, master_files=MASTERS,
                keywords=KEYWORDS, banned_phrases=["delve"],
                writing_pass=mandatory_writing_pass,
                voice_sample="I keep notes short. I check twice.")
    args.update(overrides)
    return artifacts.generate_artifact(kind, **args)


class KindsTest(unittest.TestCase):
    def test_six_kinds_no_x_dm(self):
        self.assertEqual(len(artifacts.ARTIFACT_KINDS), 6)
        self.assertNotIn("x_dm", artifacts.ARTIFACT_KINDS)
        with self.assertRaises(artifacts.ArtifactFailure) as caught:
            generate("x_dm")
        self.assertEqual(caught.exception.failure_class, "permanent")

    def test_all_six_generate_ready_rules_only(self):
        for kind in artifacts.ARTIFACT_KINDS:
            row = generate(kind)
            self.assertEqual(row["status"], "ready", kind)
            self.assertEqual(row["model_or_rules"],
                             artifacts.MODEL_OR_RULES)
            self.assertTrue(row["sha256"], kind)
            self.assertNotIn(chr(0x2014), row["content_text"])
            self.assertNotIn("Secret unreviewed", row["content_text"])
            self.assertTrue(
                row["writing"]["humanizer_plus_unslop"] == "ran", kind)
            self.assertTrue(row["writing"]["voice_sample_used"], kind)

    def test_pdf_artifacts_by_reference_hash_lineage(self):
        tailored = generate("tailored_resume_pdf")
        self.assertEqual(tailored["sha256"], "a" * 64)
        self.assertEqual(tailored["master_sha256"], "b" * 64)
        self.assertEqual(tailored["source_ref"], "packet_files:3")
        full = generate("full_cv_pdf")
        self.assertEqual(full["sha256"], "b" * 64)
        self.assertEqual(full["source_ref"], "master_files:pdf")

    def test_linkedin_note_draft_only(self):
        row = generate("linkedin_note")
        self.assertTrue(row["draft_only"])
        self.assertIn("Draft only", row["content_text"])
        self.assertIn("never sent in LinkedIn", row["content_text"])

    def test_founder_three_liner_is_three_lines(self):
        row = generate("founder_three_liner")
        lines = [ln for ln in row["content_text"].splitlines()
                 if ln.strip()]
        self.assertEqual(len(lines), 3, row["content_text"])

    def test_cold_email_has_subject_and_claim_citations(self):
        row = generate("cold_email")
        self.assertTrue(row["content_text"].startswith("Subject:"))
        self.assertEqual(row["input_claim_ids"], [1, 2])


class CoverageTest(unittest.TestCase):
    def test_matched_missing_injected_section_line(self):
        text = ("Experience\nRan ward rounds daily.\n"
                "Skills\nTriage, neurosurgery, wound care.")
        coverage = artifacts.keyword_coverage(
            text, KEYWORDS, source_text=MASTER)
        self.assertEqual(coverage["matched"],
                         ["ward rounds", "triage", "wound care",
                          "neurosurgery"])
        self.assertEqual(coverage["missing"], [])
        injected = coverage["injected"]
        self.assertEqual(len(injected), 1)
        self.assertEqual(injected[0]["keyword"], "neurosurgery")
        self.assertEqual(injected[0]["section"], "Skills")
        self.assertEqual(injected[0]["line"], 4)

    def test_missing_listed_never_claimed(self):
        coverage = artifacts.keyword_coverage(
            "Triage only.", KEYWORDS, source_text=MASTER)
        self.assertIn("neurosurgery", coverage["missing"])
        self.assertEqual(coverage["coverage_percent"], 25)


class FailureClassTest(unittest.TestCase):
    def test_transient_vs_permanent(self):
        self.assertEqual(
            artifacts.classify_failure("connection timeout 503"),
            "transient")
        self.assertEqual(
            artifacts.classify_failure("rate limit, try again"),
            "transient")
        self.assertEqual(
            artifacts.classify_failure("no master file held"),
            "permanent")
        self.assertEqual(
            artifacts.classify_failure("banned phrase remains"),
            "permanent")

    def test_missing_pdf_is_permanent_failure_not_ready(self):
        with self.assertRaises(artifacts.ArtifactFailure) as caught:
            generate("tailored_resume_pdf", packet_file=None)
        self.assertEqual(caught.exception.failure_class, "permanent")

    def test_no_reviewed_claims_blocks_outreach(self):
        with self.assertRaises(artifacts.ArtifactFailure) as caught:
            generate("cold_email",
                     claims=[dict(CLAIMS[2])])
        self.assertEqual(caught.exception.failure_class, "permanent")
        self.assertIn("reviewed", caught.exception.reason)


class ChecklistExtensionTest(unittest.TestCase):
    def ready_rows(self):
        return [dict(generate(kind), version=1)
                for kind in artifacts.ARTIFACT_KINDS]

    def test_extension_passes_complete_suite(self):
        ext = artifacts.checklist_extension(
            self.ready_rows(), PACKET, banned_phrases=["delve"])
        self.assertTrue(ext["passed"], ext)
        names = {c["name"] for c in ext["subchecks"]}
        self.assertEqual(names, {
            "artifact_presence", "artifact_banned_phrase",
            "artifact_removed_content_proof",
            "artifact_evidence_citations"})

    def test_extension_fails_missing_banned_removed_uncited(self):
        rows = self.ready_rows()[:-1]
        rows[3] = dict(rows[3],
                       content_text="Let us delve into ward rounds.",
                       input_claim_ids=[])
        packet = dict(PACKET, diff_removed=["Old line"],
                      requirement_evidence_map=[])
        ext = artifacts.checklist_extension(
            rows, packet, banned_phrases=["delve"])
        self.assertFalse(ext["passed"])
        failed = {c["name"] for c in ext["subchecks"]
                  if not c["passed"]}
        self.assertEqual(failed, {
            "artifact_presence", "artifact_banned_phrase",
            "artifact_removed_content_proof",
            "artifact_evidence_citations"})

    def test_failed_artifact_never_counts_as_present(self):
        rows = self.ready_rows()
        rows[0] = dict(rows[0], status="failed",
                       failure_class="transient")
        ext = artifacts.checklist_extension(
            rows, PACKET, banned_phrases=["delve"])
        presence = [c for c in ext["subchecks"]
                    if c["name"] == "artifact_presence"][0]
        self.assertFalse(presence["passed"])


class InterlockTest(unittest.TestCase):
    def test_single_next_blocker_in_kind_order(self):
        rows = [dict(generate("cover_letter"), version=1)]
        rail = artifacts.interlock(rows)
        self.assertFalse(rail["complete"])
        self.assertEqual(rail["next_blocker"]["kind"],
                         "tailored_resume_pdf")
        self.assertEqual(rail["ready_count"], 1)
        self.assertEqual(rail["total"], 6)

    def test_failed_latest_is_the_blocker_with_class(self):
        rows = [dict(generate(kind), version=1)
                for kind in artifacts.ARTIFACT_KINDS]
        rows[3] = dict(rows[3], status="failed", version=2,
                       failure_class="transient",
                       failure_reason="timeout")
        rail = artifacts.interlock(rows)
        self.assertEqual(rail["next_blocker"]["kind"], "cold_email")
        self.assertEqual(rail["next_blocker"]["failure_class"],
                         "transient")

    def test_complete_suite_no_blocker(self):
        rows = [dict(generate(kind), version=1)
                for kind in artifacts.ARTIFACT_KINDS]
        rail = artifacts.interlock(rows)
        self.assertTrue(rail["complete"])
        self.assertIsNone(rail["next_blocker"])


if __name__ == "__main__":
    unittest.main()
