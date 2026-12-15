"""Master CV file tools and packet file gate (fictional data)."""
import base64
import hashlib
import io
import sys
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
from test_server import MASTER, USER, ToolCase  # noqa: E402


def styled_docx():
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        '<w:p><w:r><w:t>Alex Example</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>alex@example.com | +10000000000</w:t>'
        '</w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Experience</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Built roadmap and backlog process for a '
        'payments product used by 40000 users, lifting activation '
        'by 18 percent.</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Ran a/b testing and analytics dashboards '
        'with sql, raising conversion from 3.1 to 4.2 percent.</w:t>'
        '</w:r></w:p>'
        '<w:p><w:r><w:t>Led cross-functional delivery with '
        'stakeholders across 3 teams and shipped 12 launches.</w:t>'
        '</w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Areas of Expertise</w:t></w:r></w:p>'
        '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>product management, '
        'roadmap, sql, analytics, a/b testing, stakeholders, '
        'backlog, payments, conversion, activation</w:t></w:r></w:p>'
        '<w:sectPr/></w:body></w:document>')
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main">'
        '<w:style w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '</w:style></w:styles>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", styles)
        archive.writestr("docProps/app.xml",
                         "<Properties><Pages>1</Pages></Properties>")
        archive.writestr("word/media/padding.bin", b"x" * 60000)
    return buffer.getvalue()


def master_pdf(size=164406):
    body = (b"%PDF-1.4\n1 0 obj<</Type /Page>>endobj\n"
            b"2 0 obj<</Type /Page>>endobj\n%%EOF\n")
    body += b"% padding " * ((size - len(body)) // 10 + 1)
    return body[:size]


class MasterCvToolTest(ToolCase):
    def setUp(self):
        super().setUp()
        # Master file path: consent off, real file twins decide.
        self.ok("set_allow_text_fallback",
                {"allowed": False, **USER})

    def approve_job(self):
        job_id = self.save_job()["saved"][0]["id"]
        self.ok("approve_all_roles", USER)
        return job_id

    def test_docx_master_packet_file_tailored_words_only(self):
        docx = styled_docx()
        result = self.ok("import_resume_file", {
            "filename": "Alex-Example-Resume.docx",
            "content_base64": base64.b64encode(docx).decode()})
        self.assertEqual(result["master_file"]["format"], "docx")
        status = self.ok("get_master_file_status")
        self.assertEqual(
            status["master_file_status"]["held_formats"], ["docx"])
        job_id = self.approve_job()
        # Word/DOCX only on the form uploads the tailored DOCX.
        # Unspecified or PDF accepted converts to PDF by default;
        # that choice is covered in writing/tests/test_master_file.py
        # with a fake converter, so this test stays deterministic
        # with or without LibreOffice installed.
        packet = self.ok("prepare_packet", {
            "job_id": job_id, "accepted_cv_formats": ["docx"]})
        packet_file = packet["packet_file"]
        self.assertEqual(packet_file["source"],
                         "docx_master_tailored")
        self.assertEqual(
            packet_file["filename"],
            "Alex-Example-Resume.docx")  # master stem copied
        self.assertEqual(packet_file["master_sha256"],
                         hashlib.sha256(docx).hexdigest())
        self.assertTrue(
            packet_file["proof"]["styles_xml_byte_identical"])
        download = self.ok("get_packet_file",
                           {"packet_id": packet["packet_id"]})
        data = base64.b64decode(download["content_base64"])
        self.assertEqual(hashlib.sha256(data).hexdigest(),
                         packet_file["sha256"])
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIn("Areas of Expertise",
                          archive.read("word/document.xml").decode())
        self.ok("decide_packet", {"packet_id": packet["packet_id"],
                                  "decision": "approved", **USER})
        result = self.ok("request_submission", {"job_id": job_id})
        # Runner off: checklist passed, nothing sent.
        self.assertEqual(result["outcome"], "runner_not_installed")
        item3 = [i for i in result["checklist"]
                 if i["name"] == "resume_proof_add_only"][0]
        self.assertTrue(item3["passed"], item3["detail"])
        self.assertEqual(len(result["checklist"]), 16)

    def test_pdf_only_master_uploads_unchanged_flagged(self):
        pdf = master_pdf()
        result = self.ok("set_master_file", {
            "filename": "Alex-Example-Resume.pdf",
            "content_base64": base64.b64encode(pdf).decode()})
        self.assertEqual(result["master_file"]["page_count"], 2)
        self.assertIn("PDF only",
                      result["master_file_status"]["twin_status"])
        job_id = self.approve_job()
        packet = self.ok("prepare_packet", {"job_id": job_id})
        packet_file = packet["packet_file"]
        self.assertEqual(packet_file["source"],
                         "pdf_master_unchanged")
        self.assertEqual(packet_file["sha256"],
                         hashlib.sha256(pdf).hexdigest())
        self.assertTrue(any("uploaded unchanged" in flag
                            for flag in packet_file["flags"]))
        download = self.ok("download_master_file",
                           {"format": "pdf"})
        self.assertEqual(
            base64.b64decode(download["content_base64"]), pdf)

    def test_tiny_regenerated_file_fails_checklist(self):
        pdf = master_pdf()
        self.ok("set_master_file", {
            "filename": "Alex-Example-Resume.pdf",
            "content_base64": base64.b64encode(pdf).decode()})
        job_id = self.approve_job()
        packet = self.ok("save_packet", {
            "job_id": job_id,
            "tailored_resume": MASTER,
            "cover_letter": (
                "Alex Example\nalex@example.com\n\nDear Hiring "
                "Manager,\n\nI am applying for the Product Manager "
                "role at Acme. My roadmap work lifted activation "
                "by 18 percent for 40000 users.\n\nA second result: "
                "a/b testing raised conversion from 3.1 to 4.2 "
                "percent.\n\nThank you for considering my "
                "application. I would welcome an interview.\n\n"
                "Sincerely,\nAlex Example\nResume enclosed."),
            "keyword_coverage_percent": 80,
            "requirement_evidence_map": [
                {"requirement": "roadmap", "status": "found"}],
            "cv_file": {
                "filename": "Alex-Example-Product-Manager-Resume.pdf",
                "format": "pdf", "source": "agent_supplied_file",
                "sha256": "b" * 64, "size_bytes": 9144,
                "page_count": 2, "master_format": "pdf",
                "master_sha256": hashlib.sha256(pdf).hexdigest(),
                "headings": []}})
        self.ok("decide_packet", {"packet_id": packet["packet_id"],
                                  "decision": "approved", **USER})
        message = self.err("request_submission", {"job_id": job_id})
        self.assertIn("resume_proof_add_only", message)
        self.assertIn("plain regenerated", message)
        self.assertIn("No send started", message)

    def test_consent_is_user_only(self):
        self.err("set_allow_text_fallback", {"allowed": True})
        self.err("update_profile", {"profile": {
            "allow_text_fallback": True}})

    def test_no_master_no_consent_blocks_send(self):
        job_id = self.approve_job()
        packet = self.ok("prepare_packet", {"job_id": job_id})
        self.assertEqual(packet["packet_file"]["source"],
                         "no_master_file")
        self.ok("decide_packet", {"packet_id": packet["packet_id"],
                                  "decision": "approved", **USER})
        message = self.err("request_submission", {"job_id": job_id})
        self.assertIn("resume_proof_add_only", message)
        self.assertIn("allow_text_fallback", message)


if __name__ == "__main__":
    unittest.main()
