"""Starter resume templates for new users only (row 37).

Two original LaTeX layouts in the spirit of the Jake's Resume and
moderncv styles: name first as plain text, contact details as plain
text with no icons, one column, standard headings, glyphtounicode on
so the PDF text layer stays readable by ATS parsers. No third-party
template code is copied.

Scope rule, hard: these templates exist for a new user who has no
master resume yet. A user with a master keeps the master design.
Asking for a template while a master exists refuses with the reason,
so this can never quietly redesign an established packet.
"""
from __future__ import annotations

TEMPLATES = ("jakes-style", "moderncv-style")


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


def render_template_text(profile, *, template="jakes-style",
                         has_master=False):
    """Plain-text twin. Name first, contact second, sections in order."""
    _check_scope(has_master)
    if template not in TEMPLATES:
        raise ValueError(f"unknown template '{template}'; choose one "
                         "of " + ", ".join(TEMPLATES))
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


def render_template_latex(profile, *, template="jakes-style",
                          has_master=False):
    """LaTeX source for the chosen starter layout."""
    text = render_template_text(profile, template=template,
                                has_master=has_master)
    name = str(profile.get("name") or "").strip()
    contact = profile.get("contact") or {}
    bits = [str(contact[k]).strip() for k in
            ("email", "phone", "location", "url") if contact.get(k)]
    if template == "jakes-style":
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


def ats_template_checks(profile, *, template="jakes-style",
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
