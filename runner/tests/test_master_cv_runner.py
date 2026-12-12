"""Runner master CV file guard tests. No browser, no network."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RUNNER_DIR))
from submit import _cv_file_evidence, cv_file_guard, submit_application  # noqa: E402

JOB = {"id": 1, "title": "Analyst", "company": "Example Co",
       "apply_url": "https://example.com/jobs/1/apply"}
PROFILE = {"first_name": "Alex", "last_name": "Example",
           "email": "alex@example.com"}
CHECKLIST = {"all_passed": True,
             "items": [{"item": "resume_proof_add_only",
                        "passed": True}]}


class MasterCvRunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_rerender_refused_when_master_held(self):
        cv = self.folder / "resume.txt"
        cv.write_text("Alex Example\nSkills: sql")
        reason = cv_file_guard({
            "cv": str(cv),
            "cv_file": {"source": "docx_master_tailored",
                        "format": "docx", "master_format": "docx",
                        "master_sha256": "a" * 64}})
        self.assertIn("text re-render", reason)
        result = submit_application(
            JOB, {"cv": str(cv),
                  "cv_file": {"source": "docx_master_tailored",
                              "format": "docx",
                              "master_format": "docx",
                              "master_sha256": "a" * 64}},
            PROFILE, CHECKLIST, data_dir=self.folder)
        self.assertEqual(result["outcome"], "refused_master_file")

    def test_hash_mismatch_refused_exact_file_passes_guard(self):
        cv = self.folder / "Alex-Example-Analyst-Resume.docx"
        cv.write_bytes(b"PK\x03\x04 tailored bytes")
        meta = {"source": "docx_master_tailored", "format": "docx",
                "master_format": "docx",
                "master_sha256": "a" * 64,
                "sha256": hashlib.sha256(
                    b"PK\x03\x04 tailored bytes").hexdigest(),
                "filename": cv.name, "page_count": 2}
        self.assertIsNone(cv_file_guard(
            {"cv": str(cv), "cv_file": meta}))
        meta["sha256"] = "b" * 64
        self.assertIn("hash does not match", cv_file_guard(
            {"cv": str(cv), "cv_file": meta}))

    def test_evidence_hashes_uploaded_bytes(self):
        cv = self.folder / "Alex-Example-Analyst-Resume.pdf"
        data = b"%PDF-1.4 master bytes unchanged"
        cv.write_bytes(data)
        evidence = _cv_file_evidence({
            "cv": str(cv),
            "cv_file": {"source": "pdf_master_unchanged",
                        "format": "pdf", "master_format": "pdf",
                        "master_sha256": hashlib.sha256(
                            data).hexdigest(),
                        "filename": cv.name, "page_count": 2,
                        "flags": ["PDF master uploaded unchanged"]}})
        self.assertEqual(evidence["cv_file_sha256"],
                         hashlib.sha256(data).hexdigest())
        self.assertEqual(evidence["cv_file_size_bytes"], len(data))
        self.assertEqual(evidence["cv_filename"], cv.name)
        self.assertEqual(evidence["cv_master_sha256"],
                         evidence["cv_file_sha256"])


if __name__ == "__main__":
    unittest.main()
