"""Canonical job dict: the one shape every discovery adapter returns.

Adapters differ wildly (JSON APIs, XML feeds, email alerts). Downstream
code -- dedupe, freshness rings, fit scoring, the tracker -- should never
have to care. Every parser in this package funnels through
:func:`make_job`, which returns a plain ``dict`` with exactly these keys:

    source           str        adapter id, e.g. "greenhouse", "rss"
    source_family    str        "official" | "aggregator" | "community"
                                | "regional_board" | "talent_platform"
                                | "email_alert" | "manual"
    publisher        str | None who published the listing, when the
                                source is an aggregator (labelled, never
                                hidden); None for official sources
    external_id      str | None the source's own id for the posting
    company          str        employer name ("" only if truly absent)
    title            str        role title as published
    location         str | None human-readable location, as published
    workplace_type   str | None "remote" | "hybrid" | "onsite" | None
    department       str | None
    employment_type  str | None e.g. "Full-time", "Contract"
    description      str        plain text (HTML stripped), may be ""
    job_url          str        human-facing posting URL
    apply_url        str | None external apply URL, when distinct
    canonical_url    str        job_url with tracking parameters removed
    date_posted      str | None ISO 8601 UTC datetime of first
                                publication, when the source states one
    date_updated     str | None ISO 8601 UTC datetime of last update
    date_source      str        which field date_posted came from, e.g.
                                "first_published", "published_at",
                                "relative_hint", "unknown"
    posted_date_hint str | None raw relative wording ("Posted 3 days
                                ago") when that is all the source gives
    hunt_only        bool       True when the listing may be found here
                                but never applied to here (for example
                                a mirror hunt must find the external
                                posting instead)
    provenance       dict       small adapter-specific extras (board
                                token, feed title, alert query, ...)

Date rule (binding): ``date_posted`` is the *first publication* date
whenever the source exposes one. An "updated at" timestamp must never
masquerade as the posting date -- a role edited yesterday but first
published three weeks ago is three weeks old. When only a relative hint
exists, it is resolved against a caller-supplied ``now`` and the raw
wording is kept in ``posted_date_hint`` with ``date_source`` set to
``"relative_hint"`` so a later step can replace it with the real date.
When nothing is known, ``date_posted`` is None -- never guessed, and
never silently replaced with the fetch or email date.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

SOURCE_FAMILIES = (
    "official",
    "aggregator",
    "community",
    "regional_board",
    "talent_platform",
    "email_alert",
    "manual",
)

_TRACKING_PARAMS = {
    "trk", "trkinfo", "ref", "refid", "source", "campaign", "medium",
    "from", "tk", "vjk", "advn", "gclid", "fbclid", "mc_cid", "mc_eid",
    "lipi", "midtoken", "midsig", "eid", "gh_src", "lever-source",
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
}

_RELATIVE_RE = re.compile(
    r"(?P<num>\d+|a|an)\s*(?P<unit>minute|hour|day|week|month)s?\s*ago",
    re.IGNORECASE,
)


def canonicalise_url(url):
    """Normalise a job URL for dedupe: drop tracking, keep identity."""
    if not url:
        return ""
    url = str(url).strip().rstrip(".,;")
    parsed = urlparse(url)
    if not parsed.netloc:
        return url
    path = re.sub(r"/+$", "", parsed.path or "")
    kept = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if key.lower() not in _TRACKING_PARAMS
    ]
    return urlunparse((
        parsed.scheme.lower() or "https",
        parsed.netloc.lower(),
        path,
        "",
        urlencode(kept),
        "",
    ))


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in ("p", "br", "li", "div", "tr", "h1", "h2", "h3", "h4"):
            self._parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self._parts.append(data)

    def text(self):
        joined = "".join(self._parts)
        joined = re.sub(r"[ \t]+", " ", joined)
        joined = re.sub(r"\n\s*\n+", "\n\n", joined)
        return joined.strip()


def strip_html(value):
    """HTML (possibly entity-escaped) to plain text. '' for empty input."""
    if not value:
        return ""
    text = str(value)
    # Some boards (Greenhouse content) ship entity-escaped HTML.
    if "&lt;" in text and "<" not in text:
        text = html.unescape(text)
    if "<" in text and ">" in text:
        parser = _TextExtractor()
        try:
            parser.feed(text)
            parser.close()
            return parser.text()
        except Exception:  # malformed markup: fall back to tag removal
            text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def parse_datetime(value):
    """Parse an ISO/RFC-822/epoch date into aware UTC datetime or None.

    Accepts ISO 8601 (with ``Z`` or offset, date-only allowed), RFC 822
    feed dates, and epoch seconds/milliseconds (int or numeric string).
    Naive datetimes are assumed to be UTC -- board APIs publish in UTC.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        moment = _from_epoch(float(value))
        if moment is None:
            return None
    else:
        text = str(value).strip()
        if not text:
            return None
        if re.fullmatch(r"\d{10,13}", text):
            moment = _from_epoch(float(text))
            if moment is None:
                return None
        else:
            moment = _parse_iso(text)
            if moment is None:
                try:
                    moment = parsedate_to_datetime(text)
                except (TypeError, ValueError):
                    return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _from_epoch(number):
    # Milliseconds since epoch are 13 digits for current dates.
    if number > 10_000_000_000:
        number /= 1000.0
    try:
        return datetime.fromtimestamp(number, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def _parse_iso(text):
    candidate = text.replace("Z", "+00:00") if text.endswith("Z") else text
    # Recruitee publishes "2026-12-09 10:27:30 UTC"; the named zone is
    # always UTC, so swap it for a real offset.
    if candidate.endswith((" UTC", " GMT")):
        candidate = candidate[:-4] + "+00:00"
    # Personio-style "2026-12-01 09:30:00" and date-only both parse here.
    try:
        return datetime.fromisoformat(candidate)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def iso_or_none(value):
    moment = parse_datetime(value)
    return moment.isoformat() if moment else None


def resolve_relative_hint(hint, now):
    """Resolve "Posted 3 days ago" against ``now``; None if unparseable."""
    if not hint or now is None:
        return None
    text = str(hint).strip().lower()
    if "today" in text or "just posted" in text or "moments ago" in text:
        return now
    if "yesterday" in text:
        return now - timedelta(days=1)
    match = _RELATIVE_RE.search(text)
    if not match:
        return None
    number = match.group("num")
    amount = 1 if number in ("a", "an") else int(number)
    unit = match.group("unit")
    delta = {
        "minute": timedelta(minutes=amount),
        "hour": timedelta(hours=amount),
        "day": timedelta(days=amount),
        "week": timedelta(weeks=amount),
        "month": timedelta(days=30 * amount),
    }[unit]
    return now - delta


def normalise_workplace(value, location=None):
    """Map board-specific workplace wording to remote/hybrid/onsite."""
    text = " ".join(
        str(part) for part in (value, location) if part
    ).lower()
    if not text.strip():
        return None
    if "hybrid" in text:
        return "hybrid"
    if "remote" in text or "telecommut" in text or "work from home" in text:
        return "remote"
    if "on-site" in text or "onsite" in text or "on site" in text \
            or "in-office" in text or "in office" in text:
        return "onsite"
    return None


def make_job(*, source, source_family, company="", title="", job_url="",
             publisher=None, external_id=None, location=None,
             workplace_type=None, department=None, employment_type=None,
             description="", apply_url=None, date_posted=None,
             date_updated=None, date_source="unknown",
             posted_date_hint=None, hunt_only=False, provenance=None):
    """Build one canonical job dict (see module docstring for the shape).

    ``date_posted``/``date_updated`` may be datetimes, ISO strings, epoch
    numbers, or None; they are normalised to ISO 8601 UTC strings.
    """
    if source_family not in SOURCE_FAMILIES:
        raise ValueError(
            f"unknown source_family {source_family!r}; "
            f"expected one of {SOURCE_FAMILIES}")
    posted = iso_or_none(date_posted)
    return {
        "source": source,
        "source_family": source_family,
        "publisher": publisher or None,
        "external_id": str(external_id) if external_id is not None else None,
        "company": (company or "").strip(),
        "title": (title or "").strip(),
        "location": (location or None) and str(location).strip() or None,
        "workplace_type": workplace_type
        or normalise_workplace(None, location),
        "department": (department or None) and str(department).strip() or None,
        "employment_type": (employment_type or None)
        and str(employment_type).strip() or None,
        "description": strip_html(description),
        "job_url": (job_url or "").strip(),
        "apply_url": (apply_url or None) and str(apply_url).strip() or None,
        "canonical_url": canonicalise_url(job_url),
        "date_posted": posted,
        "date_updated": iso_or_none(date_updated),
        "date_source": date_source if posted else "unknown",
        "posted_date_hint": posted_date_hint or None,
        "hunt_only": bool(hunt_only),
        "provenance": dict(provenance or {}),
    }


def dedupe_jobs(jobs):
    """Drop duplicates by canonical URL, then company+title+location.

    Two openings with the same title at one company but different
    URLs or different locations are distinct roles and both stay.
    The company+title+location pair only dedupes when neither record
    carries a URL to tell them apart.
    """
    seen_urls = set()
    seen_pairs = set()
    kept = []
    for job in jobs:
        url = job.get("canonical_url") or ""
        pair = ((job.get("company") or "").lower(),
                (job.get("title") or "").lower(),
                (job.get("location") or "").lower())
        if url and url in seen_urls:
            continue
        if pair[0] and pair[1] and pair in seen_pairs and not url:
            continue
        if url:
            seen_urls.add(url)
        elif pair[0] and pair[1]:
            seen_pairs.add(pair)
        kept.append(job)
    return kept
