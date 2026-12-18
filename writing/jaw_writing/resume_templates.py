"""Starter resume templates for new users only (row 37).

Two original LaTeX layouts, classic and modern: name first as
plain text, contact details as plain
text with no icons, one column, standard headings, glyphtounicode on
so the PDF text layer stays readable by ATS parsers. No third-party
template code is copied.

Scope rule, hard: these templates exist for a new user who has no
master resume yet. A user with a master keeps the master design.
Asking for a template while a master exists refuses with the reason,
so this can never quietly redesign an established packet.
"""
from __future__ import annotations

TEMPLATES = ("classic-style", "modern-style")
#: Older names still accepted so saved configs keep working.
TEMPLATE_ALIASES = {"jakes-style": "classic-style",
                    "moderncv-style": "modern-style"}


def _canonical_template(template):
    name = TEMPLATE_ALIASES.get(template, template)
    if name not in TEMPLATES:
        raise ValueError(f"unknown template '{template}'; choose one "
                         "of " + ", ".join(TEMPLATES))
    return name


class MasterDesignKept(Exception):
    """Raised when a template is asked for but a master exists."""


_ESCAPES = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%",
            "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{",
            "}": r"\}", "~": r"\textasciitilde{}",
            "^": r"\textasciicircum{}"}


def _esc(text):
    return "".join(_ESCAPES.get(ch, ch) for ch in str(text or ""))


def _check_scope(has_master):
    if has_master:
        raise MasterDesignKept(
            "a master resume exists, so the master design is kept; "
            "starter templates are for new users with no master yet")


def _sections(profile):
    sections = []
    for section in profile.get("sections") or []:
        heading = str(section.get("heading") or "").strip()
        lines = [str(line).strip() for line in
                 section.get("lines") or [] if str(line).strip()]
        if heading and lines:
            sections.append((heading, lines))
    return sections


def render_template_text(profile, *, template="classic-style",
                         has_master=False):
    """Plain-text twin. Name first, contact second, sections in order."""
    _check_scope(has_master)
    template = _canonical_template(template)
    name = str(profile.get("name") or "").strip()
    if not name:
        raise ValueError("a starter resume needs the user's name first")
    contact = profile.get("contact") or {}
    bits = [str(contact[k]).strip() for k in
            ("email", "phone", "location", "url") if contact.get(k)]
    lines = [name]
    if bits:
        lines.append(" | ".join(bits))
    for heading, body in _sections(profile):
        lines += ["", heading]
        lines += [line if line.startswith("- ") else f"- {line}"
                  for line in body]
    return "\n".join(lines) + "\n"


def render_template_latex(profile, *, template="classic-style",
                          has_master=False):
    """LaTeX source for the chosen starter layout."""
    template = _canonical_template(template)
    text = render_template_text(profile, template=template,
                                has_master=has_master)
    name = str(profile.get("name") or "").strip()
    contact = profile.get("contact") or {}
    bits = [str(contact[k]).strip() for k in
            ("email", "phone", "location", "url") if contact.get(k)]
    if template == "classic-style":
        head = [
            r"\documentclass[letterpaper,11pt]{article}",
            r"\usepackage[margin=0.6in]{geometry}",
            r"\usepackage[hidelinks]{hyperref}",
            r"\input{glyphtounicode}",
            r"\pdfgentounicode=1",
            r"\pagestyle{empty}",
            r"\setlength{\parindent}{0pt}",
            r"\begin{document}",
            r"\begin{center}",
            r"{\Large\bfseries " + _esc(name) + r"}\\",
            _esc(" | ".join(bits)),
            r"\end{center}",
        ]
        section = lambda h: (r"\vspace{6pt}{\large\bfseries "
                             + _esc(h) + r"}\hrule\vspace{4pt}")
    else:
        head = [
            r"\documentclass[11pt,a4paper]{article}",
            r"\usepackage[margin=0.7in]{geometry}",
            r"\usepackage[hidelinks]{hyperref}",
            r"\usepackage{xcolor}",
            r"\input{glyphtounicode}",
            r"\pdfgentounicode=1",
            r"\pagestyle{empty}",
            r"\setlength{\parindent}{0pt}",
            r"\begin{document}",
            r"{\LARGE\bfseries " + _esc(name) + r"}\par",
            r"{\color{gray}" + _esc(" | ".join(bits)) + r"}\par",
            r"\vspace{4pt}\hrule\vspace{8pt}",
        ]
        section = lambda h: (r"\vspace{8pt}{\color{gray}\large\bfseries "
                             + _esc(h.upper()) + r"}\par\vspace{3pt}")
    body = []
    for heading, lines in _sections(profile):
        body.append(section(heading))
        body.append(r"\begin{itemize}")
        body += [r"\item " + _esc(line[2:] if line.startswith("- ")
                                  else line) for line in lines]
        body.append(r"\end{itemize}")
    return {"template": template, "latex": "\n".join(
        head + body + [r"\end{document}"]) + "\n", "text": text}


