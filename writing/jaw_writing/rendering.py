"""Rendering: LaTeX / Typst / HTML / text, parse test, PDF verification.

External renderers (pdflatex, tectonic, typst, pdftotext) are used only
when installed. HTML and text fallback always work and a missing TeX
install never blocks a packet. Rendering never cuts content: over-length
against the master page count is flagged, not trimmed here.

Master structure rules: rendering runs from the master structure.
Section headings stay verbatim and in master order; a renamed heading
is a removal, not a style choice. The user copy and format are the
master. Where the master file format (for example a formatted PDF or
DOCX) cannot be preserved by a text renderer, the fallback is labelled
as a fallback in the result, never passed off silently as the master
format, and a plain tiny regenerated PDF with headings missing
hard-fails verification. The template is an original ATS-safe spec
written for this package; no third-party template code is copied.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import zlib
from pathlib import Path

from ._common import (KNOWN_HEADINGS, headings_missing,
                      is_heading_line, issue,
                      lines_missing, master_headings, normalise,
                      normalise_line, paragraphs, word_count)
from .packet import check_over_length

ATS_TEMPLATE_SPEC = {
    "layout": "single column, top to bottom reading order",
    "headings": ["Summary", "Experience", "Skills", "Education",
                 "Projects"],
    "fonts": "standard text fonts only (no icon fonts for contact data)",
    "margins_mm": 18,
    "body_pt": 10.5,
    "forbidden": ["tables for layout", "text boxes", "images of text",
                  "headers/footers carrying contact details",
                  "multi-column layout", "white or hidden text",
                  "keyword stuffing"],
    "contact": "name, email, phone, location as plain text in the body",
    "dates": "Month YYYY - Month YYYY, plain text",
    "file_name": "candidate-name-role.pdf (plain, no spaces)",
}

_HEADINGS = {h.lower() for h in ATS_TEMPLATE_SPEC["headings"]} | {
    "work history", "profile", "employment", "certifications",
    "languages", "portfolio proof", "professional experience",
    "work experience", "core competencies", "technical skills",
    "professional summary", "career history", "employment history"}


def _sections_from_text(text):
    """Split resume text into (heading, lines) preserving order.

    Headings are kept verbatim, case included: rendering from the
    master structure never renames a section. Known headings and
    generic title-case or all-caps heading lines both count.
    """
    sections, current = [], ("", [])
    prev_blank, prev_heading, seen = True, False, False
    for line in (text or "").splitlines():
        clean = line.strip()
        if not clean:
            prev_blank, prev_heading = True, False
            continue
        known = clean.rstrip(":").strip().lower() in KNOWN_HEADINGS
        heading = is_heading_line(clean, prev_blank=prev_blank,
                                  is_first=not seen) \
            and (known or not prev_heading)
        if heading:
            if current[1] or current[0]:
                sections.append(current)
            current = (clean.rstrip(":").strip(), [])
        else:
            current[1].append(clean)
        seen = True
        prev_blank = False
        prev_heading = heading
    if current[1] or current[0]:
        sections.append(current)
    return sections


def check_master_structure(master, tailored):
    """Master headings verbatim and in master order in the tailored CV."""
    headings = master_headings(master)
    tailored_norm = normalise_line(tailored)
    missing = headings_missing(master, tailored)
    positions = []
    for heading in headings:
        needle = f" {normalise_line(heading)} "
        positions.append(f" {tailored_norm} ".find(needle))
    present = [pos for pos in positions if pos >= 0]
    order_preserved = present == sorted(present)
    return {"passed": not missing and order_preserved,
            "master_headings": headings,
            "missing_headings": missing,
            "order_preserved": order_preserved,
            "detail": ("master headings verbatim, section order "
                       "preserved" if not missing and order_preserved
                       else f"missing or renamed headings: {missing}; "
                            f"section order preserved: "
                            f"{order_preserved}")}


def _coerce_source(source):
    """Accept plain text or a dict {name, contact, sections:[...]}."""
    if isinstance(source, dict):
        lines = []
        if source.get("name"):
            lines.append(str(source["name"]))
        contact = source.get("contact") or {}
        if isinstance(contact, dict):
            bits = [str(contact[k]) for k in
                    ("email", "phone", "location", "url") if contact.get(k)]
        else:
            bits = [str(contact)]
        if bits:
            lines.append(" | ".join(bits))
        if source.get("target_title"):
            lines.append(str(source["target_title"]))
        for section in source.get("sections") or []:
            if isinstance(section, dict):
                if section.get("heading"):
                    lines += ["", str(section["heading"])]
                lines += [str(x) for x in section.get("lines") or []]
            else:
                lines += ["", str(section)]
        if source.get("text"):
            lines += ["", str(source["text"])]
        return "\n".join(lines).strip() + "\n"
    return (source or "").strip() + "\n"


# --------------------------------------------------------------------------
# Format renderers (source generation always works, stdlib only)
# --------------------------------------------------------------------------

def render_text(source):
    return _coerce_source(source)


def render_html(source, title="Resume"):
    text = _coerce_source(source)
    parts = []
    for heading, lines in _sections_from_text(text):
        if heading:
            parts.append(f"<h2>{html.escape(heading)}</h2>")
        for line in lines:
            if line.startswith(("- ", "* ", "• ")):
                parts.append(f"<ul><li>{html.escape(line[2:].strip())}"
                             "</li></ul>")
            elif not parts and line == lines[0]:
                parts.append(f"<h1>{html.escape(line)}</h1>")
            else:
                parts.append(f"<p>{html.escape(line)}</p>")
    body = "\n".join(parts)
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n"
            "<meta charset=\"utf-8\">\n"
            f"<title>{html.escape(title)}</title>\n"
            "<style>body{font-family:Georgia,serif;max-width:46rem;"
            "margin:2rem auto;line-height:1.45;color:#111}"
            "h1{font-size:1.5rem;margin:0}h2{font-size:1.05rem;"
            "text-transform:uppercase;letter-spacing:.04em;"
            "border-bottom:1px solid #999}ul{margin:.2rem 0 .2rem 1.2rem;"
            "padding:0}p{margin:.25rem 0}</style>\n</head>\n<body>\n"
            f"{body}\n</body>\n</html>\n")


_LATEX_ESCAPES = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%",
                  "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
                  "}": r"\}", "~": r"\textasciitilde{}",
                  "^": r"\textasciicircum{}"}


def _latex_escape(text):
    return "".join(_LATEX_ESCAPES.get(c, c) for c in text)


def render_latex(source):
    text = _coerce_source(source)
    out = [r"\documentclass[10.5pt,a4paper]{article}",
           r"\usepackage[margin=18mm]{geometry}",
           r"\usepackage{enumitem}\setlist[itemize]{leftmargin=*,"
           r"itemsep=1pt,topsep=2pt}",
           r"\usepackage[hidelinks]{hyperref}",
           r"\pagestyle{empty}\setlength{\parindent}{0pt}",
           r"\begin{document}"]
    first = True
    for heading, lines in _sections_from_text(text):
        if heading:
            out.append(r"\section*{" + _latex_escape(heading) + "}")
        bullets = []
        for line in lines:
            if line.startswith(("- ", "* ", "• ")):
                bullets.append(line[2:].strip())
                continue
            if bullets:
                out.append(r"\begin{itemize}")
                out += [r"\item " + _latex_escape(b) for b in bullets]
                out.append(r"\end{itemize}")
                bullets = []
            if first:
                out.append(r"{\Large\bfseries " + _latex_escape(line)
                           + r"}\par")
                first = False
            else:
                out.append(_latex_escape(line) + r"\par")
        if bullets:
            out.append(r"\begin{itemize}")
            out += [r"\item " + _latex_escape(b) for b in bullets]
            out.append(r"\end{itemize}")
    out.append(r"\end{document}")
    return "\n".join(out) + "\n"


def _typst_escape(text):
    return re.sub(r"([#*_`$@<>\[\]\\])", r"\\\1", text)


def render_typst(source):
    text = _coerce_source(source)
    out = ['#set page(paper: "a4", margin: 18mm)',
           '#set text(size: 10.5pt)',
           '#set par(leading: 0.55em)']
    first = True
    for heading, lines in _sections_from_text(text):
        if heading:
            out.append(f"== {_typst_escape(heading)}")
        for line in lines:
            if line.startswith(("- ", "* ", "• ")):
                out.append(f"- {_typst_escape(line[2:].strip())}")
            elif first:
                out.append(f"= {_typst_escape(line)}")
                first = False
            else:
                out.append(_typst_escape(line) + " \\")
    return "\n".join(out) + "\n"


RENDERERS = {"text": render_text, "html": render_html,
             "latex": render_latex, "typst": render_typst}
_EXT = {"text": "txt", "html": "html", "latex": "tex", "typst": "typ"}


def available_tools():
    return {tool: shutil.which(tool) for tool in
            ("pdflatex", "tectonic", "typst", "pdftotext")}


def _try_pdf(fmt, source_path, out_dir, timeout=60):
    """Compile a PDF when a renderer is installed; never raise."""
    tools = available_tools()
    stem = Path(source_path).stem
    pdf = Path(out_dir) / f"{stem}.pdf"
    if fmt == "latex":
        cmd = None
        if tools["pdflatex"]:
            cmd = [tools["pdflatex"], "-interaction=nonstopmode",
                   "-halt-on-error", "-output-directory", str(out_dir),
                   str(source_path)]
        elif tools["tectonic"]:
            cmd = [tools["tectonic"], "--outdir", str(out_dir),
                   str(source_path)]
        if not cmd:
            return {"status": "renderer_missing",
                    "detail": "no pdflatex/tectonic installed; HTML/text "
                              "fallback stands"}
    elif fmt == "typst":
        if not tools["typst"]:
            return {"status": "renderer_missing",
                    "detail": "no typst installed; HTML/text fallback stands"}
        cmd = [tools["typst"], "compile", str(source_path), str(pdf)]
    else:
        return {"status": "not_applicable"}
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "failed", "detail": str(exc)[:300]}
    if proc.returncode == 0 and pdf.exists():
        return {"status": "ok", "pdf": str(pdf)}
    tail = (proc.stdout + proc.stderr)[-500:]
    return {"status": "failed", "detail": tail}


_UNPRESERVABLE_MASTER_FORMATS = {
    "pdf", "doc", "docx", "odt", "rtf", "pages", "keynote"}


def render_resume(source, out_dir=None, formats=("text", "html", "latex",
                                                 "typst"), make_pdf=True,
                  master_text=None, master_format=None, master_pages=2,
                  master_bytes=None):
    """Render every requested format; HTML/text always succeed.

    Rendering runs from the master structure: headings verbatim,
    section order preserved, checked against ``master_text`` when
    given. When ``master_format`` is a formatted file format a text
    renderer cannot preserve (PDF, DOCX, and kin), the result says so
    and labels the output a fallback; a plain regenerated layout is
    never passed off silently as the master format. Over-length
    against ``master_pages`` (default 2) is flagged, never cut.
    """
    text = _coerce_source(source)
    master_pages = master_pages or 2
    structure = (check_master_structure(master_text, text)
                 if master_text else None)
    fmt_name = str(master_format or "").strip().lower().lstrip(".")
    if fmt_name in _UNPRESERVABLE_MASTER_FORMATS:
        preservation = {
            "master_format": fmt_name, "preserved": False,
            "labelled_fallback": True,
            "detail": f"master format {fmt_name} cannot be preserved "
                      "by a text renderer; keep the user copy as the "
                      "master and treat this render as a labelled "
                      "fallback, never a silent plain regeneration"}
    elif fmt_name:
        preservation = {
            "master_format": fmt_name, "preserved": True,
            "labelled_fallback": False,
            "detail": "master structure rendered with headings "
                      "verbatim and section order preserved"}
    else:
        preservation = {
            "master_format": None, "preserved": None,
            "labelled_fallback": False,
            "detail": "master format not supplied; structure check "
                      "only, no format-preservation claim made"}
    warnings = []
    if structure and not structure["passed"]:
        warnings.append(structure["detail"])
    if preservation["labelled_fallback"]:
        warnings.append(preservation["detail"])
    result = {"formats": {},
              "over_length": check_over_length(
                  text, master_pages=master_pages),
              "master_pages": master_pages,
              "master_bytes": master_bytes,
              "structure_check": structure,
              "format_preservation": preservation,
              "warnings": warnings,
              "template_spec": ATS_TEMPLATE_SPEC,
              "tools": available_tools()}
    if result["over_length"]["over_length"]:
        warnings.append(result["over_length"]["detail"])
    for fmt in formats:
        if fmt not in RENDERERS:
            result["formats"][fmt] = {"status": "unknown_format"}
            continue
        content = RENDERERS[fmt](source)
        entry = {"status": "ok", "content": content,
                 "words": word_count(text),
                 "labelled_fallback":
                     preservation["labelled_fallback"]}
        if out_dir:
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            path = Path(out_dir) / f"resume.{_EXT[fmt]}"
            path.write_text(content, encoding="utf-8")
            entry["path"] = str(path)
            if make_pdf and fmt in ("latex", "typst"):
                entry["pdf"] = _try_pdf(fmt, path, out_dir)
        result["formats"][fmt] = entry
    result["fallback_ready"] = all(
        result["formats"].get(f, {}).get("status") == "ok"
        for f in ("text", "html") if f in formats)
    return result


# --------------------------------------------------------------------------
# PDF text extraction + parse test + bad-PDF rejection
# --------------------------------------------------------------------------

def extract_pdf_text(path):
    """pdftotext when installed; else a stdlib stream extractor.

    The fallback reads FlateDecode content streams and Tj/TJ strings.
    It is a verification aid, not a full PDF parser; encrypted or
    object-stream PDFs yield little text and are then rejected by
    verify_pdf rather than trusted.
    """
    tool = shutil.which("pdftotext")
    if tool:
        try:
            proc = subprocess.run([tool, "-layout", str(path), "-"],
                                  capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=60)
            if proc.returncode == 0 and proc.stdout.strip():
                return {"text": proc.stdout, "method": "pdftotext"}
        except (OSError, subprocess.TimeoutExpired):
            pass
    data = Path(path).read_bytes()
    chunks = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", data, re.S):
        raw = m.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        for s in re.findall(rb"\((?:\\.|[^()\\])*\)\s*Tj", raw):
            chunks.append(s[1:s.rfind(b")")])
        for arr in re.findall(rb"\[(.*?)\]\s*TJ", raw, re.S):
            for s in re.findall(rb"\((?:\\.|[^()\\])*\)", arr):
                chunks.append(s[1:-1])
        if b"BT" in raw:
            chunks.append(b"\n")
    text = b" ".join(chunks).decode("latin-1", "replace")
    text = text.replace("\\(", "(").replace("\\)", ")") \
               .replace("\\\\", "\\")
    return {"text": text, "method": "stdlib_fallback"}


def pdf_page_count(path):
    data = Path(path).read_bytes()
    count = len(re.findall(rb"/Type\s*/Page(?![s\w])", data))
    if count:
        return count
    m = re.search(rb"/Count\s+(\d+)", data)
    return int(m.group(1)) if m else None


def parse_test(text, expected=None):
    """Simulate an ATS parse of extracted text.

    Checks a text layer exists, contact details and standard sections
    survive, expected lines are present, and garbling is low.
    """
    expected = expected or {}
    text = text or ""
    found = []
    if word_count(text) < 40:
        found.append(issue("parse_thin_text",
                           f"only {word_count(text)} words extracted; "
                           "missing text layer?", severity="error"))
    if not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text):
        found.append(issue("parse_no_email",
                           "no email address survives extraction",
                           severity="error"))
    low = text.lower()
    sections = [h for h in _HEADINGS if h in low]
    if len(sections) < 2:
        found.append(issue("parse_sections",
                           f"standard sections found: {sections or 'none'}",
                           severity="error"))
    garbled = sum(1 for c in text if c == "�" or (ord(c) < 32
                                                   and c not in "\n\t\f"))
    if text and garbled / len(text) > 0.01:
        found.append(issue("parse_garbled",
                           f"{garbled} garbled characters", severity="error"))
    if "ﬁ" in text or "ﬂ" in text:
        found.append(issue("parse_ligatures",
                           "ligature characters may break keyword match"))
    for label, needle in (expected or {}).items():
        if needle and normalise(str(needle)) not in normalise(text):
            found.append(issue("parse_missing_expected",
                               f"{label} '{needle}' not in extracted text",
                               severity="error"))
    return {"passed": not any(i["severity"] == "error" for i in found),
            "issues": found, "words": word_count(text),
            "sections_found": sorted(sections)}


def verify_rendered_text(source_text, extracted_text):
    """Assertion set: every master line survives rendering.

    Headings and short lines included, verbatim-normalised; longer
    lines at 98 percent content-token survival with numbers and
    contact tokens exact. A renamed heading is a missing line.
    """
    missing = lines_missing(source_text, extracted_text)
    structure = check_master_structure(source_text, extracted_text)
    return {"passed": not missing and structure["passed"],
            "missing_lines": missing,
            "missing_headings": structure["missing_headings"],
            "structure_check": structure,
            "assertions": [
                "every master line present in extracted text, "
                "headings and short lines included",
                "master headings verbatim, section order preserved",
                "no content cut by rendering (add-only)"]}


def verify_pdf(path, expected=None, max_pages=2, min_bytes=1000,
               master_pages=None, master_bytes=None, master_text=None,
               master_headings_list=None):
    """Bad-PDF rejection rules. A rejected PDF falls back to HTML/text.

    Page limit is the master page count when known, else
    ``max_pages`` (default 2). Over-length is flagged for the user,
    never cut to fit. Master headings must survive verbatim in the
    extracted text. A plain tiny regenerated PDF, byte size collapsed
    under a quarter of the master with master headings missing,
    hard-fails.
    """
    path = Path(path)
    limit = master_pages or max_pages
    reasons, warnings = [], []
    if not path.exists():
        return {"accepted": False, "reasons": ["file does not exist"],
                "warnings": [], "fallback": "html/text"}
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        reasons.append("missing %PDF header")
    if len(data) < min_bytes:
        reasons.append(f"file too small ({len(data)} bytes)")
    if b"/Encrypt" in data:
        reasons.append("encrypted PDF; parsers may not read it")
    pages = pdf_page_count(path)
    over_length = bool(pages is not None and pages > limit)
    if over_length:
        warnings.append(
            f"{pages} pages against a {limit}-page master; flagged "
            "for the user, never cut to fit")
        reasons.append(warnings[-1])
    extracted = extract_pdf_text(path) if data.startswith(b"%PDF-") \
        else {"text": "", "method": "none"}
    parsed = parse_test(extracted["text"], expected=expected)
    for i in parsed["issues"]:
        if i["severity"] == "error":
            reasons.append(i["detail"])
    headings = list(master_headings_list or [])
    if master_text:
        headings = master_headings(master_text)
    extracted_norm = normalise_line(extracted["text"])
    missing_headings = [
        h for h in headings
        if f" {normalise_line(h)} " not in f" {extracted_norm} "]
    if missing_headings:
        reasons.append("master headings missing or renamed in "
                       "rendered PDF: " + ", ".join(missing_headings))
    byte_ratio = None
    plain_regenerated = False
    if master_bytes:
        byte_ratio = round(len(data) / master_bytes, 4)
        if byte_ratio < 0.25:
            warnings.append(
                f"rendered PDF is {len(data)} bytes against a "
                f"{master_bytes}-byte master (ratio {byte_ratio}); "
                "check the master format was preserved")
            plain_regenerated = bool(missing_headings)
            if plain_regenerated:
                reasons.append(
                    "plain regenerated PDF: byte size collapsed "
                    f"against the master (ratio {byte_ratio}) and "
                    "master headings are missing: "
                    + ", ".join(missing_headings))
    return {"accepted": not reasons, "reasons": reasons,
            "warnings": warnings, "over_length": over_length,
            "pages": pages, "master_pages": limit,
            "bytes": len(data), "master_bytes": master_bytes,
            "byte_ratio": byte_ratio,
            "plain_regenerated": plain_regenerated,
            "missing_headings": missing_headings,
            "extraction_method": extracted["method"],
            "parse_test": parsed,
            "fallback": None if not reasons else "html/text"}
