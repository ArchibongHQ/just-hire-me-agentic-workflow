"""Phase 2 artifact suite logic (v0.9.0, PRD P2, FR-6 and FR-7).

Six artifacts, no X DM: tailored resume PDF (the existing DOCX
flow, by reference to the packet file), full CV PDF (by reference
to the master PDF twin), cover letter, cold email, LinkedIn note
(draft only, never sent in LinkedIn), founder three-liner.

Rules only: no model, no network, no spend. Text artifacts are
built only from reviewed proof-ledger claims; unreviewed claims
never appear. Every artifact runs the mandatory humanizer plus
unslop pass with the user voice sample honoured, and the banned
dash count ends at zero. PDF artifacts never re-render a master
from text: they reference the stored file and keep its hash
lineage, and a missing PDF is a permanent failure record, never
a ready artifact.

Keyword coverage is per artifact: matched, missing, and injected
(keywords present in the artifact but absent from the source
text, with the section and line they landed in). Missing
keywords are listed, never claimed.

The checklist extension folds four subchecks into the existing
16 items (presence, banned phrase, removed-content proof,
evidence citations). The count stays 16 and nothing is waived.
The interlock rail names a single next blocker, in kind order.

Standard library only. No secrets, no guessing.
"""

from __future__ import annotations

import hashlib
import re

ARTIFACT_KINDS = (
    "tailored_resume_pdf",
    "full_cv_pdf",
    "cover_letter",
    "cold_email",
    "linkedin_note",
    "founder_three_liner",
)
ARTIFACT_LABELS = {
    "tailored_resume_pdf": "Tailored resume PDF",
    "full_cv_pdf": "Full CV PDF",
    "cover_letter": "Cover letter",
    "cold_email": "Cold email",
    "linkedin_note": "LinkedIn note",
    "founder_three_liner": "Founder three-liner",
}
# Artifacts a submission itself needs. The other three are
# outreach drafts the user sends by hand; the interlock still
# tracks them, and a started suite must complete all six before
# the checklist extension passes.
SUBMISSION_KINDS = ("tailored_resume_pdf", "cover_letter")
OUTREACH_KINDS = ("cold_email", "linkedin_note",
                  "founder_three_liner")
MODEL_OR_RULES = "rules_only_no_model_v1"
BANNED_DASH = chr(0x2014)

_TRANSIENT_HINTS = (
    "timeout", "timed out", "rate limit", "rate_limit", "429",
    "502", "503", "504", "connection", "temporarily", "try again",
    "database is locked", "locked", "overloaded", "unavailable",
    "network", "eof occurred", "broken pipe",
)


class ArtifactFailure(Exception):
    """One generation failure, classified transient or permanent."""

    def __init__(self, reason, failure_class=None):
        self.reason = str(reason)
        self.failure_class = failure_class or classify_failure(
            self.reason)
        super().__init__(self.reason)


def classify_failure(reason) -> str:
    """Transient means a retry may work. Permanent means fix the
    input first: missing file, no reviewed claims, banned phrase,
    unknown kind. Unknown reasons are permanent, fail closed."""
    text = str(reason or "").lower()
    if any(hint in text for hint in _TRANSIENT_HINTS):
        return "transient"
    return "permanent"


def _phrase_present(text, phrase) -> bool:
    pattern = (r"(?<![a-z0-9])" + re.escape(str(phrase).lower())
               + r"(?![a-z0-9])")
    return bool(re.search(pattern, str(text or "").lower()))


def banned_phrases_found(text, phrases) -> list:
    return sorted({str(p) for p in phrases or []
                   if _phrase_present(text, p)})


def _section_of(lines, index, default="body"):
    """Nearest heading above a line: a short line ending in a
    colon, or a short title-case line with no sentence end."""
    for pos in range(index - 1, -1, -1):
        line = lines[pos].strip()
        if not line:
            continue
        if line.endswith(":") and len(line) <= 60:
            return line.rstrip(":")
        words = line.split()
        if (len(words) <= 5 and not line.endswith((".", ",", ";"))
                and line[:1].isupper()
                and sum(1 for w in words if w[:1].isupper())
                >= max(1, len(words) - 1)):
            return line
        # First substantive line above is not a heading; keep
        # looking only through blank lines, else body.
        if len(words) > 5 or line.endswith("."):
            return default
    return default


