"""Master CV file preservation: store the user file, tailor words only.

The user uploads a master CV as PDF and/or DOCX. That file is the
design. Tailoring edits words inside it and never re-renders a plain
substitute:

- DOCX master: only ``word/document.xml`` text runs change. Keywords
  that the master already supports are appended to the expertise or
  skills section in a run that copies the neighbouring run properties,
  so styles, fonts, theme, sections and layout stay as uploaded.
  Every other zip entry, ``word/styles.xml`` included, is copied
  byte for byte. Headings stay verbatim. Nothing is removed.
- Format choice: a form asking for a CV or resume uploads PDF by
  default. The tailored DOCX is converted to PDF (LibreOffice) when
  PDF is accepted or the accepted formats are unspecified, and the
  tailored DOCX itself uploads only when the form asks for Word or
  DOCX only. Conversion is verified before upload: when the PDF
  twin (or the DOCX master) records a page count, the converted PDF
  must match it exactly, because a missing font silently reflows a
  CV onto extra pages. A mismatched conversion never uploads. The
  exact PDF master goes up instead, flagged, with keywords moved to
  the cover letter; with no PDF twin the packet blocks. The same
  fallback and block apply when no converter is installed. Proof
  records the hash lineage master to tailored DOCX to converted
  PDF, the converter, and every page count.
- PDF master only: the master PDF bytes are uploaded unchanged. A PDF
  is a fixed-layout file; editing its text layer safely without
  touching the design is not something this stdlib code can promise,
  so it does not fake it. Supported keywords go in the cover letter
  and answers, and the packet is flagged so the user can upload a
  DOCX twin for in-file tailoring. A regenerated plain PDF is never
  substituted for the master.
- No master file: a text render is a labelled fallback only, and only
  when the user consent setting ``allow_text_fallback`` is true.

Standard library only. This module is importable on its own (no
relative imports) so the MCP server and UI can load it by path.
"""
from __future__ import annotations

import copy
import hashlib
import io
import re
import unicodedata
import shutil
import subprocess
import tempfile
import zipfile
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET

MASTER_FORMATS = ("pdf", "docx")
PDF_UNCHANGED_FLAG = (
    "PDF master uploaded unchanged, keywords in cover letter/answers, "
    "upload DOCX twin for in-file tailoring")
TEXT_FALLBACK_FLAG = (
    "labelled text fallback: no master CV file held and the user "
    "consent setting allow_text_fallback is true")
NO_MASTER_FLAG = (
    "no master CV file held and allow_text_fallback is false: "
    "upload a master PDF or DOCX, or turn on the consent setting")
BYTE_COLLAPSE_RATIO = 0.25

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_SKILLS_HEADING = re.compile(
    r"^(areas of expertise|expertise|skills|technical skills|core "
    r"skills|key skills|core competencies|competencies|technologies|"
    r"tools|technical proficiencies)\b", re.I)
_KNOWN_HEADINGS = {
    "summary", "profile", "professional summary", "executive summary",
    "objective", "experience", "work experience",
    "professional experience", "career history", "employment history",
    "work history", "skills", "technical skills", "core skills",
    "core competencies", "key skills", "areas of expertise",
    "education", "certifications", "certification", "languages",
    "projects", "achievements", "key achievements", "accomplishments",
    "awards", "publications", "volunteering", "volunteer experience",
    "interests", "references", "training", "qualifications",
    "professional development", "tools", "technologies", "employment",
    "competencies", "expertise",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data or b"").hexdigest()


def detect_format(data: bytes, filename: str = "") -> str:
    """Format from the bytes first, filename second. Never guessed."""
    data = data or b""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if "word/document.xml" in archive.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
        return "unknown"
    lower = str(filename or "").lower()
    if lower.endswith(".pdf"):
        return "pdf"
    if lower.endswith(".docx"):
        return "docx"
    if lower.endswith((".txt", ".md", ".text")):
        return "text"
    return "unknown"


