"""Job-search provider interface + query type.

Adapters (free feeds, Hirebase, Firecrawl, BlitzAPI, ...) implement
:class:`JobSearchProvider`. The query is role/location agnostic; city
spelling variants are data (:data:`CITY_ALIASES`), not code paths, so a
new city is a table row, never a branch.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Optional, Protocol, runtime_checkable

from .base import JobRow

# Canonical city name -> accepted spellings (lowercase, accent-folded keys
# are matched after folding, so "Ciudad de Mexico" and "Ciudad de México"
# both hit the same row). Extend as data.
CITY_ALIASES: dict = {
    "Bengaluru": ("bangalore", "bengaluru"),
    "Ciudad de México": ("ciudad de mexico", "mexico city", "cdmx",
                         "ciudad de méxico"),
    "São Paulo": ("sao paulo", "são paulo"),
    "München": ("munich", "munchen", "münchen"),
    "Köln": ("cologne", "koln", "köln"),
    "Wien": ("vienna", "wien"),
    "Praha": ("prague", "praha"),
    "Warszawa": ("warsaw", "warszawa"),
    "Lisboa": ("lisbon", "lisboa"),
    "Milano": ("milan", "milano"),
    "Roma": ("rome", "roma"),
    "Sevilla": ("seville", "sevilla"),
    "Zürich": ("zurich", "zürich"),
    "Genève": ("geneva", "geneve", "genève"),
    "Bruxelles": ("brussels", "bruxelles", "brussel"),
    "København": ("copenhagen", "kobenhavn", "københavn"),
    "Göteborg": ("gothenburg", "goteborg", "göteborg"),
    "İstanbul": ("istanbul", "i̇stanbul"),
    "Kyiv": ("kiev", "kyiv"),
    "Ho Chi Minh City": ("saigon", "ho chi minh city", "hcmc"),
    "Kuala Lumpur": ("kuala lumpur", "kl"),
    "New York": ("new york", "nyc", "new york city"),
    "San Francisco": ("san francisco", "sf"),
    "Los Angeles": ("los angeles", "la"),
    "Lagos": ("lagos",),
    "Abuja": ("abuja",),
    "Nairobi": ("nairobi",),
    "Accra": ("accra",),
    "Cairo": ("cairo", "al qahirah"),
    "Mumbai": ("mumbai", "bombay"),
    "Delhi": ("delhi", "new delhi"),
    "Hyderabad": ("hyderabad",),
    "Chennai": ("chennai", "madras"),
    "Kolkata": ("kolkata", "calcutta"),
    "Pune": ("pune",),
    "Bogotá": ("bogota", "bogotá"),
    "Buenos Aires": ("buenos aires",),
    "Santiago": ("santiago",),
    "Lima": ("lima",),
}


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


_ALIAS_INDEX = {}
for _canonical, _spellings in CITY_ALIASES.items():
    _ALIAS_INDEX[_fold(_canonical)] = _canonical
    for _spelling in _spellings:
        _ALIAS_INDEX[_fold(_spelling)] = _canonical


def normalize_city(city: Optional[str]) -> Optional[str]:
    """Canonical spelling for a known city; input unchanged otherwise."""
    if not city:
        return city
    return _ALIAS_INDEX.get(_fold(city), city.strip())


@dataclass
class JobQuery:
    """One job search. ``sort`` is a hint adapters may honour or ignore
    (ranking is re-done downstream): "fit" | "salary" | "date"."""

    titles: tuple = ()
    city: Optional[str] = None
    country_code: Optional[str] = None   # ISO 3166-1 alpha-2, e.g. "NG"
    remote: Optional[bool] = None
    days: int = 30                       # posted within this many days
    sort: str = "fit"
    limit: int = 10
    company: Optional[str] = None        # restrict to one employer/domain
    boards_only: bool = False            # employer boards only, when supported
    keywords: tuple = field(default_factory=tuple)

    def __post_init__(self):
        if isinstance(self.titles, str):
            self.titles = (self.titles,)
        else:
            self.titles = tuple(self.titles or ())
        if isinstance(self.keywords, str):
            self.keywords = (self.keywords,)
        self.days = max(1, min(int(self.days or 30), 365))
        self.limit = max(1, min(int(self.limit or 10), 100))

    @property
    def normalized_city(self) -> Optional[str]:
        return normalize_city(self.city)

    @property
    def location_text(self) -> Optional[str]:
        parts = [p for p in (self.normalized_city, self.country_code) if p]
        return ", ".join(parts) or None


@runtime_checkable
class JobSearchProvider(Protocol):
    """Adapter contract for job search. Implementations must stamp
    ``provider`` and ``tier`` on every row and raise the base error
    types (NotConnected / OutOfCredits / AuthFailed / BudgetExceeded)
    instead of returning partial data silently."""

    provider_id: str
    tier: str
    cost_rank: int

    def search(self, query: JobQuery) -> list:  # list[JobRow]
        ...