def keyword_coverage(text, keywords, source_text="",
                     section_label="body") -> dict:
    """Matched, missing, injected-into section and line.

    Injected means the keyword is in the artifact but not in the
    source text (master plus reviewed claims), so a reader can
    see exactly where an unsupported keyword landed."""
    text = str(text or "")
    lines = text.splitlines()
    matched, missing, injected = [], [], []
    seen = set()
    for keyword in keywords or []:
        keyword = str(keyword).strip()
        if not keyword or keyword.lower() in seen:
            continue
        seen.add(keyword.lower())
        if not _phrase_present(text, keyword):
            missing.append(keyword)
            continue
        matched.append(keyword)
        if not _phrase_present(source_text, keyword):
            line_no = 1
            for index, line in enumerate(lines):
                if _phrase_present(line, keyword):
                    line_no = index + 1
                    section = _section_of(lines, index,
                                          section_label)
                    break
            else:
                section = section_label
            injected.append({"keyword": keyword,
                             "section": section,
                             "line": line_no})
    total = len(matched) + len(missing)
    return {
        "matched": matched,
        "missing": missing,
        "injected": injected,
        "target_count": total,
        "coverage_percent": (round(100 * len(matched) / total)
                             if total else 100),
    }


def _reviewed_claims(claims):
    return [c for c in claims or []
            if c.get("reviewed") and str(c.get("text") or "").strip()]


def _rank_claims(claims, keywords, job):
    """Reviewed claims ranked by keyword and title overlap.

    Deterministic: score first, claim id breaks ties."""
    title_words = {w for w in re.findall(
        r"[a-z0-9]+", str(job.get("title") or "").lower())
        if len(w) > 2}

    def score(claim):
        text = str(claim.get("text") or "")
        hits = sum(1 for kw in keywords or []
                   if _phrase_present(text, kw))
        words = {w for w in re.findall(r"[a-z0-9]+", text.lower())}
        return (hits * 3 + len(words & title_words)
                + (1 if re.search(r"\d", text) else 0))

    return sorted(claims,
                  key=lambda c: (-score(c), int(c.get("id") or 0)))


def _sentence(text):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _writing(text, writing_pass, voice_sample, master_text):
    """Mandatory humanizer plus unslop. Fail closed if absent."""
    if writing_pass is None:
        raise ArtifactFailure(
            "writing pass unavailable; failing closed, no artifact",
            "permanent")
    try:
        result = writing_pass(
            text, kind="prose", master=master_text or None,
            voice_sample=voice_sample or None)
    except Exception as exc:  # noqa: BLE001 - classified, recorded
        raise ArtifactFailure(
            f"writing pass failed: {exc}",
            classify_failure(str(exc))) from exc
    cleaned = str(result.get("text") or "")
    if BANNED_DASH in cleaned or chr(0x2013) in cleaned:
        raise ArtifactFailure(
            "banned dash remains after the writing pass",
            "permanent")
    report = {
        "humanizer_plus_unslop": "ran",
        "voice_sample_used": bool(voice_sample),
        "banned_dash_count": cleaned.count(BANNED_DASH),
        "humanizer_tells_fixed": len(
            (result.get("humanizer") or {}).get("tells_fixed")
            or []),
        "unslop_tells_fixed": len(
            (result.get("unslop") or {}).get("tells_fixed") or []),
    }
    return cleaned, report


def _check_banned(text, banned_phrases, kind):
    found = banned_phrases_found(text, banned_phrases)
    if found:
        raise ArtifactFailure(
            f"banned phrase remains in {kind}: "
            + ", ".join(found), "permanent")


