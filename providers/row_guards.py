"""Shared guards for job rows arriving from any provider.

Purpose: keep four general rules in one place so every lane behaves
the same way. Pay keeps the period it was stated in, so hourly pay is
never turned into an invented yearly figure. A malformed row is
skipped, never allowed to break the whole sample. Paged samples stop
at a hard cap or a repeating page marker and are labelled partial
instead of discarded. Shared samples are filtered on the user's own
computer, so search words and city never leave the machine.

Inputs are plain dicts or JobRow-like objects. Every function is pure
and offline; fetching stays with the caller. Failure behaviour is
skip or label, never crash on one bad row.
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, Optional

_PERIOD_ALIASES = {
    "yearly": "year", "year": "year", "annual": "year",
    "annually": "year", "yr": "year",
    "monthly": "month", "month": "month",
    "weekly": "week", "week": "week",
    "daily": "day", "day": "day",
    "hourly": "hour", "hour": "hour", "hr": "hour",
}


class UnsupportedCountry(ValueError):
    """Raised before any network call for an unsupported country."""


def normalize_period(period: Any) -> str:
    """Return the canonical pay period, defaulting to year.

    Unknown or absent periods read as year, matching how most feeds
    state salary. The label always travels with the figure.
    """
    return _PERIOD_ALIASES.get(str(period or "year").strip().lower(),
                               "year")


def _clean_amount(value: Any) -> Optional[float]:
    """Return a positive number, or None for text, zero, negative."""
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def salary_fields(low: Any, high: Any, period: Any) -> dict:
    """Map stated pay to JobRow salary fields without inventing data.

    Yearly pay fills salary_min and salary_max. Any other period
    leaves those yearly fields empty and keeps the stated figures in
    salary_period_min and salary_period_max with salary_period set,
    so ranking never compares an hourly figure as a yearly one.
    """
    canonical = normalize_period(period)
    low = _clean_amount(low)
    high = _clean_amount(high)
    if low is not None and high is not None and low > high:
        low, high = high, low
    if canonical == "year":
        return {"salary_min": low, "salary_max": high,
                "salary_period": "year",
                "salary_period_min": low, "salary_period_max": high}
    return {"salary_min": None, "salary_max": None,
            "salary_period": canonical,
            "salary_period_min": low, "salary_period_max": high}


def _get(row: Any, name: str) -> Any:
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name, None)


def _is_https(url: Any) -> bool:
    return isinstance(url, str) and url.strip().lower().startswith(
        "https://")


def admit_rows(rows: Iterable[Any],
               country_code: Optional[str] = None) -> list:
    """Keep only rows safe to show; skip malformed rows quietly.

    A kept row has a title and a company, every stated link is a
    secure https link, and when a country is requested and the row
    states one, it matches. One bad row never breaks the sample.
    """
    wanted = str(country_code).strip().upper() if country_code else None
    kept = []
    for row in rows or []:
        if row is None or isinstance(row, (str, bytes, list, tuple)):
            continue
        title = str(_get(row, "title") or "").strip()
        company = str(_get(row, "company") or "").strip()
        if not title or not company:
            continue
        links = [_get(row, "source_url"), _get(row, "apply_url"),
                 _get(row, "url")]
        if any(link and not _is_https(link) for link in links):
            continue
        if wanted:
            stated = (_get(row, "country") or _get(row, "country_code"))
            if stated and str(stated).strip().upper() != wanted:
                continue
        kept.append(row)
    return kept


def collect_pages(fetch_page: Callable[[Any], tuple],
                  max_pages: int = 5) -> dict:
    """Collect a paged sample with a hard cap and repeat protection.

    fetch_page(marker) returns (rows, next_marker). A repeating
    marker or the page cap stops collection and labels the result
    partial with its reason; rows already fetched are kept, never
    discarded. A sample ending cleanly is not partial.
    """
    rows: list = []
    seen_markers = set()
    marker = None
    pages = 0
    while True:
        if pages >= max(1, int(max_pages)):
            return {"rows": rows, "partial": True, "reason": "page_cap",
                    "pages": pages}
        page_rows, next_marker = fetch_page(marker)
        pages += 1
        rows.extend(page_rows or [])
        if not next_marker:
            return {"rows": rows, "partial": False, "reason": "",
                    "pages": pages}
        if next_marker in seen_markers or next_marker == marker:
            return {"rows": rows, "partial": True,
                    "reason": "repeating_page_marker", "pages": pages}
        seen_markers.add(next_marker)
        marker = next_marker


def local_filter(rows: Iterable[Any], title: str = "",
                 city: str = "") -> list:
    """Filter a shared sample locally; nothing is sent anywhere.

    Title words must mostly be present. City matches as a substring,
    so a short form still finds the full city label.
    """
    title_words = [w for w in str(title or "").lower().split() if w]
    city_text = str(city or "").strip().lower()
    kept = []
    for row in rows or []:
        row_title = str(_get(row, "title") or "").lower()
        if title_words:
            present = sum(1 for w in title_words if w in row_title)
            needed = (len(title_words) if len(title_words) <= 2
                      else len(title_words) - 1)
            if present < needed:
                continue
        if city_text:
            location = str(_get(row, "location") or "").lower()
            if city_text not in location:
                continue
        kept.append(row)
    return kept


def require_supported_country(country_code: Any, supported: Iterable[str],
                              fetch: Callable[[], Any]) -> Any:
    """Run fetch only for a supported country, else fail before it.

    The check happens first, so an unsupported country makes zero
    network calls. That ordering is the point and is test-proven.
    """
    wanted = str(country_code or "").strip().upper()
    allowed = {str(c).strip().upper() for c in supported or []}
    if wanted not in allowed:
        raise UnsupportedCountry(
            f"country {wanted or '(blank)'} is not supported here; "
            f"supported: {', '.join(sorted(allowed)) or 'none'}")
    return fetch()


def keyless_headers() -> dict:
    """Headers for a keyless lane; carries no secret of any kind."""
    return {"Accept": "application/json",
            "User-Agent": "just-hire-me (keyless feed adapter)"}
