"""Master CV file preservation tests (fictional data only)."""
import hashlib
import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_writing import master_file as mf  # noqa: E402

STYLES = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/'
    'wordprocessingml/2006/main">'
    '<w:style w:styleId="Title"><w:name w:val="Title"/>'
    '<w:rPr><w:rFonts w:ascii="Georgia"/><w:sz w:val="36"/></w:rPr>'
    '</w:style>'
    '<w:style w:styleId="Heading1"><w:name w:val="heading 1"/>'
    '<w:rPr><w:color w:val="165534"/></w:rPr></w:style></w:styles>')
THEME = "<a:theme xmlns:a='urn:example'><a:themeElements/></a:theme>"


def styled_docx(padding=0):
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r>'
        '<w:t>Alex Example</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>alex@example.com | Example City</w:t>'
        '</w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Experience</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Built a roadmap process used by 40000 '
        'people.</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Areas of Expertise</w:t></w:r></w:p>'
        '<w:p><w:r><w:rPr><w:b/><w:sz w:val="20"/></w:rPr>'
        '<w:t>roadmap, sql, analytics</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Education</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>BSc, Example University.</w:t></w:r></w:p>'
        '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/></w:sectPr>'
        '</w:body></w:document>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", STYLES)
        archive.writestr("word/theme/theme1.xml", THEME)
        archive.writestr("docProps/app.xml",
                         "<Properties><Pages>2</Pages></Properties>")
        if padding:
            archive.writestr("word/media/padding.bin",
                             b"x" * padding)
    return buffer.getvalue()