def generate_artifact(kind, job=None, packet=None, profile=None,
                      claims=None, master_text="",
                      packet_file=None, master_files=None,
                      keywords=None, banned_phrases=None,
                      writing_pass=None, voice_sample=None) -> dict:
    """Build one ready artifact row, or raise ArtifactFailure.

    The caller records failures; a failure never becomes ready.
    PDF kinds reference stored files and keep hash lineage."""
    kind = str(kind or "").strip()
    if kind not in ARTIFACT_KINDS:
        raise ArtifactFailure(
            f"unknown artifact kind: {kind or 'missing'}. "
            "Six kinds only, no X DM.", "permanent")
    job = job or {}
    packet = packet or {}
    profile = profile or {}
    reviewed = _reviewed_claims(claims)
    if keywords is None:
        keywords = list(packet.get("keywords_matched") or []) \
            + list(packet.get("keywords_missing") or [])
    keywords = [str(k) for k in keywords or [] if str(k).strip()]
    source_text = "\n".join(
        [str(master_text or "")]
        + [str(c["text"]) for c in reviewed])
    company = str(job.get("company") or "your company")
    title = str(job.get("title") or "this role")
    name = str(profile.get("name")
               or profile.get("full_name") or "").strip()
    ranked = _rank_claims(reviewed, keywords, job)

    draft_only = False
    filename = None
    fmt = "txt"
    sha256 = None
    master_sha256 = None
    source_ref = None
    input_claim_ids = []

    if kind == "tailored_resume_pdf":
        meta = packet_file or packet.get("packet_file") or {}
        if not meta or not meta.get("sha256"):
            raise ArtifactFailure(
                "no packet CV file held; tailored resume PDF "
                "cannot be built by reference. Prepare the packet "
                "from a master file first.", "permanent")
        if str(meta.get("format") or "").lower() != "pdf":
            raise ArtifactFailure(
                "packet CV file is "
                f"{meta.get('format') or 'unknown'}, not PDF; "
                "convert through the DOCX flow or accept PDF on "
                "the form. Nothing is re-rendered from text.",
                "permanent")
        raw_text = str(packet.get("tailored_resume") or "")
        filename = meta.get("filename")
        fmt = "pdf"
        sha256 = meta["sha256"]
        master_sha256 = meta.get("master_sha256")
        source_ref = f"packet_files:{packet.get('id')}"
        # The file is the artifact. The writing pass verifies the
        # text layer; it never rewrites the stored file.
        _cleaned, writing = _writing(
            raw_text, writing_pass, voice_sample, master_text)
        content_text = raw_text
    elif kind == "full_cv_pdf":
        meta = (master_files or {}).get("pdf") or {}
        if not meta or not meta.get("sha256"):
            raise ArtifactFailure(
                "no master PDF twin held; full CV PDF needs the "
                "PDF twin. Upload it, or convert the DOCX twin "
                "outside the packet flow.", "permanent")
        raw_text = str(master_text or "")
        filename = meta.get("filename")
        fmt = "pdf"
        sha256 = meta["sha256"]
        master_sha256 = meta["sha256"]
        source_ref = "master_files:pdf"
        _cleaned, writing = _writing(
            raw_text, writing_pass, voice_sample, master_text)
        content_text = raw_text
    elif kind == "cover_letter":
        raw_text = str(packet.get("cover_letter") or "").strip()
        if not raw_text:
            raise ArtifactFailure(
                "no cover letter on the packet; prepare the "
                "packet first.", "permanent")
        filename = "cover-letter.txt"
        source_ref = f"packets:{packet.get('id')}"
        _cleaned, writing = _writing(
            raw_text, writing_pass, voice_sample, master_text)
        content_text = raw_text
    else:
        if not ranked:
            raise ArtifactFailure(
                "no reviewed claims held; outreach artifacts are "
                "built only from reviewed claims. Review claims "
                "in the proof ledger first.", "permanent")
        picked = ranked[:2]
        input_claim_ids = sorted(
            int(c["id"]) for c in picked
            if c.get("id") is not None)
        first = _sentence(picked[0]["text"])
        second = _sentence(picked[1]["text"]) \
            if len(picked) > 1 else ""
        signoff = f"\n\n{name}" if name else ""
        if kind == "cold_email":
            filename = "cold-email.txt"
            body = (
                f"Subject: {title} at {company}\n\n"
                f"Hello,\n\n"
                f"I am writing about the {title} role at "
                f"{company}. {first}"
                + (f" {second}" if second else "")
                + "\n\nMy tailored resume and cover letter are "
                  "ready to share. Would a short call this week "
                  "work?"
                + signoff)
            content_text, writing = _writing(
                body, writing_pass, voice_sample, master_text)
        elif kind == "linkedin_note":
            draft_only = True
            filename = "linkedin-note.txt"
            body = (
                "Draft only. Copy and send this yourself; it is "
                "never sent in LinkedIn.\n\n"
                f"Hello, I saw the {title} role at {company}. "
                f"{first}"
                + (f" {second}" if second else "")
                + " I would value a short chat about the role."
                + signoff)
            content_text, writing = _writing(
                body, writing_pass, voice_sample, master_text)
            if "never sent in LinkedIn" not in content_text:
                content_text = (
                    "Draft only. Never sent in LinkedIn.\n\n"
                    + content_text)
                draft_only = True
        else:  # founder_three_liner
            filename = "founder-three-liner.txt"
            lines = [
                f"I am applying for {title} at {company}. {first}",
                second or "My proof ledger holds the evidence "
                          "behind every claim I make.",
                "Happy to share my tailored resume, cover letter "
                "and the evidence map on request.",
            ]
            cleaned_lines = []
            writing = None
            for line in lines:
                cleaned, report = _writing(
                    line, writing_pass, voice_sample, master_text)
                cleaned_lines.append(
                    re.sub(r"\s+", " ", cleaned).strip())
                if writing is None:
                    writing = report
                else:
                    writing["humanizer_tells_fixed"] += \
                        report["humanizer_tells_fixed"]
                    writing["unslop_tells_fixed"] += \
                        report["unslop_tells_fixed"]
            content_text = "\n".join(cleaned_lines)

    _check_banned(content_text, banned_phrases, kind)
    if sha256 is None:
        sha256 = hashlib.sha256(
            content_text.encode("utf-8")).hexdigest()
    coverage = keyword_coverage(
        content_text, keywords, source_text=source_text,
        section_label=ARTIFACT_LABELS[kind])
    return {
        "kind": kind,
        "label": ARTIFACT_LABELS[kind],
        "status": "ready",
        "content_text": content_text,
        "filename": filename,
        "format": fmt,
        "sha256": sha256,
        "master_sha256": master_sha256,
        "source_ref": source_ref,
        "model_or_rules": MODEL_OR_RULES,
        "input_claim_ids": input_claim_ids,
        "coverage": coverage,
        "writing": writing,
        "draft_only": draft_only,
        "failure_class": None,
        "failure_reason": None,
    }


