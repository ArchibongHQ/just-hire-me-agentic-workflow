"""True-age freshness.

A lead has two dates that matter: when the employer posted it and
when we discovered it. Aggregators often show the discovery (or
refresh) date as if it were the posting date, which makes old roles
look new. This module keeps both, states how much the date can be
trusted (``date_confidence``), and derives age and ring from the
employer date when there is one.

Rings match the state store: ring1 under 24 hours, ring2 at 1-7
days, ring3 at 8-30 days, stale over 30 days, unknown with no usable
date. A missing date is never guessed into ring1.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from .opportunity import parse_dt

RINGS = ("ring1", "ring2", "ring3", "unknown", "stale")


def ring_for_age(age: Optional[timedelta]) -> str:
    if age is None:
        return "unknown"
    if age < timedelta(hours=24):  # includes future-dated postings
        return "ring1"
    if age < timedelta(days=8):
        return "ring2"
    if age < timedelta(days=31):
        return "ring3"
    return "stale"


def true_age(job: dict, now: Optional[datetime] = None) -> dict:
    """Age, ring and date confidence for one job dict.

    ``date_confidence``: ``high`` = employer date present;
    ``medium`` = only a discovery date (age is a lower bound, the
    posting may be older); ``low`` = a date was supplied but could
    not be parsed; ``unknown`` = no date at all.
    """
    reference = parse_dt(now) or datetime.now(timezone.utc)
    employer_raw = job.get("employer_posted_at") or job.get("date_posted")
    discovered_raw = job.get("discovered_at")
    employer = parse_dt(employer_raw)
    discovered = parse_dt(discovered_raw)

    flags: list[str] = []
    if employer is not None:
        basis, confidence = employer, "high"
    elif discovered is not None:
        basis, confidence = discovered, "medium"
        flags.append("age_from_discovery_date_only")
    elif employer_raw or discovered_raw:
        basis, confidence = None, "low"
        flags.append("unparseable_date")
    else:
        basis, confidence = None, "unknown"
        flags.append("no_date")

    age = reference - basis if basis else None
    if employer and discovered and discovered < employer - timedelta(days=1):
        flags.append("discovered_before_employer_date")
    if basis and basis > reference + timedelta(days=1):
        flags.append("future_dated")
    # A long gap between posting and discovery on a supposedly fresh
    # channel is a repost/refresh smell; ghost scoring uses it too.
    gap_days = None
    if employer and discovered:
        gap_days = round((discovered - employer).total_seconds() / 86400, 2)
        if gap_days >= 21:
            flags.append("long_posting_to_discovery_gap")

    return {
        "employer_posted_at": employer.isoformat().replace("+00:00", "Z")
        if employer else None,
        "discovered_at": discovered.isoformat().replace("+00:00", "Z")
        if discovered else None,
        "age_days": round(age.total_seconds() / 86400, 2)
        if age is not None else None,
        "age_is_lower_bound": confidence == "medium",
        "ring": ring_for_age(age),
        "date_confidence": confidence,
        "posting_to_discovery_gap_days": gap_days,
        "flags": flags,
    }


def freshness_score(age_days: Optional[float],
                    date_confidence: str = "high") -> Optional[float]:
    """0-100 decay: 100 today, ~70 at a week, ~40 at a month, 0 after
    roughly two months. Unknown age returns None (excluded from fit,
    not silently averaged). Lower date confidence discounts the
    score, because a discovery-date age understates true age."""
    if age_days is None:
        return None
    days = max(0.0, float(age_days))
    score = max(0.0, 100.0 - 2.2 * days - 0.02 * days * days)
    if date_confidence == "medium":
        score *= 0.8
    elif date_confidence in ("low", "unknown"):
        score *= 0.6
    return round(score, 1)
