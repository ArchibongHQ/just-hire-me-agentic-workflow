"""Exec-post research provider interface + query type.

Items are dated and linked, inside a recency window (90 days by
default). Company news is labelled as its own kind, never passed off as
the person's own words. Dates are as reported; never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Optional, Protocol, runtime_checkable

from .base import PostItem


@dataclass
class PostsQuery:
    person_name: str = ""
    linkedin_url: Optional[str] = None
    company: str = ""
    days: int = 90
    limit: int = 20
    kinds: tuple = field(default_factory=tuple)  # subset of POST_KINDS

    def __post_init__(self):
        if isinstance(self.kinds, str):
            self.kinds = (self.kinds,)
        self.days = max(1, int(self.days or 90))
        self.limit = max(1, min(int(self.limit or 20), 100))


def parse_date(value) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f%z",
                "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text.replace("Z", "+0000"), fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def within_window(items: list, days: int, *,
                  today: Optional[date] = None) -> list:
    """Keep items dated inside the window. Undated items are dropped
    here (a quote without a date cannot anchor an outreach draft);
    callers that want them must ask the provider directly."""
    today = today or datetime.now(timezone.utc).date()
    cutoff = today - timedelta(days=days)
    kept = []
    for item in items:
        parsed = parse_date(item.date)
        if parsed is not None and cutoff <= parsed <= today:
            kept.append(item)
    return kept


@runtime_checkable
class PostsProvider(Protocol):
    """Adapter contract for recent-post research. Public posts only,
    low volume, never through the user's own social session."""

    provider_id: str
    tier: str
    cost_rank: int

    def recent_posts(self, query: PostsQuery) -> list:  # list[PostItem]
        ...