def latest_by_kind(rows) -> dict:
    """Latest version per kind from artifact rows."""
    latest = {}
    for row in rows or []:
        kind = row.get("kind")
        if kind not in ARTIFACT_KINDS:
            continue
        current = latest.get(kind)
        if current is None or int(row.get("version") or 0) \
                >= int(current.get("version") or 0):
            latest[kind] = row
    return latest


def interlock(rows) -> dict:
    """The interlock rail: one next blocker, in kind order."""
    latest = latest_by_kind(rows)
    ready = [kind for kind in ARTIFACT_KINDS
             if (latest.get(kind) or {}).get("status") == "ready"]
    blocker = None
    for kind in ARTIFACT_KINDS:
        row = latest.get(kind)
        if row is not None and row.get("status") == "ready":
            continue
        if row is not None and row.get("status") == "failed":
            blocker = {
                "kind": kind,
                "label": ARTIFACT_LABELS[kind],
                "state": "failed",
                "failure_class": row.get("failure_class"),
                "reason": row.get("failure_reason") or "",
                "next_action": (
                    "Retry generation; the failure was transient."
                    if row.get("failure_class") == "transient"
                    else "Fix the input named in the reason, then "
                         "regenerate."),
            }
        else:
            blocker = {
                "kind": kind,
                "label": ARTIFACT_LABELS[kind],
                "state": "missing",
                "failure_class": None,
                "reason": "not generated yet",
                "next_action": f"Generate the "
                               f"{ARTIFACT_LABELS[kind]} artifact.",
            }
        break
    return {
        "complete": blocker is None,
        "ready_count": len(ready),
        "total": len(ARTIFACT_KINDS),
        "ready_kinds": ready,
        "next_blocker": blocker,
        "note": "One blocker at a time, in kind order. "
                "LinkedIn note is draft only.",
    }