def master_pdf(pages=2, size=164406):
    body = (b"%PDF-1.4\n"
            + b"1 0 obj<</Type /Page>>endobj\n" * pages
            + b"trailer<</Root 1 0 R>>\n%%EOF\n")
    if len(body) < size:
        body += b"% padding " * ((size - len(body)) // 10 + 1)
    return body[:size] if len(body) > size else body


class InspectTest(unittest.TestCase):
    def test_inspect_docx_and_pdf(self):
        meta = mf.inspect_master_file(styled_docx(), "cv.docx")
        self.assertEqual(meta["format"], "docx")
        self.assertEqual(meta["page_count"], 2)
        self.assertEqual(meta["headings"],
                         ["Experience", "Areas of Expertise",
                          "Education"])
        self.assertIn("Alex Example", meta["text"])
        pdf = master_pdf()
        meta = mf.inspect_master_file(pdf, "cv.pdf")
        self.assertEqual(meta["format"], "pdf")
        self.assertEqual(meta["page_count"], 2)
        self.assertEqual(meta["size_bytes"], len(pdf))
        self.assertEqual(meta["sha256"],
                         hashlib.sha256(pdf).hexdigest())

    def test_inspect_rejects_text_as_master(self):
        with self.assertRaises(ValueError):
            mf.inspect_master_file(b"plain text", "cv.txt")


class DocxTailoringTest(unittest.TestCase):
    def test_words_only_preserves_styles_and_headings(self):
        master = styled_docx()
        result = mf.tailor_docx_bytes(master, ["a/b testing",
                                               "stakeholders"])
        tailored = result["data"]
        self.assertEqual(result["added_keywords"],
                         ["a/b testing", "stakeholders"])
        with zipfile.ZipFile(io.BytesIO(master)) as before, \
                zipfile.ZipFile(io.BytesIO(tailored)) as after:
            self.assertEqual(before.read("word/styles.xml"),
                             after.read("word/styles.xml"))
            self.assertEqual(before.read("word/theme/theme1.xml"),
                             after.read("word/theme/theme1.xml"))
            self.assertEqual(before.namelist(), after.namelist())
            document = after.read("word/document.xml").decode()
        self.assertTrue(result["proof"]["styles_xml_byte_identical"])
        self.assertTrue(
            result["proof"]["preserved_entries_byte_identical"])
        self.assertEqual(result["proof"]["entries_changed"],
                         ["word/document.xml"])
        self.assertEqual(result["proof"]["removed_from_master"],
                         "nothing")
        self.assertEqual(mf.docx_headings(tailored),
                         mf.docx_headings(master))
        text = mf.extract_docx_text(tailored)
        self.assertIn("a/b testing", text)
        self.assertIn("roadmap, sql, analytics", text)
        # Added run copies the skills run properties (bold, size).
        self.assertIn("<w:b", document)

    def test_no_keywords_returns_master_unchanged(self):
        master = styled_docx()
        result = mf.tailor_docx_bytes(master, ["roadmap"])
        self.assertEqual(result["data"], master)
        self.assertEqual(result["added_keywords"], [])


class PacketFileChoiceTest(unittest.TestCase):
    def masters(self, pdf=None, docx=None):
        out = {}
        for fmt, data in (("pdf", pdf), ("docx", docx)):
            if data:
                meta = mf.inspect_master_file(data, f"cv.{fmt}")
                meta["data"] = data
                out[fmt] = meta
        return out

    def test_pdf_only_uploads_unchanged_with_flag(self):
        pdf = master_pdf()
        built = mf.build_packet_file(
            self.masters(pdf=pdf), keywords=["sql"],
            candidate_name="Alex Example", role_title="Product Manager")
        self.assertEqual(built["data"], pdf)
        self.assertEqual(built["sha256"], built["master_sha256"])
        self.assertEqual(built["source"], "pdf_master_unchanged")
        self.assertIn(mf.PDF_UNCHANGED_FLAG, built["flags"])
        self.assertEqual(built["keywords_for_cover_letter"], ["sql"])
        self.assertEqual(
            built["filename"],
            "cv.pdf")  # master stem copied (Peter rule 15 Dec 2026)

    def test_docx_only_vacancy_tailored_docx_named(self):
        # Word/DOCX only on the form is the one case that uploads DOCX.
        for accepted in (["docx"], ["word"], [".docx"]):
            built = mf.build_packet_file(
                self.masters(pdf=master_pdf(), docx=styled_docx()),
                keywords=["a/b testing"],
                candidate_name="Alex Example",
                role_title="Product Manager",
                accepted_formats=accepted)
            self.assertEqual(built["format"], "docx", accepted)
            self.assertEqual(built["source"], "docx_master_tailored")
            self.assertEqual(
                built["filename"],
                "cv.docx")  # master stem copied
            self.assertIn("a/b testing",
                          mf.extract_docx_text(built["data"]))

    def test_pdf_default_when_unspecified_or_both_accepted(self):
        # A form asking for a CV/resume, or accepting PDF and DOCX,
        # uploads the tailored DOCX converted to PDF by default.
        converted = master_pdf(pages=2, size=50000)
        seen = []

        def convert(data):
            seen.append(data)
            return converted, "soffice"

        for accepted in (None, ["pdf", "docx"], ["pdf"]):
            built = mf.build_packet_file(
                self.masters(pdf=master_pdf(), docx=styled_docx()),
                keywords=["a/b testing"],
                candidate_name="Alex Example",
                role_title="Product Manager",
                accepted_formats=accepted, converter=convert)
            self.assertEqual(built["format"], "pdf", accepted)
            self.assertEqual(
                built["source"], "docx_master_tailored_converted")
            self.assertEqual(
                built["filename"],
                "cv.pdf")  # master stem copied (Peter rule 15 Dec 2026)
            self.assertEqual(built["data"], converted)
            self.assertEqual(built["flags"], [])
            self.assertIn("a/b testing",
                          mf.extract_docx_text(seen[-1]))

    def test_no_converter_uses_pdf_master_flagged(self):
        pdf = master_pdf()
        for accepted in (None, ["pdf", "docx"], ["pdf"]):
            built = mf.build_packet_file(
                self.masters(pdf=pdf, docx=styled_docx()),
                keywords=["sql"], accepted_formats=accepted,
                converter=lambda data: (None, None))
            self.assertEqual(built["data"], pdf, accepted)
            self.assertEqual(built["source"], "pdf_master_unchanged")
            self.assertIn(mf.PDF_UNCHANGED_FLAG, built["flags"])
            self.assertEqual(
                built["keywords_for_cover_letter"], ["sql"])

    def test_no_converter_docx_only_master_blocks(self):
        for accepted in (None, ["pdf"]):
            built = mf.build_packet_file(
                self.masters(docx=styled_docx()), keywords=["sql"],
                accepted_formats=accepted,
                converter=lambda data: (None, None))
            self.assertIsNone(built["data"], accepted)
            self.assertEqual(built["source"],
                             "blocked_no_accepted_format")

    def test_converter_path_keeps_hash_lineage(self):
        docx = styled_docx()
        pdf = master_pdf()
        converted = master_pdf(pages=2, size=50000)
        built = mf.build_packet_file(
            self.masters(pdf=pdf, docx=docx),
            keywords=["a/b testing"],
            converter=lambda data: (converted, "soffice"))
        proof = built["proof"]
        self.assertEqual(built["data"], converted)
        self.assertEqual(proof["converter"], "soffice")
        self.assertEqual(proof["master_docx_sha256"],
                         hashlib.sha256(docx).hexdigest())
        self.assertEqual(proof["master_pdf_sha256"],
                         hashlib.sha256(pdf).hexdigest())
        self.assertNotEqual(proof["tailored_docx_sha256"],
                            proof["master_docx_sha256"])
        self.assertEqual(proof["converted_pdf_sha256"],
                         hashlib.sha256(converted).hexdigest())
        self.assertEqual(built["sha256"],
                         proof["converted_pdf_sha256"])
        self.assertEqual(proof["master_pdf_page_count"], 2)
        self.assertEqual(proof["converted_pdf_page_count"], 2)
        self.assertEqual(proof["expected_page_count"], 2)
        self.assertTrue(proof["conversion_verified"])

    def test_degraded_conversion_falls_back_to_pdf_master(self):
        # Missing font shape: a 2-page master converts to 3 pages.
        # The degraded PDF must not upload; the exact PDF master
        # goes up flagged, keywords move to the cover letter.
        pdf = master_pdf(pages=2)
        degraded = master_pdf(pages=3, size=100119)
        built = mf.build_packet_file(
            self.masters(pdf=pdf, docx=styled_docx()),
            keywords=["a/b testing"],
            converter=lambda data: (degraded, "soffice"))
        self.assertEqual(built["data"], pdf)
        self.assertEqual(built["source"], "pdf_master_unchanged")
        self.assertEqual(built["sha256"],
                         hashlib.sha256(pdf).hexdigest())
        self.assertIn(mf.PDF_UNCHANGED_FLAG, built["flags"])
        joined = " ".join(built["flags"])
        self.assertIn("conversion page mismatch", joined)
        self.assertIn("3 pages", joined)
        self.assertIn("2-page", joined)
        self.assertIn("missing font", joined)
        self.assertEqual(built["keywords_in_file"], [])
        self.assertEqual(built["keywords_for_cover_letter"],
                         ["a/b testing"])
        attempt = built["proof"]["conversion_attempt"]
        self.assertEqual(attempt["converter"], "soffice")
        self.assertEqual(attempt["converted_pdf_sha256"],
                         hashlib.sha256(degraded).hexdigest())
        self.assertEqual(attempt["converted_pdf_page_count"], 3)
        self.assertEqual(attempt["expected_page_count"], 2)
        self.assertFalse(attempt["conversion_verified"])
        self.assertIn("tailored_docx_sha256", attempt)

    def test_degraded_conversion_without_pdf_twin_blocks(self):
        degraded = master_pdf(pages=3, size=100119)
        built = mf.build_packet_file(
            self.masters(docx=styled_docx()),
            keywords=["a/b testing"],
            converter=lambda data: (degraded, "soffice"))
        self.assertIsNone(built["data"])
        self.assertEqual(built["source"],
                         "blocked_no_accepted_format")
        joined = " ".join(built["flags"])
        self.assertIn("conversion page mismatch", joined)
        self.assertIn("missing font", joined)

    def test_pdf_page_count_reads_compressed_streams(self):
        import zlib
        stream = zlib.compress(
            b"1 0 obj<</Type /Page>>endobj "
            b"2 0 obj<</Type /Page>>endobj "
            b"3 0 obj<</Type /Pages /Count 2>>endobj")
        data = (b"%PDF-1.5\n4 0 obj<</Type /ObjStm /Length "
                + str(len(stream)).encode()
                + b" /Filter /FlateDecode>>stream\n" + stream
                + b"\nendstream endobj\n%%EOF\n")
        self.assertEqual(mf.pdf_page_count_bytes(data), 2)

    def test_no_master_needs_consent_for_text_fallback(self):
        built = mf.build_packet_file(
            {}, tailored_text="Alex Example\nSkills: sql")
        self.assertIsNone(built["data"])
        self.assertIn(mf.NO_MASTER_FLAG, built["flags"])
        built = mf.build_packet_file(
            {}, tailored_text="Alex Example\nSkills: sql",
            allow_text_fallback=True)
        self.assertEqual(built["source"], "text_fallback_labelled")
        self.assertIn(mf.TEXT_FALLBACK_FLAG, built["flags"])

    def test_bundled_garamond_substitute_fontconfig(self):
        # A Garamond CV must not reflow on a host without Garamond:
        # bundled EB Garamond plus an alias config for the converter.
        import tempfile
        fonts = mf._bundled_fonts_dir()
        self.assertIsNotNone(fonts)
        names = sorted(p.name for p in fonts.glob("*.ttf"))
        self.assertEqual(names, [
            "EBGaramond-Bold.ttf", "EBGaramond-BoldItalic.ttf",
            "EBGaramond-Italic.ttf", "EBGaramond-Regular.ttf"])
        self.assertTrue((fonts / "OFL.txt").exists())
        with tempfile.TemporaryDirectory() as folder:
            conf = mf._fontconfig_file(folder)
            text = conf.read_text(encoding="utf-8")
            self.assertIn("<string>Garamond</string>", text)
            self.assertIn("<string>EB Garamond</string>", text)
            self.assertIn(str(fonts), text)

    def test_clean_filename(self):
        self.assertEqual(
            mf.clean_resume_filename("Alex Example",
                                     "Senior Product Manager!",
                                     "docx"),
            "Alex-Example-Senior-Product-Manager-Resume.docx")


if __name__ == "__main__":
    unittest.main()
