"""The Y Combinator no-date exception.

Work at a Startup listings often state no posting date. The normal
rule parks a no-date role in manual browse, because a missing date
must never be guessed into a freshness ring. This module is the one
named exception to that hold:

- the role comes from the Y Combinator source (Work at a Startup,
  by source name or by listing URL host),
- its title matches the user's preferred title family, and
- it states no posting date at all.

Such a role enters the pipeline instead of manual browse, and the
checklist freshness item passes under this label. Nothing else is
waived: fit, eligibility, blacklist, knockout answers, salary,
external apply page, the duplicate guard and every other checklist
item decide exactly as before. The ring stays ``unknown``; no date
is invented and the role never counts as posted within 24 hours.

The preferred title is configurable per user (``preferred_title``,
``preferred_titles``, ``target_titles``, then the title whitelist).
The generic starting default is "Product Manager", a starting
example that setup replaces with the user's own title, like every
other shipped default in this workflow.

Pure functions over plain dicts. No network, no state.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

LABEL = "YC no-date exception"
DEFAULT_PREFERRED_TITLES = ("Product Manager",)
DUPLICATE_GUARD = "company+title+location and URL"

_YC_HOSTS = ("workatastartup.com", "ycombinator.com")
_YC_SOURCE_WORDS = (
    "workatastartup", "work at a startup", "y combinator",
    "ycombinator",
)
# Seniority words that do not change the title family. "Staff" is
# deliberately absent: a Staff Nurse is not any Nurse.
_SENIORITY_WORDS = frozenset({
    "associate", "senior", "sr", "junior", "jr", "lead", "principal",
    "group", "executive", "chief", "head", "deputy", "assistant",
    "intern", "trainee", "graduate", "entry", "level",
})
_DATE_FIELDS = (
    "posted_at", "posting_date", "date_posted", "employer_posted_at",
    "published_at", "first_published_at",
)
_URL_FIELDS = ("apply_url", "external_apply_url", "url", "job_url",
               "canonical_url", "link")
_SOURCE_FIELDS = ("source", "source_name", "platform", "origin",
                  "channel")


def _first(job, fields):
    for field in fields:
        value = (job or {}).get(field)
        if value not in (None, ""):
            return value
    return None


def _words(text):
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _family_words(title):
    return [w for w in _words(title) if w not in _SENIORITY_WORDS]


def title_family_match(title, preferred_title) -> bool:
    """True when a title sits in the preferred title family.

    Seniority words are ignored on both sides, so "Senior Product
    Manager" and "Associate Product Manager" both match a preferred
    "Product Manager", while "Product Marketing Manager" does not.
    """
    wanted = _family_words(preferred_title)
    actual = _family_words(title)
    if not wanted or not actual:
        return False

    def contains(haystack, needle):
        return any(haystack[i:i + len(needle)] == needle
                   for i in range(len(haystack) - len(needle) + 1))

    if contains(actual, wanted):
        return True
    # A shorter title still sits in the family when it carries at
    # least two family words ("Product Manager" for a preferred
    # "Product Manager, Growth"). One word alone ("Product" from
    # "Product Lead", "Nurse" for "Staff Nurse") is another family.
    return len(actual) >= 2 and contains(wanted, actual)


def _title_list(value):
    if value in (None, ""):
        return []
    if isinstance(value, str):
        return [part.strip() for part in
                value.replace("\n", ",").split(",") if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return []


def preferred_titles(profile=None, settings=None, whitelist=None):
    """The user's preferred titles, most explicit setting first.

    An explicitly cleared whitelist (an empty list passed in) means
    the user configured no titles, so no exception titles exist.
    With nothing configured at all, the generic starting default
    applies until setup replaces it.
    """
    for source in (settings or {}, profile or {}):
        for key in ("preferred_titles", "preferred_title",
                    "target_titles", "target_title"):
            titles = _title_list(source.get(key))
            if titles:
                return titles
    if whitelist is not None:
        return _title_list(whitelist)
    profile_whitelist = _title_list((profile or {}).get("whitelist"))
    if profile_whitelist:
        return profile_whitelist
    return list(DEFAULT_PREFERRED_TITLES)


def yc_source(job):
    """The Y Combinator source evidence for a job, or None.

    Source name or listing URL host only. A YC badge on the company
    is not the source: a role found elsewhere keeps the normal hold
    even when the company is YC backed.
    """
    for field in _SOURCE_FIELDS:
        value = str((job or {}).get(field) or "").strip()
        if not value:
            continue
        lowered = value.lower().replace("_", " ").replace("-", " ")
        compact = re.sub(r"[^a-z0-9]+", "", lowered)
        if compact in ("yc", "ycworkatastartup") or any(
                word in lowered or word.replace(" ", "") in compact
                for word in _YC_SOURCE_WORDS):
            return value
    for field in _URL_FIELDS:
        value = str((job or {}).get(field) or "").strip()
        if not value:
            continue
        host = (urlparse(value if "://" in value
                         else "https://" + value).hostname or "").lower()
        if any(host == yc_host or host.endswith("." + yc_host)
               for yc_host in _YC_HOSTS):
            return host
    return None


def has_posting_date(job) -> bool:
    """True when the role states any posting date, readable or not."""
    return _first(job, _DATE_FIELDS) is not None


def exception_for(job, titles=None, *, profile=None, settings=None,
                  whitelist=None):
    """Labelled exception evidence for a job, or None.

    ``titles`` is the resolved preferred title list. Without it the
    titles resolve from profile, settings and whitelist. A role with
    a stated date, a dated ring, a non-YC source or a title outside
    the preferred family gets no exception and keeps the old hold.
    """
    job = dict(job or {})
    ring = str(job.get("ring") or "unknown").lower()
    if ring not in ("unknown", ""):
        return None
    if has_posting_date(job):
        return None
    source = yc_source(job)
    if not source:
        return None
    if titles is None:
        titles = preferred_titles(profile=profile, settings=settings,
                                  whitelist=whitelist)
    title = str(_first(job, ("title", "role", "job_title")) or "")
    matched = next((t for t in titles
                    if title_family_match(title, t)), None)
    if not matched:
        return None
    return {
        "applied": True,
        "label": LABEL,
        "source": source,
        "title": title,
        "preferred_title": matched,
        "posting_date": None,
        "ring": "unknown",
        "duplicate_guard": DUPLICATE_GUARD,
        "detail": (
            f"{LABEL}: Y Combinator source ({source}) states no "
            f"posting date and the title matches the preferred "
            f"title family ({matched}), so the missing date does "
            "not drop or hold this role. The ring stays unknown; "
            "no date is guessed. Every other gate is unchanged."),
    }


def recorded_exception(job):
    """Stored exception evidence, revalidated against the job.

    A marker alone never grants the exception: the source must still
    be Y Combinator, the role must still state no date, and the
    title must still match the recorded preferred title family.
    """
    job = dict(job or {})
    marker = job.get("yc_no_date_exception")
    if not isinstance(marker, dict) or marker.get("applied") is not True:
        return None
    if marker.get("label") != LABEL:
        return None
    return exception_for(job, [marker.get("preferred_title") or ""]) \
        and marker


def _canonical_url(url):
    value = str(url or "").strip()
    if not value:
        return ""
    parsed = urlparse(value if "://" in value else "https://" + value)
    host = (parsed.netloc or "").lower().removeprefix("www.")
    path = (parsed.path or "").rstrip("/")
    return f"{host}{path}".lower()


def duplicate_keys(job):
    """Duplicate guard keys: by URL, and by company+title+location."""
    job = dict(job or {})
    keys = set()
    for field in _URL_FIELDS:
        url = _canonical_url(job.get(field))
        if url:
            keys.add(("url", url))
    company = str(_first(job, ("company", "company_name")) or "")
    title = str(_first(job, ("title", "role", "job_title")) or "")
    location = str(job.get("location") or "")
    if company.strip() and title.strip():
        keys.add(("company_title_location", (
            company.strip().casefold(), title.strip().casefold(),
            location.strip().casefold())))
    return keys


def is_duplicate_of(job, other) -> bool:
    """True when either duplicate guard key matches."""
    return bool(duplicate_keys(job) & duplicate_keys(other))