def checklist_extension(rows, packet=None, banned_phrases=None) -> dict:
    """Four subchecks folded into the existing 16 checklist items.

    Presence (item 11, coverage recorded), banned phrase (item 4,
    writing), removed-content proof (item 3, add-only proof),
    evidence citations (item 16, requirement-evidence map).
    A started suite must hold all six ready; a failed artifact
    never counts as present."""
    packet = packet or {}
    latest = latest_by_kind(rows)
    missing = [kind for kind in ARTIFACT_KINDS
               if (latest.get(kind) or {}).get("status") != "ready"]
    presence = {
        "name": "artifact_presence",
        "checklist_item": 11,
        "passed": not missing,
        "detail": ("all six artifacts ready"
                   if not missing else
                   "artifacts not ready: " + ", ".join(missing)),
    }
    banned_found = {}
    for kind, row in latest.items():
        if row.get("status") != "ready":
            continue
        found = banned_phrases_found(
            row.get("content_text") or "", banned_phrases)
        dash = (row.get("content_text") or "").count(BANNED_DASH)
        if found or dash:
            banned_found[kind] = found + (
                ["banned dash"] if dash else [])
    banned = {
        "name": "artifact_banned_phrase",
        "checklist_item": 4,
        "passed": not banned_found,
        "detail": ("no banned phrase or banned dash in any "
                   "ready artifact" if not banned_found else
                   "banned content in artifacts: "
                   + "; ".join(f"{k}: {', '.join(v)}"
                               for k, v in banned_found.items())),
    }
    removed = packet.get("diff_removed")
    if removed is None:
        diff = packet.get("diff_proof") or {}
        removed = diff.get("removed") if isinstance(diff, dict) \
            else None
    removed = list(removed or [])
    removed_check = {
        "name": "artifact_removed_content_proof",
        "checklist_item": 3,
        "passed": not removed,
        "detail": ("Removed from master: nothing"
                   if not removed else
                   "removed from master: "
                   + ", ".join(str(r) for r in removed[:5])),
    }
    uncited = []
    for kind in OUTREACH_KINDS:
        row = latest.get(kind)
        if row is not None and row.get("status") == "ready" \
                and not row.get("input_claim_ids"):
            uncited.append(kind)
    evidence_map = packet.get("requirement_evidence_map") \
        or packet.get("evidence_map") or []
    citations_ok = not uncited and bool(evidence_map)
    citations = {
        "name": "artifact_evidence_citations",
        "checklist_item": 16,
        "passed": citations_ok,
        "detail": (
            "outreach artifacts cite reviewed claims and the "
            "requirement-evidence map is present"
            if citations_ok else
            "; ".join(filter(None, [
                ("uncited outreach artifacts: "
                 + ", ".join(uncited)) if uncited else "",
                "requirement-evidence map missing"
                if not evidence_map else ""]))),
    }
    subchecks = [presence, banned, removed_check, citations]
    return {
        "passed": all(check["passed"] for check in subchecks),
        "subchecks": subchecks,
        "interlock": interlock(rows),
        "note": "Extension only: these subchecks fold into "
                "items 3, 4, 11 and 16. The checklist stays at "
                "16 items and nothing is waived.",
    }
