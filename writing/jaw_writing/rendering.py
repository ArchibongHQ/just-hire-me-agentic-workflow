"""Rendering: LaTeX / Typst / HTML / text, parse test, PDF verification.

External renderers (pdflatex, tectonic, typst, pdftotext) are used only
when installed. HTML and text fallback always work and a missing TeX
install never blocks a packet. Rendering never cuts content: over-length
is flagged by the packet checks, not trimmed here. The template is an
original ATS-safe spec written for this package; no third-party template
code is copied.
"""
from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import zlib
from pathlib import Path

from ._common import issue, normalise, paragraphs, word_count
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
    "languages", "portfolio proof"}


def _sections_from_text(text):
    """Split plain resume text into (heading, lines) preserving order."""
    sections, current = [], ("", [])
    for line in (text or "").splitlines():
        clean = line.strip()
        if clean and clean.rstrip(":").lower() in _HEADINGS \
                and len(clean.split()) <= 3:
            if current[1] or current[0]:
                sections.append(current)
            current = (clean.rstrip(":").title(), [])
        elif clean:
            current[1].append(clean)
    if current[1] or current[0]:
        sections.append(current)
    return sections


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
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"status": "failed", "detail": str(exc)[:300]}
    if proc.returncode == 0 and pdf.exists():
        return {"status": "ok", "pdf": str(pdf)}
    tail = (proc.stdout + proc.stderr)[-500:]
    return {"status": "failed", "detail": tail}


def render_resume(source, out_dir=None, formats=("text", "html", "latex",
                                                 "typst"), make_pdf=True):
    """Render every requested format; HTML/text always succeed.

    Returns per-format {status, content} and, when ``out_dir`` is given,
    writes files and attempts PDFs with installed renderers only.
    """
    text = _coerce_source(source)
    result = {"formats": {}, "over_length": check_over_length(text),
              "template_spec": ATS_TEMPLATE_SPEC,
              "tools": available_tools()}
    for fmt in formats:
        if fmt not in RENDERERS:
            result["formats"][fmt] = {"status": "unknown_format"}
            continue
        content = RENDERERS[fmt](source)
        entry = {"status": "ok", "content": content,
                 "words": word_count(text)}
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
                                  capture_output=True, text=True, timeout=60)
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
    """Assertion set: every substantive source line survives rendering."""
    missing = []
    extracted = normalise(extracted_text)
    for line in (source_text or "").splitlines():
        clean = line.strip(" -*•\t")
        if len(clean) >= 12 and normalise(clean) not in extracted:
            missing.append(clean)
    return {"passed": not missing, "missing_lines": missing,
            "assertions": [
                "every source line >=12 chars present in extracted text",
                "no content cut by rendering (add-only)"]}


def verify_pdf(path, expected=None, max_pages=3, min_bytes=1000):
    """Bad-PDF rejection rules. A rejected PDF falls back to HTML/text."""
    path = Path(path)
    reasons = []
    if not path.exists():
        return {"accepted": False, "reasons": ["file does not exist"],
                "fallback": "html/text"}
    data = path.read_bytes()
    if not data.startswith(b"%PDF-"):
        reasons.append("missing %PDF header")
    if len(data) < min_bytes:
        reasons.append(f"file too small ({len(data)} bytes)")
    if b"/Encrypt" in data:
        reasons.append("encrypted PDF; parsers may not read it")
    pages = pdf_page_count(path)
    if pages is not None and pages > max_pages:
        reasons.append(f"{pages} pages (limit {max_pages}); flag for "
                       "the user, never cut silently")
    extracted = extract_pdf_text(path) if data.startswith(b"%PDF-") \
        else {"text": "", "method": "none"}
    parsed = parse_test(extracted["text"], expected=expected)
    for i in parsed["issues"]:
        if i["severity"] == "error":
            reasons.append(i["detail"])
    return {"accepted": not reasons, "reasons": reasons,
            "pages": pages, "bytes": len(data),
            "extraction_method": extracted["method"],
            "parse_test": parsed,
            "fallback": None if not reasons else "html/text"}
