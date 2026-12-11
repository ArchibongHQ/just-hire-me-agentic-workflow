"""Freshness rings, per RULEBOOK.md.

Ring 1: posted under 24 hours ago.
Ring 2: posted 1-7 days ago.
Ring 3: posted 8-30 days ago (manual browse).
Unknown date: manual browse, same handling as ring 3.
Over 30 days: stale, dropped by the scanner by default.

The ring comes from the real posting date only. An alert email date is
never a posting date, so callers pass ``None`` when no posting date was
found in the alert and get ``"unknown"`` back.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

RING1 = "ring1"
RING2 = "ring2"
RING3 = "ring3"
UNKNOWN = "unknown"
STALE = "stale"


def _coerce(value):
    """Return a datetime, a date, or None from str/date/datetime input."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if len(text) == 10:  # date only; keep it a date, not midnight
            try:
                return date.fromisoformat(text)
            except ValueError:
                return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            pass
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def assign_ring(date_posted, now=None):
    """Assign a freshness ring from a posting date.

    ``date_posted`` may be a date, datetime, ISO string, or None.
    ``now`` defaults to the current UTC time; pass it in tests.

    Boundaries (continuous age): under 24 hours is ring1; over 24 hours
    up to and including 7 days is ring2; over 7 days up to and including
    30 days is ring3; over 30 days is stale. A date with no time uses
    whole calendar days: today is ring1, 1-7 days ring2, 8-30 ring3.
    A future posting date is not trusted and returns "unknown".
    """
    posted = _coerce(date_posted)
    if posted is None:
        return UNKNOWN
    if now is None:
        now = datetime.now(timezone.utc)
    now_coerced = _coerce(now)
    if now_coerced is None:
        return UNKNOWN

    if isinstance(posted, datetime):
        if posted.tzinfo is None:
            posted = posted.replace(tzinfo=timezone.utc)
        if isinstance(now_coerced, datetime):
            if now_coerced.tzinfo is None:
                now_coerced = now_coerced.replace(tzinfo=timezone.utc)
            age_seconds = (now_coerced - posted).total_seconds()
        else:
            age_seconds = (now_coerced - posted.date()).days * 86400
        if age_seconds < 0:
            return UNKNOWN
        age_days = age_seconds / 86400
        if age_seconds < 24 * 3600:
            return RING1
        if age_days <= 7:
            return RING2
        if age_days <= 30:
            return RING3
        return STALE

    # Date only: whole calendar days.
    today = now_coerced.date() if isinstance(now_coerced, datetime) else now_coerced
    age_days = (today - posted).days
    if age_days < 0:
        return UNKNOWN
    if age_days == 0:
        return RING1
    if age_days <= 7:
        return RING2
    if age_days <= 30:
        return RING3
    return STALE
