"""Canonical opportunity model.

One field vocabulary for a job lead, wherever it came from. Source
records use many names for the same thing (``role``, ``job_title``,
``title``); ``normalize_opportunity`` maps aliases onto canonical
fields and keeps everything else under ``extra`` so nothing is lost.

Ambiguity rule: when a record carries two different values for one
canonical field, or a value that cannot be read cleanly, the field is
listed in ``ambiguity_flags`` and the record stays ``needs_review``.
Ambiguous data is never promoted to verified truth by this module;
only a human (or a later, better source record) resolves it.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

CANONICAL_FIELDS = (
    "id", "company", "title", "role_family", "seniority_level",
    "industry", "location", "work_mode", "eligibility",
    "eligibility_note", "job_url", "apply_url", "canonical_url",
    "source", "source_channel", "employer_posted_at", "discovered_at",
    "date_posted", "job_description", "pay_text", "salary_min",
    "salary_max", "salary_currency", "salary_period", "status",
    "workflow_stage", "fit_score", "notes", "provenance",
    "verification_status", "ambiguity_flags", "rejection_reasons",
    "evidence", "route", "extra",
)

# alias -> canonical field
ALIASES = {
    "role": "title", "job_title": "title", "position": "title",
    "company_name": "company", "employer": "company",
    "organisation": "company", "organization": "company",
    "url": "job_url", "link": "job_url", "posting_url": "job_url",
    "application_url": "apply_url", "apply_link": "apply_url",
    "description": "job_description", "jd": "job_description",
    "body": "job_description", "details": "job_description",
    "posted_at": "employer_posted_at", "date": "employer_posted_at",
    "published_at": "employer_posted_at",
    "posting_date": "employer_posted_at",
    "first_seen": "discovered_at", "found_at": "discovered_at",
    "seen_at": "discovered_at", "scraped_at": "discovered_at",
    "channel": "source_channel", "source_name": "source",
    "compensation": "pay_text", "salary": "pay_text",
    "pay": "pay_text", "salary_range": "pay_text",
    "remote_type": "work_mode", "workplace_type": "work_mode",
    "level": "seniority_level", "seniority": "seniority_level",
    "family": "role_family", "occupation": "role_family",
}

_TRACKING = {"ref", "source", "gh_src", "lever-source", "fbclid", "gclid"}


def canonicalize_url(url: Optional[str]) -> Optional[str]:
    """Stable dedupe form: no tracking parameters, no fragment."""
    if not url or not str(url).strip():
        return None
    text = str(url).strip()
    parts = urlsplit(text if "://" in text else "https://" + text)
    if not parts.netloc:
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in _TRACKING]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(),
                       parts.path.rstrip("/") or "/",
                       urlencode(sorted(query)), ""))


def parse_dt(value: Any) -> Optional[datetime]:
    """Parse an ISO date/datetime (or epoch seconds) to aware UTC."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            dt = datetime.fromtimestamp(float(value), tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    else:
        text = str(value).strip()
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            dt = None
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y",
                        "%B %d, %Y"):
                try:
                    dt = datetime.strptime(text[:20], fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso_or_none(value: Any) -> Optional[str]:
    dt = parse_dt(value)
    return dt.isoformat().replace("+00:00", "Z") if dt else None


def _same(a: Any, b: Any) -> bool:
    return str(a).strip().lower() == str(b).strip().lower()


def normalize_opportunity(job: dict) -> dict:
    """Return a canonical copy of ``job``; the input is not mutated.

    Canonical values win over aliases. A conflicting alias value adds
    an ambiguity flag instead of silently overwriting. Unknown keys
    are preserved under ``extra``.
    """
    out: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    ambiguity: list[dict] = []
    for key, value in (job or {}).items():
        canonical = ALIASES.get(key, key)
        if canonical not in CANONICAL_FIELDS:
            extra[key] = value
            continue
        if value is None or value == "":
            out.setdefault(canonical, value)
            continue
        if canonical in out and out[canonical] not in (None, ""):
            if not _same(out[canonical], value):
                ambiguity.append({
                    "field": canonical, "kept": out[canonical],
                    "conflicting": value, "via": key,
                    "detail": "two different values supplied; kept the "
                              "canonical one, needs review",
                })
            continue
        out[canonical] = value

    # date_posted is the legacy single date; treat it as the employer
    # date only when no explicit employer date exists.
    if not out.get("employer_posted_at") and out.get("date_posted"):
        out["employer_posted_at"] = out["date_posted"]
    for field in ("employer_posted_at", "discovered_at", "date_posted"):
        if out.get(field):
            parsed = iso_or_none(out[field])
            if parsed is None:
                ambiguity.append({
                    "field": field, "kept": out[field], "conflicting": None,
                    "via": field,
                    "detail": "date could not be parsed; kept raw, "
                              "needs review",
                })
            else:
                out[field] = parsed
    if not out.get("canonical_url"):
        out["canonical_url"] = canonicalize_url(
            out.get("apply_url") or out.get("job_url"))

    provenance = dict(out.get("provenance") or {})
    provenance.setdefault("source", out.get("source"))
    provenance.setdefault("source_channel", out.get("source_channel"))
    provenance.setdefault("discovered_at", out.get("discovered_at"))
    provenance.setdefault("source_url", out.get("job_url"))
    out["provenance"] = provenance
    out["evidence"] = list(out.get("evidence") or [])
    out["rejection_reasons"] = list(out.get("rejection_reasons") or [])
    prior = [f for f in (out.get("ambiguity_flags") or [])
             if isinstance(f, dict)]
    out["ambiguity_flags"] = prior + ambiguity
    out["extra"] = {**dict(out.get("extra") or {}), **extra}
    out["verification_status"] = verification_status(out)
    return out


def verification_status(job: dict) -> str:
    """``verified`` only with company, URL, evidence and no ambiguity.

    Anything ambiguous stays ``needs_review``; a record with no
    evidence at all is ``unverified``. This never upgrades a record
    the caller marked ``needs_review`` while flags remain.
    """
    if job.get("ambiguity_flags"):
        return "needs_review"
    if job.get("company") and (job.get("job_url") or job.get("apply_url")) \
            and job.get("evidence"):
        return "verified"
    return "unverified"


def dedupe_key(job: dict) -> Optional[str]:
    """Identity for duplicate detection.

    Canonical URL first. Without a URL, company + title + location,
    so two distinct openings with the same title at one company in
    different places are never merged. None when unusable.
    """
    url = job.get("canonical_url") or canonicalize_url(
        job.get("apply_url") or job.get("job_url"))
    if url:
        return "url:" + url
    def norm(value):
        return re.sub(r"\W+", " ", str(value or "")).strip().lower()
    company, title = norm(job.get("company")), norm(job.get("title"))
    location = norm(job.get("location"))
    if company and title:
        return f"ct:{company}|{title}|{location}"
    return None