def ats_template_checks(profile, *, template="classic-style",
                        has_master=False):
    """The checks a starter packet must pass before it can ship."""
    rendered = render_template_latex(profile, template=template,
                                     has_master=has_master)
    text, latex = rendered["text"], rendered["latex"]
    name = str(profile.get("name") or "").strip()
    checks = {
        "name_first": text.splitlines()[0].strip() == name,
        "no_icon_glyphs": not any(ord(ch) > 0x2500 for ch in text),
        "glyphtounicode_on": "glyphtounicode" in latex
        and "pdfgentounicode=1" in latex,
        "headings_present": all(
            heading in text for heading, _ in _sections(profile)),
        "single_column": "multicol" not in latex
        and "tabular" not in latex,
    }
    return {"template": template, "passed": all(checks.values()),
            "checks": checks}


def compile_template(profile, out_dir, *, template="classic-style",
                     has_master=False, compiler=None, timeout=60):
    """Write the starter template and compile it when a TeX tool exists.

    Rows 37 and 38. The LaTeX source and its plain-text twin always
    land in ``out_dir``. PDF compilation uses the user's own
    pdflatex or tectonic when installed, or an injected ``compiler``
    callable (fixture proof in tests, labelled as such by the
    caller). With no compiler the result says ``renderer_missing``
    and the text twin stands as the labelled fallback; a missing
    TeX install never blocks a new user and never fakes a PDF.
    """
    import shutil
    import subprocess
    from pathlib import Path

    rendered = render_template_latex(
        profile, template=template, has_master=has_master)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    tex_path = out / "resume.tex"
    text_path = out / "resume.txt"
    tex_path.write_text(rendered["latex"], encoding="utf-8")
    text_path.write_text(rendered["text"], encoding="utf-8")
    result = {"template": rendered["template"],
              "tex": str(tex_path), "text": str(text_path),
              "checks": ats_template_checks(
                  profile, template=template,
                  has_master=has_master)}
    pdf_path = out / "resume.pdf"
    if compiler is not None:
        outcome = compiler(str(tex_path), str(out))
        result["pdf"] = outcome if isinstance(outcome, dict) else {
            "status": "ok" if pdf_path.exists() else "failed",
            "pdf": str(pdf_path) if pdf_path.exists() else None}
        return result
    tool = shutil.which("pdflatex") or shutil.which("tectonic")
    if not tool:
        result["pdf"] = {
            "status": "renderer_missing",
            "detail": "no pdflatex/tectonic installed; LaTeX source "
                      "and plain-text fallback stand, labelled"}
        return result
    if tool.endswith("tectonic"):
        cmd = [tool, "--outdir", str(out), str(tex_path)]
    else:
        cmd = [tool, "-interaction=nonstopmode", "-halt-on-error",
               "-output-directory", str(out), str(tex_path)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        result["pdf"] = {"status": "failed", "detail": str(exc)[:300]}
        return result
    if proc.returncode == 0 and pdf_path.exists():
        result["pdf"] = {"status": "ok", "pdf": str(pdf_path),
                         "compiler": tool}
    else:
        result["pdf"] = {"status": "failed",
                         "detail": (proc.stdout + proc.stderr)[-500:]}
    return result
