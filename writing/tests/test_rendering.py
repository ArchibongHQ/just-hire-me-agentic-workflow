"""Rendering tests: formats, fallback, parse test, bad-PDF rejection,
CV import report. No external renderer is required to pass."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import jaw_writing.rendering as rendering  # noqa: E402
from jaw_writing import (  # noqa: E402
    ATS_TEMPLATE_SPEC, build_cv, extract_pdf_text, import_cv_report,
    check_master_structure, parse_test, render_html, render_latex,
    render_resume, render_text,
    render_typst, verify_pdf, verify_rendered_text)

RESUME = """Candidate Name
candidate@example.com | +100 555 0100
Data Analyst

Summary
Analyst who cut weekly report time by 42% for a team of 6.

Experience
- Led a team of 6 and cut report time by 42% in 2025.
- Built SQL dashboards used by 300 staff each week.
- Saved $5k & 20% of budget #1 priority.

Skills
SQL, Python, dashboards

Education
BSc Statistics, Example University, 2019
"""


def make_pdf(path, lines, pages=1):
    """Minimal one-page PDF with a text layer (synthetic fixture)."""
    content = ["BT /F1 11 Tf 50 800 Td"]
    for line in lines:
        safe = line.replace("\\", "\\\\").replace("(", "\\(") \
                   .replace(")", "\\)")
        content.append(f"({safe}) Tj 0 -16 Td")
    content.append("ET")
    stream = "\n".join(content).encode()
    kids = b" ".join(f"{3 + i} 0 R".encode() for i in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [" + kids + b"] /Count "
        + str(pages).encode() + b" >>",
    ]
    content_id = 3 + pages
    for _ in range(pages):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Contents " + str(content_id).encode()
            + b" 0 R /Resources << /Font << /F1 "
            + str(content_id + 1).encode() + b" 0 R >> >> >>")
    objects.append(
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream + b"\nendstream")
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"
    # Pad past the small-file rejection threshold with a comment.
    out += b"%" + b"x" * 1200 + b"\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    Path(path).write_bytes(bytes(out))


class FormatTests(unittest.TestCase):
    def test_all_formats_render_and_escape(self):
        self.assertIn("Candidate Name", render_text(RESUME))
        html = render_html(RESUME)
        self.assertIn("<h1>Candidate Name</h1>", html)
        self.assertIn("<h2>Experience</h2>", html)
        self.assertNotIn("<table", html)
        latex = render_latex(RESUME)
        self.assertIn(r"\documentclass", latex)
        self.assertIn(r"\& 20\%", latex)          # escaped, not raw
        self.assertIn(r"\$5k", latex)
        self.assertIn(r"\section*{Experience}", latex)
        typst = render_typst(RESUME)
        self.assertIn("== Experience", typst)
        self.assertIn("Candidate Name", typst)

    def test_dict_source(self):
        source = {"name": "Candidate Name",
                  "contact": {"email": "candidate@example.com"},
                  "sections": [{"heading": "Experience",
                                "lines": ["- Did the work"]}]}
        self.assertIn("candidate@example.com", render_text(source))
        self.assertIn("Did the work", render_html(source))

    def test_render_resume_fallback_always_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = render_resume(RESUME, out_dir=tmp)
            self.assertTrue(result["fallback_ready"])
            for fmt in ("text", "html", "latex", "typst"):
                self.assertEqual(result["formats"][fmt]["status"], "ok")
                self.assertTrue(Path(result["formats"][fmt]["path"])
                                .exists())
            # PDF step reports honestly; it never blocks the packet.
            for fmt in ("latex", "typst"):
                self.assertIn(result["formats"][fmt]["pdf"]["status"],
                              ("ok", "renderer_missing", "failed"))
            self.assertFalse(result["over_length"]["over_length"])

    def test_ats_template_spec(self):
        self.assertIn("single column", ATS_TEMPLATE_SPEC["layout"])
        self.assertIn("tables for layout", ATS_TEMPLATE_SPEC["forbidden"])
        self.assertIn("white or hidden text",
                      ATS_TEMPLATE_SPEC["forbidden"])


class ParseAndVerifyTests(unittest.TestCase):
    def test_parse_test_pass_and_fail(self):
        ok = parse_test(RESUME, expected={"email": "candidate@example.com"})
        self.assertTrue(ok["passed"], ok["issues"])
        bad = parse_test("short text with no contact details at all here")
        self.assertFalse(bad["passed"])

    def test_verify_rendered_text_catches_cut_line(self):
        self.assertTrue(verify_rendered_text(RESUME, RESUME)["passed"])
        cut = RESUME.replace("- Built SQL dashboards used by 300 staff "
                             "each week.\n", "")
        result = verify_rendered_text(RESUME, cut)
        self.assertFalse(result["passed"])
        self.assertTrue(result["missing_lines"])

    def test_good_pdf_accepted_bad_pdfs_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.pdf"
            make_pdf(good, RESUME.splitlines())
            result = verify_pdf(good, expected={
                "email": "candidate@example.com"})
            self.assertTrue(result["accepted"], result["reasons"])
            self.assertEqual(result["pages"], 1)

            not_pdf = Path(tmp) / "fake.pdf"
            not_pdf.write_bytes(b"this is not a pdf at all" * 100)
            rejected = verify_pdf(not_pdf)
            self.assertFalse(rejected["accepted"])
            self.assertEqual(rejected["fallback"], "html/text")

            thin = Path(tmp) / "thin.pdf"
            make_pdf(thin, ["Candidate Name"])
            thin_result = verify_pdf(thin)
            self.assertFalse(thin_result["accepted"])
            self.assertTrue(thin_result["reasons"])

            missing = verify_pdf(Path(tmp) / "nope.pdf")
            self.assertFalse(missing["accepted"])

    def test_stdlib_pdf_extraction_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "good.pdf"
            make_pdf(path, RESUME.splitlines())
            with mock.patch.object(rendering.shutil, "which",
                                   return_value=None):
                extracted = extract_pdf_text(path)
            self.assertEqual(extracted["method"], "stdlib_fallback")
            self.assertIn("candidate@example.com", extracted["text"])


class ImportTests(unittest.TestCase):
    def test_import_report_verbatim_master_and_questions(self):
        report = import_cv_report(RESUME, source_name="pasted text")
        self.assertEqual(report["master_candidate"], RESUME)
        self.assertTrue(report["ready_to_be_master"])
        self.assertTrue(report["sections"]["experience"])
        self.assertEqual(report["contact"]["email"],
                         "candidate@example.com")
        self.assertGreaterEqual(report["date_ranges_found"], 0)

    def test_import_gaps_become_questions(self):
        report = import_cv_report("Candidate Name\nDid some work.\n")
        self.assertFalse(report["ready_to_be_master"])
        self.assertTrue(report["questions_for_user"])
        self.assertIn("experience", report["missing_sections"])

    def test_build_cv_from_fields_only(self):
        built = build_cv({
            "name": "Candidate Name",
            "contact": {"email": "candidate@example.com"},
            "experience": ["Led a team of 6 in 2025"],
            "skills": ["SQL", "Python"]})
        self.assertIn("Experience", built["text"])
        self.assertIn("SQL, Python", built["text"])
        self.assertIn("education", built["omitted_fields"])
        self.assertIn("summary", built["omitted_fields"])


class MasterStructureTests(unittest.TestCase):
    MASTER = ("Candidate Name\ncandidate@example.com | +100 555 0100\n"
              "\nPROFESSIONAL EXPERIENCE\n"
              "- Led a team of 6 and cut report time by 42% in 2025.\n"
              "\nCore Competencies\nSQL, Python, dashboards\n"
              "\nEducation\nBSc Statistics, Example University, 2019\n")

    def test_headings_verbatim_and_order_preserved(self):
        html = render_html(self.MASTER)
        self.assertIn("<h2>PROFESSIONAL EXPERIENCE</h2>", html)
        self.assertIn("<h2>Core Competencies</h2>", html)
        self.assertLess(html.index("PROFESSIONAL EXPERIENCE"),
                        html.index("Core Competencies"))
        self.assertIn(r"\section*{Core Competencies}",
                      render_latex(self.MASTER))
        ok = check_master_structure(self.MASTER, self.MASTER)
        self.assertTrue(ok["passed"], ok)
        renamed = self.MASTER.replace("Core Competencies", "Skills")
        bad = check_master_structure(self.MASTER, renamed)
        self.assertFalse(bad["passed"])
        self.assertEqual(bad["missing_headings"], ["Core Competencies"])
        self.assertFalse(verify_rendered_text(self.MASTER,
                                              renamed)["passed"])

    def test_unpreservable_master_format_labelled_fallback(self):
        result = render_resume(self.MASTER, master_text=self.MASTER,
                               master_format="pdf", master_pages=2,
                               master_bytes=164406)
        self.assertTrue(result["structure_check"]["passed"])
        self.assertFalse(result["format_preservation"]["preserved"])
        self.assertTrue(
            result["format_preservation"]["labelled_fallback"])
        self.assertTrue(any("labelled" in w
                            for w in result["warnings"]))
        text_result = render_resume(self.MASTER,
                                    master_text=self.MASTER,
                                    master_format="text")
        self.assertTrue(
            text_result["format_preservation"]["preserved"])

    def test_verify_pdf_pages_against_master(self):
        with tempfile.TemporaryDirectory() as tmp:
            three = Path(tmp) / "three.pdf"
            make_pdf(three, self.MASTER.splitlines(), pages=3)
            result = verify_pdf(three, master_pages=2,
                                master_text=self.MASTER)
            self.assertEqual(result["pages"], 3)
            self.assertTrue(result["over_length"])
            self.assertFalse(result["accepted"])
            self.assertTrue(any("never cut" in w
                                for w in result["warnings"]))
            two = Path(tmp) / "two.pdf"
            make_pdf(two, self.MASTER.splitlines(), pages=2)
            ok = verify_pdf(two, master_pages=2,
                            master_text=self.MASTER)
            self.assertTrue(ok["accepted"], ok["reasons"])

    def test_verify_pdf_plain_tiny_regenerated_hard_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp) / "plain.pdf"
            make_pdf(plain, ["Candidate Name",
                             "candidate@example.com",
                             "Summary", "Analyst with dashboards "
                             "and weekly reports for a team."] * 3,
                     pages=3)
            result = verify_pdf(plain, master_pages=2,
                                master_bytes=164406,
                                master_text=self.MASTER)
            self.assertFalse(result["accepted"])
            self.assertTrue(result["plain_regenerated"])
            self.assertIn("Core Competencies",
                          result["missing_headings"])
            self.assertTrue(any("plain regenerated" in r
                                for r in result["reasons"]))


if __name__ == "__main__":
    unittest.main()
