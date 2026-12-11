"""CV import report and build-from-fields.

Import produces a report and an immutable master candidate. It never
rewrites, trims, or embellishes the supplied CV: gaps become questions
for the user (add-only rule starts at import).
"""
from __future__ import annotations

import re

from ._common import word_count
from .packet import audit_metrics, check_first_15_seconds, master_fingerprint
from .rendering import parse_test

_SECTION_ALIASES = {
    "summary": ("summary", "profile", "about", "objective"),
    "experience": ("experience", "work history", "employment",
                   "professional experience"),
    "skills": ("skills", "technical skills", "core skills"),
    "education": ("education", "qualifications"),
    "projects": ("projects", "selected projects", "portfolio"),
}
_DATE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+"
    r"\d{4}\b|\b(?:19|20)\d{2}\s*[-\u2013]\s*(?:(?:19|20)\d{2}|present|current)\b",
    re.I)


def detect_sections(text):
    low_lines = [ln.strip().rstrip(":").lower()
                 for ln in (text or "").splitlines() if ln.strip()]
    found = {}
    for canonical, aliases in _SECTION_ALIASES.items():
        found[canonical] = any(ln in aliases for ln in low_lines)
    return found


def import_cv_report(text, source_name="pasted text", profile=None):
    """Report on a pasted/extracted CV before it becomes the master."""
    text = text or ""
    sections = detect_sections(text)
    missing = [name for name, present in sections.items()
               if not present and name in ("experience", "skills",
                                           "education")]
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    phone = re.search(r"\+?\d[\d\s()-]{7,}\d", text)
    dates = _DATE.findall(text)
    metrics = audit_metrics(text)
    questions = [q["question"] for q in metrics["questions_for_user"]]
    if not email:
        questions.append("No email address found. Which email should "
                         "applications use?")
    if missing:
        questions.append("Sections not detected: "
                         + ", ".join(missing)
                         + ". Add them, or confirm the CV has none.")
    parsed = parse_test(text)
    return {
        "source": source_name,
        "master_candidate": text,          # verbatim; never edited here
        "fingerprint": master_fingerprint(text),
        "words": word_count(text),
        "sections": sections,
        "missing_sections": missing,
        "contact": {"email": email.group(0) if email else None,
                    "phone_present": bool(phone)},
        "date_ranges_found": len(dates),
        "parse_test": parsed,
        "first_15_seconds": check_first_15_seconds(text, profile=profile),
        "metrics_audit": metrics,
        "questions_for_user": questions,
        "ready_to_be_master": bool(text.strip()) and bool(email)
        and sections.get("experience", False),
        "rule": "The imported text becomes the immutable master as-is. "
                "Tailoring only adds; gaps are questions, never edits.",
    }


def build_cv(fields):
    """Assemble a master CV from user-supplied fields only.

    ``fields``: {name, contact:{email,phone,location,url}, summary,
    experience:[lines], skills:[...], education:[lines],
    projects:[lines]}. Empty fields are omitted and reported; nothing
    is filled in by guesswork. Returns text plus the import report.
    """
    fields = fields or {}
    lines, omitted = [], []
    if fields.get("name"):
        lines.append(str(fields["name"]))
    else:
        omitted.append("name")
    contact = fields.get("contact") or {}
    bits = [str(contact[k]) for k in ("email", "phone", "location", "url")
            if isinstance(contact, dict) and contact.get(k)]
    if bits:
        lines.append(" | ".join(bits))
    else:
        omitted.append("contact")
    for key, heading in (("summary", "Summary"),
                         ("experience", "Experience"),
                         ("skills", "Skills"),
                         ("education", "Education"),
                         ("projects", "Projects")):
        value = fields.get(key)
        if not value:
            omitted.append(key)
            continue
        lines += ["", heading]
        if isinstance(value, (list, tuple)):
            if key == "skills":
                lines.append(", ".join(str(v) for v in value))
            else:
                lines += [str(v) if str(v).startswith(("-", "*"))
                          else f"- {v}" for v in value]
        else:
            lines.append(str(value))
    text = "\n".join(lines).strip() + "\n"
    return {"text": text, "omitted_fields": omitted,
            "report": import_cv_report(text, source_name="built from fields")}
