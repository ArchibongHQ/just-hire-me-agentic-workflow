"""YC badge: verified directory match only, never inferred.

A company earns the badge only when its exact normalised name appears
in YC directory records fetched from ycombinator.com/companies.
No record, no badge. Partial name matches do not count.
"""
import re

DIRECTORY_URL = "https://www.ycombinator.com/companies"


def _normalise(name):
    return re.sub(r"[^a-z0-9]+", " ", str(name or "").lower()).strip()


def yc_badge(company, directory_records, fetched_at=None):
    wanted = _normalise(company)
    if not wanted:
        return None
    for record in directory_records or []:
        if _normalise(record.get("name")) == wanted:
            slug = record.get("slug") or ""
            batch = record.get("batch") or ""
            return {
                "label": f"YC {batch}".strip(),
                "company": record.get("name"),
                "batch": batch or None,
                "source_url": f"{DIRECTORY_URL}/{slug}" if slug
                              else DIRECTORY_URL,
                "verified_at": fetched_at,
                "confidence": "verified_directory_match",
            }
    return None