def pdf_page_count_bytes(data: bytes):
    """Page count from page objects, plain or in compressed streams.

    Converter output (LibreOffice) packs page dictionaries into
    FlateDecode object streams, so plain-text search alone would
    report no count and conversion verification could not bite.
    """
    data = data or b""
    count = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
    if count:
        return count
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        try:
            raw = zlib.decompress(match.group(1).strip(b"\r\n"))
        except zlib.error:
            continue
        count += len(re.findall(rb"/Type\s*/Page(?![s\w])", raw))
    if count:
        return count
    match = re.search(rb"/Count\s+(\d+)", data)
    return int(match.group(1)) if match else None


def extract_pdf_text_bytes(data: bytes) -> str:
    """Best-effort stdlib text layer read. Thin output is reported as
    thin by the caller; the stored master bytes never depend on it."""
    chunks = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream",
                             data or b"", re.S):
        raw = match.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        for item in re.findall(rb"\((?:\\.|[^()\\])*\)\s*Tj", raw):
            chunks.append(item[1:item.rfind(b")")])
        for arr in re.findall(rb"\[(.*?)\]\s*TJ", raw, re.S):
            for item in re.findall(rb"\((?:\\.|[^()\\])*\)", arr):
                chunks.append(item[1:-1])
        if b"BT" in raw:
            chunks.append(b"\n")
    text = b" ".join(chunks).decode("latin-1", "replace")
    text = text.replace("\\(", "(").replace("\\)", ")") \
        .replace("\\\\", "\\")
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _docx_paragraphs(document_xml: bytes):
    """(style_id, text) per paragraph, in document order."""
    root = ET.fromstring(document_xml)
    rows = []
    for para in root.iter(f"{{{_W}}}p"):
        style = ""
        ppr = para.find(f"{{{_W}}}pPr")
        if ppr is not None:
            style_el = ppr.find(f"{{{_W}}}pStyle")
            if style_el is not None:
                style = style_el.get(f"{{{_W}}}val") or ""
        parts = []
        for node in para.iter():
            if node.tag == f"{{{_W}}}t":
                parts.append(node.text or "")
            elif node.tag == f"{{{_W}}}tab":
                parts.append("\t")
            elif node.tag in (f"{{{_W}}}br", f"{{{_W}}}cr"):
                parts.append("\n")
        rows.append((style, "".join(parts).strip()))
    return rows


def _is_heading(style: str, text: str) -> bool:
    if not text:
        return False
    style_low = (style or "").lower().replace(" ", "")
    if style_low.startswith("heading"):
        return True
    return text.rstrip(":").strip().lower() in _KNOWN_HEADINGS


def extract_docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml")
    try:
        lines = [text for _style, text in _docx_paragraphs(xml) if text]
    except ET.ParseError:
        # Minimal or damaged document.xml: strip tags plainly so the
        # text still feeds analysis. The stored bytes are untouched.
        text = xml.decode("utf-8", "replace")
        text = re.sub(r"</w:p>", "\n", text)
        text = re.sub(r"<[^>]+>", "", text)
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines).strip()


def docx_headings(data: bytes) -> list:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml")
    try:
        rows = _docx_paragraphs(xml)
    except ET.ParseError:
        return []
    return [text for style, text in rows if _is_heading(style, text)]


