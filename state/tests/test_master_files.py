"""Master CV file store tests (fictional data only)."""
import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_state import Store  # noqa: E402

PDF = b"%PDF-1.4\n" + b"% padding " * 1000
DOCX = b"PK\x03\x04" + b"x" * 2000


def meta(fmt, data, pages=2):
    return {"format": fmt, "filename": f"master.{fmt}",
            "sha256": hashlib.sha256(data).hexdigest(),
            "size_bytes": len(data), "page_count": pages,
            "headings": ["Experience", "Education"]}


class MasterFileStoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.store.seed_defaults()
        self.job = self.store.save_job({
            "company": "Example Co", "title": "Analyst",
            "job_url": "https://example.com/jobs/1",
            "status": "pending", "workflow_stage": "awaiting_approval",
            "ring": "ring1"})
        self.packet = self.store.save_packet({
            "job_id": self.job, "tailored_resume": "Alex Example",
            "cover_letter": "Dear Hiring Manager", "status": "ready"})

    def test_twins_stored_apart_with_status(self):
        self.store.set_master_file(meta("pdf", PDF), PDF)
        status = self.store.master_file_status()
        self.assertEqual(status["held_formats"], ["pdf"])
        self.assertIn("PDF only", status["twin_status"])
        self.assertFalse(status["allow_text_fallback"])
        self.store.set_master_file(meta("docx", DOCX), DOCX)
        status = self.store.master_file_status()
        self.assertEqual(sorted(status["held_formats"]),
                         ["docx", "pdf"])
        self.assertIn("both", status["twin_status"])
        held = self.store.get_master_file("pdf", include_content=True)
        self.assertEqual(held["data"], PDF)
        self.assertEqual(held["sha256_short"],
                         hashlib.sha256(PDF).hexdigest()[:12])
        self.assertNotIn("data",
                         self.store.get_master_file("pdf"))

    def test_hash_mismatch_refused(self):
        bad = meta("pdf", PDF)
        bad["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            self.store.set_master_file(bad, PDF)

    def test_packet_file_and_evidence_lineage(self):
        self.store.set_master_file(meta("docx", DOCX), DOCX)
        tailored = DOCX + b"tailored"
        saved = self.store.save_packet_file(self.packet, self.job, {
            "filename": "Alex-Example-Analyst-Resume.docx",
            "format": "docx", "source": "docx_master_tailored",
            "master_format": "docx",
            "master_sha256": hashlib.sha256(DOCX).hexdigest(),
            "page_count": 2,
            "headings": ["Experience", "Education"],
            "proof": {"method": "docx_words_only_tailoring",
                      "styles_xml_byte_identical": True},
            "flags": []}, tailored)
        self.assertEqual(saved["sha256"],
                         hashlib.sha256(tailored).hexdigest())
        packet = self.store.get_packet(self.packet)
        self.assertEqual(packet["packet_file"]["filename"],
                         "Alex-Example-Analyst-Resume.docx")
        record = self.store.record_submission_evidence(self.job, {
            "packet_id": self.packet,
            "cv_as_sent": "Alex Example",
            "cover_letter_as_sent": "Dear Hiring Manager",
            "cover_letter_mode": "yes",
            "screening_qa": [{"question": "Authorised?",
                              "answer": "Yes"}],
            "salary_answer": {"value": 50000, "currency": "USD",
                              "source": "benchmark"},
            "apply_route": "external_ats",
            "apply_url": "https://example.com/jobs/1/apply",
            "submitted_at": "2026-12-12T08:00:00+00:00",
            "confirmation_receipt": "Thank you for applying.",
            "attempt_chain": [{"event": "submitted"}],
        })
        self.assertEqual(record["cv_file_sha256"], saved["sha256"])
        self.assertEqual(record["cv_filename"],
                         "Alex-Example-Analyst-Resume.docx")
        self.assertEqual(record["cv_file_format"], "docx")
        self.assertEqual(record["cv_file_size_bytes"], len(tailored))
        self.assertEqual(record["cv_file_page_count"], 2)
        self.assertEqual(record["cv_master_sha256"],
                         hashlib.sha256(DOCX).hexdigest())
        self.assertTrue(
            record["cv_design_proof"]["styles_xml_byte_identical"])
        manifest = self.store.evidence_manifest()
        self.assertEqual(manifest["entries"][0]["cv_file_sha256"],
                         saved["sha256"])

    def test_text_fallback_consent_default_off(self):
        self.assertFalse(self.store.get_allow_text_fallback())
        self.store.set_allow_text_fallback(True)
        self.assertTrue(self.store.get_allow_text_fallback())


if __name__ == "__main__":
    unittest.main()
