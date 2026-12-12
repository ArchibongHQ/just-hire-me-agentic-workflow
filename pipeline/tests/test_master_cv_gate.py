"""Master CV file checklist gate tests (fictional data only)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checklist_checks import master_cv_file_check  # noqa: E402

MASTER_SHA = "a" * 64
FILE_SHA = "b" * 64


def masters(size=164406, fmt="pdf", pages=2):
    return {fmt: {"format": fmt, "sha256": MASTER_SHA,
                  "size_bytes": size, "page_count": pages,
                  "headings": ["Experience", "Areas of Expertise",
                               "Education"]}}


class MasterCvGateTest(unittest.TestCase):
    def test_tiny_plain_regeneration_hard_fails(self):
        # The failure shape: 9,144-byte regenerated file against a
        # 164,406-byte formatted master.
        result = master_cv_file_check(
            masters=masters(),
            packet_file={
                "source": "agent_supplied_file", "format": "pdf",
                "size_bytes": 9144, "sha256": FILE_SHA,
                "master_format": "pdf", "master_sha256": MASTER_SHA,
                "page_count": 2,
                "headings": ["Experience", "Areas of Expertise",
                             "Education"]})
        self.assertFalse(result["passed"])
        self.assertIn("plain regenerated", result["detail"])

    def test_pdf_master_unchanged_passes_with_flag(self):
        result = master_cv_file_check(
            masters=masters(),
            packet_file={
                "source": "pdf_master_unchanged", "format": "pdf",
                "size_bytes": 164406, "sha256": MASTER_SHA,
                "master_format": "pdf", "master_sha256": MASTER_SHA,
                "page_count": 2, "headings": []})
        self.assertTrue(result["passed"], result["detail"])
        self.assertIn("uploaded unchanged", result["detail"])

    def test_docx_tailored_passes_lineage(self):
        result = master_cv_file_check(
            masters=masters(size=42000, fmt="docx"),
            packet_file={
                "source": "docx_master_tailored", "format": "docx",
                "size_bytes": 42500, "sha256": FILE_SHA,
                "master_format": "docx", "master_sha256": MASTER_SHA,
                "page_count": 2,
                "headings": ["Experience", "Areas of Expertise",
                             "Education"]})
        self.assertTrue(result["passed"], result["detail"])

    def test_text_rerender_fails_when_master_exists(self):
        result = master_cv_file_check(
            masters=masters(),
            packet_file={"source": "text_fallback_labelled",
                         "format": "txt", "size_bytes": 3000,
                         "sha256": FILE_SHA},
            allow_text_fallback=True)
        self.assertFalse(result["passed"])

    def test_no_master_needs_consent(self):
        packet = {"source": "text_fallback_labelled", "format": "txt",
                  "size_bytes": 3000, "sha256": FILE_SHA}
        self.assertFalse(master_cv_file_check(
            masters={}, packet_file=packet)["passed"])
        result = master_cv_file_check(
            masters={}, packet_file=packet, allow_text_fallback=True)
        self.assertTrue(result["passed"], result["detail"])
        self.assertIn("labelled text fallback", result["detail"])

    def test_missing_lineage_and_renamed_heading_fail(self):
        result = master_cv_file_check(
            masters=masters(size=42000, fmt="docx"),
            packet_file={
                "source": "docx_master_tailored", "format": "docx",
                "size_bytes": 42500, "sha256": FILE_SHA,
                "master_format": "docx", "master_sha256": "c" * 64,
                "page_count": 2,
                "headings": ["Experience", "Skills", "Education"]})
        self.assertFalse(result["passed"])
        self.assertIn("hash lineage", result["detail"])
        self.assertIn("Areas of Expertise", result["detail"])

    def test_over_length_pages_flagged_not_failed(self):
        result = master_cv_file_check(
            masters=masters(size=42000, fmt="docx", pages=2),
            packet_file={
                "source": "docx_master_tailored", "format": "docx",
                "size_bytes": 46000, "sha256": FILE_SHA,
                "master_format": "docx", "master_sha256": MASTER_SHA,
                "page_count": 3,
                "headings": ["Experience", "Areas of Expertise",
                             "Education"]})
        self.assertTrue(result["passed"], result["detail"])
        self.assertIn("flagged over-length", result["detail"])

    def test_format_family_change_needs_converter_proof(self):
        packet = {
            "source": "docx_master_tailored_converted",
            "format": "pdf", "size_bytes": 50000,
            "sha256": FILE_SHA, "master_format": "docx",
            "master_sha256": MASTER_SHA, "page_count": 2,
            "headings": ["Experience", "Areas of Expertise",
                         "Education"], "proof": {}}
        self.assertFalse(master_cv_file_check(
            masters=masters(size=42000, fmt="docx"),
            packet_file=packet)["passed"])
        packet["proof"] = {"converter": "soffice"}
        self.assertTrue(master_cv_file_check(
            masters=masters(size=42000, fmt="docx"),
            packet_file=packet)["passed"])


if __name__ == "__main__":
    unittest.main()