def docx_page_count(data: bytes):
    """Page count recorded by the authoring app, when present."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if "docProps/app.xml" not in archive.namelist():
                return None
            xml = archive.read("docProps/app.xml").decode(
                "utf-8", "replace")
    except (zipfile.BadZipFile, KeyError):
        return None
    match = re.search(r"<Pages>(\d+)</Pages>", xml)
    return int(match.group(1)) if match else None


def inspect_master_file(data: bytes, filename: str = "") -> dict:
    """Metadata plus extracted text for one uploaded master file."""
    data = bytes(data or b"")
    fmt = detect_format(data, filename)
    if fmt not in MASTER_FORMATS:
        raise ValueError(
            "master CV file must be PDF or DOCX bytes; got "
            f"{fmt} for {filename or 'unnamed file'}")
    if fmt == "pdf" and not data.startswith(b"%PDF-"):
        raise ValueError("file named .pdf does not carry PDF bytes")
    text, headings, pages = "", [], None
    if fmt == "docx":
        text = extract_docx_text(data)
        headings = docx_headings(data)
        pages = docx_page_count(data)
    else:
        text = extract_pdf_text_bytes(data)
        pages = pdf_page_count_bytes(data)
    return {
        "format": fmt,
        "filename": str(filename or f"master.{fmt}"),
        "sha256": sha256_bytes(data),
        "size_bytes": len(data),
        "page_count": pages,
        "headings": headings,
        "text": text,
        "text_chars": len(text),
        "text_extraction": (
            "full" if fmt == "docx" else
            "best_effort" if len(text) >= 200 else "thin"),
    }


def clean_resume_filename(candidate_name: str, role_title: str,
                          fmt: str) -> str:
    """First-Last-Role-Resume.pdf style name, plain ASCII, no spaces."""
    def clean(value, limit=None):
        # Transliterate accents (Jose, Lukasz) instead of mangling them.
        # Letters NFKD does not decompose.
        extra = str.maketrans({"ł": "l", "Ł": "L", "ø": "o", "Ø": "O",
                               "đ": "d", "Đ": "D", "æ": "ae", "Æ": "Ae",
                               "ß": "ss", "þ": "th", "Þ": "Th", "ð": "d"})
        folded = unicodedata.normalize(
            "NFKD", str(value or "").translate(extra))
        folded = "".join(c for c in folded
                         if not unicodedata.combining(c))
        words = re.findall(r"[A-Za-z0-9]+", folded)
        if limit:
            words = words[:limit]
        return "-".join(w[:1].upper() + w[1:] for w in words)

    name = clean(candidate_name, 3) or "Candidate"
    role = clean(role_title, 5)
    parts = [name] + ([role] if role else []) + ["Resume"]
    stem = "-".join(parts)[:120].rstrip("-")
    return stem + "." + str(fmt or "pdf").lower()


def _register_namespaces(document_xml: bytes):
    for _event, (prefix, uri) in ET.iterparse(
            io.BytesIO(document_xml), events=("start-ns",)):
        try:
            ET.register_namespace(prefix, uri)
        except ValueError:
            pass  # reserved prefixes keep their default binding


def _para_text(para) -> str:
    return "".join(node.text or "" for node in para.iter(f"{{{_W}}}t"))


def _para_style(para) -> str:
    ppr = para.find(f"{{{_W}}}pPr")
    if ppr is None:
        return ""
    style_el = ppr.find(f"{{{_W}}}pStyle")
    return (style_el.get(f"{{{_W}}}val") or "") if style_el is not None \
        else ""


def _append_run(para, text: str):
    """Append a text run copying the last run properties in the
    paragraph, so font, size, colour and weight match the master."""
    runs = para.findall(f"{{{_W}}}r")
    run = ET.SubElement(para, f"{{{_W}}}r")
    if runs:
        rpr = runs[-1].find(f"{{{_W}}}rPr")
        if rpr is not None:
            run.append(copy.deepcopy(rpr))
    node = ET.SubElement(run, f"{{{_W}}}t")
    node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    node.text = text


def tailor_docx_bytes(data: bytes, keywords) -> dict:
    """Add supported keywords inside the DOCX master. Words only.

    Returns {data, added_keywords, proof}. With nothing to add the
    master bytes come back unchanged, hash and all. Only
    word/document.xml may differ; every other entry is copied byte
    for byte, which the proof records by hash.
    """
    data = bytes(data or b"")
    if detect_format(data) != "docx":
        raise ValueError("tailor_docx_bytes needs DOCX master bytes")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = [(info, archive.read(info.filename))
                   for info in archive.infolist()]
    entry_map = {info.filename: blob for info, blob in entries}
    document_xml = entry_map["word/document.xml"]
    master_text = extract_docx_text(data)
    wanted = []
    for keyword in keywords or []:
        word = str(keyword or "").strip()
        if word and word.lower() not in master_text.lower() \
                and word not in wanted:
            wanted.append(word)
    headings_before = docx_headings(data)
    preserved = {
        name: sha256_bytes(entry_map[name])
        for name in ("word/styles.xml", "word/theme/theme1.xml",
                     "word/fontTable.xml", "word/settings.xml",
                     "word/numbering.xml")
        if name in entry_map}
    if not wanted:
        return {
            "data": data, "added_keywords": [],
            "proof": {
                "method": "docx_master_unchanged_no_keywords_to_add",
                "removed_from_master": "nothing",
                "headings_verbatim": headings_before,
                "preserved_entry_sha256": preserved,
                "styles_xml_byte_identical": True,
                "document_xml_changed": False,
            }}
    _register_namespaces(document_xml)
    root = ET.fromstring(document_xml)
    body = root.find(f"{{{_W}}}body")
    if body is None:
        raise ValueError("DOCX has no document body")
    paragraphs = [child for child in body
                  if child.tag == f"{{{_W}}}p"]
    target = None
    in_skills = False
    for para in paragraphs:
        text = _para_text(para).strip()
        if _is_heading(_para_style(para), text):
            in_skills = bool(_SKILLS_HEADING.match(
                text.rstrip(":").strip()))
            continue
        if in_skills and text:
            target = para
            break
    addition = ", ".join(wanted)
    if target is not None:
        existing = _para_text(target).rstrip()
        if existing.endswith("."):
            # Keep the sentence shape: insert before the full stop by
            # appending after it as its own clause in the same run
            # style. Nothing is removed or rewritten.
            _append_run(target, " " + addition + ".")
        elif existing:
            _append_run(target, ", " + addition)
        else:
            _append_run(target, addition)
        placement = "expertise/skills section run, same run style"
    else:
        # No skills section: one new paragraph at the end, copying the
        # last body paragraph properties and run style. Headings and
        # every existing paragraph stay exactly as uploaded.
        new_para = ET.Element(f"{{{_W}}}p")
        source = paragraphs[-1] if paragraphs else None
        if source is not None:
            ppr = source.find(f"{{{_W}}}pPr")
            if ppr is not None:
                new_para.append(copy.deepcopy(ppr))
            runs = source.findall(f"{{{_W}}}r")
            run = ET.SubElement(new_para, f"{{{_W}}}r")
            if runs:
                rpr = runs[-1].find(f"{{{_W}}}rPr")
                if rpr is not None:
                    run.append(copy.deepcopy(rpr))
            node = ET.SubElement(run, f"{{{_W}}}t")
            node.set("{http://www.w3.org/XML/1998/namespace}space",
                     "preserve")
            node.text = ("Relevant skills for this role: "
                         + addition + ".")
        else:
            _append_run(new_para,
                        "Relevant skills for this role: "
                        + addition + ".")
        sect = body.find(f"{{{_W}}}sectPr")
        if sect is not None:
            body.insert(list(body).index(sect), new_para)
        else:
            body.append(new_para)
        placement = "new end paragraph copying last paragraph style"
    new_xml = ET.tostring(root, encoding="UTF-8", xml_declaration=True)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for info, blob in entries:
            new_info = zipfile.ZipInfo(info.filename,
                                       date_time=info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            new_info.internal_attr = info.internal_attr
            new_info.create_system = info.create_system
            archive.writestr(
                new_info,
                new_xml if info.filename == "word/document.xml"
                else blob)
    tailored = out.getvalue()
    with zipfile.ZipFile(io.BytesIO(tailored)) as archive:
        after = {name: sha256_bytes(archive.read(name))
                 for name in preserved}
    headings_after = docx_headings(tailored)
    return {
        "data": tailored,
        "added_keywords": wanted,
        "proof": {
            "method": "docx_words_only_tailoring",
            "placement": placement,
            "removed_from_master": "nothing",
            "headings_verbatim": headings_after,
            "headings_preserved": headings_after == headings_before,
            "preserved_entry_sha256": preserved,
            "preserved_entries_byte_identical": after == preserved,
            "styles_xml_byte_identical": (
                after.get("word/styles.xml")
                == preserved.get("word/styles.xml")),
            "document_xml_changed": True,
            "entries_changed": ["word/document.xml"],
        }}


def _bundled_fonts_dir():
    """EB Garamond substitute fonts shipped beside this module.

    A DOCX set in Garamond (the Microsoft font) reflows onto extra
    pages on a converter host without it: the usual serif fallback
    is wider and taller. The bundled static EB Garamond instances
    (SIL Open Font License, see fonts/OFL.txt) carry vertical
    metrics adjusted to a 1.15em line height so conversion keeps
    the master page count and layout. Glyphs and advances are the
    upstream font; only line-height metrics and style names were
    set when the static instances were built.
    """
    folder = Path(__file__).resolve().parent / "fonts"
    return folder if folder.is_dir() else None


def _fontconfig_file(folder):
    """fontconfig config aliasing Garamond to the bundled EB Garamond.

    Returns a path inside ``folder``, or None when no bundled fonts
    are present. System fonts stay available through the include,
    so other families in the CV resolve as before.
    """
    fonts = _bundled_fonts_dir()
    if fonts is None or not any(fonts.glob("*.ttf")):
        return None
    cache = Path(folder) / "fontconfig-cache"
    cache.mkdir(exist_ok=True)
    conf = Path(folder) / "fonts.conf"
    conf.write_text(
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
        "<fontconfig>\n"
        '  <include ignore_missing="yes">'
        "/etc/fonts/fonts.conf</include>\n"
        f"  <dir>{fonts}</dir>\n"
        f"  <cachedir>{cache}</cachedir>\n"
        '  <match target="pattern">\n'
        '    <test qual="any" name="family">'
        "<string>Garamond</string></test>\n"
        '    <edit name="family" mode="assign" binding="strong">'
        "<string>EB Garamond</string></edit>\n"
        "  </match>\n"
        "</fontconfig>\n", encoding="utf-8")
    return conf


def _convert_docx_to_pdf(data: bytes):
    """Convert with LibreOffice when installed. (pdf_bytes, tool)."""
    tool = shutil.which("soffice") or shutil.which("libreoffice")
    if not tool:
        return None, None
    with tempfile.TemporaryDirectory(prefix="jaw-convert-") as folder:
        source = Path(folder) / "master.docx"
        source.write_bytes(data)
        env = None
        conf = _fontconfig_file(folder)
        if conf is not None:
            import os
            env = dict(os.environ, FONTCONFIG_FILE=str(conf))
        try:
            proc = subprocess.run(
                [tool, "--headless", "--convert-to", "pdf",
                 "--outdir", folder, str(source)],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120, env=env)
        except (OSError, subprocess.TimeoutExpired):
            return None, tool
        target = Path(folder) / "master.pdf"
        if proc.returncode == 0 and target.exists():
            return target.read_bytes(), tool
    return None, tool


_ACCEPTED_ALIASES = {
    "pdf": "pdf",
    "application/pdf": "pdf",
    "docx": "docx",
    "word": "docx",
    "msword": "docx",
    "application/msword": "docx",
    "application/vnd.openxmlformats-officedocument"
    ".wordprocessingml.document": "docx",
}


def _normalise_accepted(accepted_formats):
    accepted = []
    for item in accepted_formats or []:
        value = str(item or "").strip().lower().lstrip(".")
        value = _ACCEPTED_ALIASES.get(value, value)
        if value in MASTER_FORMATS and value not in accepted:
            accepted.append(value)
    return accepted


def master_copied_filename(master, fmt, candidate_name="",
                           role_title=""):
    """Submission filename copied from the master stem, exact.

    PDF by default and Word only on a stated Word request, but the
    stem never changes: master ``Peter-Archibong-PM-Resume-2026.docx``
    uploads as ``Peter-Archibong-PM-Resume-2026.pdf``. Only a packet
    with no master at all falls back to a generated clean name.
    """
    filename = str((master or {}).get("filename") or "").strip()
    stem = filename.rsplit(".", 1)[0].strip() if "." in filename else filename
    if stem:
        return stem + "." + str(fmt or "pdf").lower()
    return clean_resume_filename(candidate_name, role_title, fmt)


def build_packet_file(masters, keywords=(), candidate_name="",
                      role_title="", accepted_formats=None,
                      allow_text_fallback=False, tailored_text="",
                      converter=None, word_requested=False):
    """Pick and build the exact CV file a packet uploads.

    ``masters`` maps format to {data, sha256, size_bytes, page_count,
    headings, filename}. Returns a dict with ``data`` bytes (or None
    when nothing honest can be uploaded), filename, format, source,
    hash lineage, proof and flags. It never re-renders a formatted
    master from text.
    """
    masters = masters or {}
    accepted = _normalise_accepted(accepted_formats)
    docx = masters.get("docx")
    pdf = masters.get("pdf")

    def result(data, fmt, source, master, proof, flags,
               keywords_in_file, keywords_for_cover):
        return {
            "data": data,
            "filename": master_copied_filename(
                master, fmt, candidate_name, role_title)
            if fmt else "",
            "format": fmt,
            "source": source,
            "sha256": sha256_bytes(data) if data else None,
            "size_bytes": len(data) if data else 0,
            "page_count": (
                pdf_page_count_bytes(data) if fmt == "pdf" and data
                else docx_page_count(data) if fmt == "docx" and data
                else (master or {}).get("page_count")),
            "headings": list((master or {}).get("headings") or []),
            "master_format": (master or {}).get("format"),
            "master_sha256": (master or {}).get("sha256"),
            "master_size_bytes": (master or {}).get("size_bytes"),
            "master_page_count": (master or {}).get("page_count"),
            "proof": proof,
            "flags": flags,
            "keywords_in_file": keywords_in_file,
            "keywords_for_cover_letter": keywords_for_cover,
            "upload_instruction": (
                "Upload this exact file. Never re-render the CV from "
                "text, never substitute a plain regenerated copy."
                if data else
                "No CV file can be uploaded honestly yet. Resolve "
                "the flag first; never substitute a plain "
                "regenerated copy."),
        }

    if docx and docx.get("data"):
        tailored = tailor_docx_bytes(docx["data"], keywords)
        lineage = {
            "master_docx_sha256": docx.get("sha256"),
            "master_pdf_sha256": (pdf or {}).get("sha256"),
            "tailored_docx_sha256": sha256_bytes(tailored["data"]),
            "master_docx_page_count": docx.get("page_count"),
            "master_pdf_page_count": (pdf or {}).get("page_count"),
        }
        if accepted == ["docx"] or word_requested:
            # PDF only by default. Word uploads only when the page
            # specifically requests Word/DOCX or states it is allowed
            # and PDF is refused (word_requested, recorded by agent).
            proof = dict(tailored["proof"], **lineage)
            return result(
                tailored["data"], "docx", "docx_master_tailored",
                docx, proof, [], tailored["added_keywords"], [])
        # PDF by default: PDF accepted, or formats unspecified.
        # Convert the tailored DOCX, then verify the conversion
        # before anything uploads. A missing font reflows the CV
        # onto extra pages; that degraded PDF never ships silently.
        convert = converter or _convert_docx_to_pdf
        pdf_bytes, tool = convert(tailored["data"])
        expected_pages = (pdf or {}).get("page_count") \
            or docx.get("page_count")
        if pdf_bytes:
            converted_pages = pdf_page_count_bytes(pdf_bytes)
            attempt = dict(lineage, **{
                "converter": tool or "converter",
                "converted_from_format": "docx",
                "converted_pdf_sha256": sha256_bytes(pdf_bytes),
                "converted_pdf_size_bytes": len(pdf_bytes),
                "converted_pdf_page_count": converted_pages,
                "expected_page_count": expected_pages,
            })
            # Exact page match is required whenever a master page
            # count is known. With no count on either twin there is
            # nothing to verify against; the proof says so plainly.
            verified = (expected_pages is None
                        or converted_pages == expected_pages)
            attempt["conversion_verified"] = bool(
                verified and expected_pages is not None)
            if verified:
                proof = dict(tailored["proof"], **attempt)
                proof["method"] = \
                    "docx_master_tailored_then_converted"
                return result(
                    pdf_bytes, "pdf",
                    "docx_master_tailored_converted",
                    docx, proof, [], tailored["added_keywords"], [])
            mismatch = (
                "conversion page mismatch: converted PDF is "
                f"{converted_pages} pages against a "
                f"{expected_pages}-page master, a missing font on "
                "the converting machine is the likely cause, so "
                "the degraded conversion was not uploaded")
            if pdf and pdf.get("data"):
                return result(
                    pdf["data"], "pdf", "pdf_master_unchanged", pdf,
                    {"method": "pdf_master_unchanged",
                     "removed_from_master": "nothing",
                     "hash_lineage":
                         "file hash equals master hash",
                     "conversion_attempt": attempt},
                    [PDF_UNCHANGED_FLAG, mismatch],
                    [], [str(k) for k in keywords or []])
            return result(
                None, None, "blocked_no_accepted_format", docx,
                {"method": "blocked",
                 "removed_from_master": "nothing",
                 "conversion_attempt": attempt},
                [mismatch + ": no PDF twin is held to fall back "
                 "to, so the packet is blocked. Install the "
                 "master fonts for the converter or upload a "
                 "PDF twin."],
                [], [str(k) for k in keywords or []])
        if pdf and pdf.get("data"):
            return result(
                pdf["data"], "pdf", "pdf_master_unchanged", pdf,
                {"method": "pdf_master_unchanged",
                 "removed_from_master": "nothing",
                 "hash_lineage": "file hash equals master hash",
                 "conversion_attempt": dict(
                     lineage, converter=tool,
                     converted_pdf_sha256=None,
                     converted_pdf_page_count=None,
                     expected_page_count=expected_pages,
                     conversion_verified=False)},
                [PDF_UNCHANGED_FLAG,
                 "no DOCX to PDF converter available, so the "
                 "tailored DOCX could not be converted"],
                [], [str(k) for k in keywords or []])
        return result(
            None, None, "blocked_no_accepted_format", docx,
            {"method": "blocked",
             "removed_from_master": "nothing",
             "conversion_attempt": dict(
                 lineage, converter=tool,
                 converted_pdf_sha256=None,
                 converted_pdf_page_count=None,
                 expected_page_count=expected_pages,
                 conversion_verified=False)},
            ["the packet uploads PDF by default, the master is "
             "DOCX only, and no DOCX to PDF converter is "
             "available: install LibreOffice or upload a PDF "
             "twin. The DOCX was not re-rendered as a plain PDF."],
            [], [str(k) for k in keywords or []])
    if pdf and pdf.get("data"):
        if accepted and "pdf" not in accepted:
            return result(
                None, None, "blocked_no_accepted_format", pdf,
                {"method": "blocked",
                 "removed_from_master": "nothing"},
                ["vacancy does not accept PDF and no DOCX master "
                 "twin is held: upload the DOCX twin. The PDF was "
                 "not re-rendered as a plain substitute."],
                [], [str(k) for k in keywords or []])
        return result(
            pdf["data"], "pdf", "pdf_master_unchanged", pdf,
            {"method": "pdf_master_unchanged",
             "removed_from_master": "nothing",
             "hash_lineage": "file hash equals master hash",
             "headings_verbatim": list(pdf.get("headings") or [])},
            [PDF_UNCHANGED_FLAG], [],
            [str(k) for k in keywords or []])
    if allow_text_fallback and str(tailored_text or "").strip():
        data = str(tailored_text).encode("utf-8")
        return result(
            data, "txt", "text_fallback_labelled", None,
            {"method": "text_fallback_labelled",
             "removed_from_master": "nothing"},
            [TEXT_FALLBACK_FLAG], [], [])
    return result(
        None, None, "no_master_file", None,
        {"method": "none", "removed_from_master": "nothing"},
        [NO_MASTER_FLAG], [], [str(k) for k in keywords or []])
