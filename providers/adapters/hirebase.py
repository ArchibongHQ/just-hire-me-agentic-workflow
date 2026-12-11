"""Hirebase direct adapter: the primary aggregator job lane.

Hirebase indexes employer career pages and ATS boards first, returns
one record per job with salary and an employer apply link, and drops
closed jobs. Its free tier (1,000 jobs/month, no card) makes the
direct route cheaper than routing the same provider through an
aggregator's credits, so this adapter is the primary lane and every
row it returns names its tier (``hirebase_direct``).

Fencing, same as every keyed provider in this package:

* **Off without the user's own key.** The key comes from the
  ``HIREBASE_API_KEY`` environment variable (populated from the
  user's secret store by the calling code) or an explicit constructor
  argument. No key is bundled, read from a file, or logged; it is
  sent in the ``x-api-key`` header, never in a URL.
* **NotConnected, not a crash.** Without a key, :meth:`search`
  raises :class:`NotConnected` carrying the connect link and what
  connecting unlocks, so setup can show it and the hunt can carry on
  with the tiers that are available.
* **Bounded by default.** The API meters per job returned, so a
  plain search fetches at most 3 pages of 10 (2 pages of 20 for the
  salary-sorted best-paying lane) and stops early on a short page.
  Callers who want more pass ``pages=`` / ``page_size=`` explicitly.

Request shape (``POST /v2/jobs/search``): ``job_titles`` entries are
kept to 1-3 words each (longer profile titles are shortened to their
first three words, which is how the title match works anyway),
``geo_locations`` is a list of ``{city, region, country}`` objects,
``days_ago`` bounds posting age, ``hide_recruiting_agencies`` is the
string ``"true"``, remote searches send ``location_types:
["Remote"]``, and the best-paying lane sends ``sort_by: "salary"``
descending.

Transport is injectable: ``transport(method, url, headers, body)``
returning a parsed JSON payload (dict/list) or raw bytes/str. Tests
pass a fake; the default uses ``urllib``. Parsing is pure and
fixture-tested offline; no test touches the network.
"""

from __future__ import annotations

import inspect
import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field

try:  # Sibling-owned foundation; fall back to a local mirror.
    from ..base import JobRow, NotConnected  # type: ignore
except Exception:  # pragma: no cover - exercised until base lands
    try:
        from providers.base import JobRow, NotConnected  # type: ignore
    except Exception:

        @dataclass
        class JobRow:  # type: ignore[no-redef]
            title: str = ""
            company: str = ""
            location: str | None = None
            remote: bool = False
            salary_min: float | None = None
            salary_max: float | None = None
            salary_currency: str | None = None
            date_posted: str | None = None
            apply_url: str | None = None
            source_url: str | None = None
            provider: str = ""
            tier: str = ""
            is_recruiter: bool = False

        class NotConnected(RuntimeError):  # type: ignore[no-redef]
            """Provider has no user key; carries the connect link."""

            def __init__(self, provider, connect_url, unlocks="",
                         env_var=""):
                self.provider = provider
                self.connect_url = connect_url
                self.unlocks = unlocks
                self.env_var = env_var
                super().__init__(
                    f"{provider} is not connected. Connect at "
                    f"{connect_url}"
                    + (f" and set {env_var}." if env_var else ".")
                    + (f" Unlocks: {unlocks}" if unlocks else ""))


try:
    from ..jobs import JobQuery  # type: ignore
except Exception:
    try:
        from providers.jobs import JobQuery  # type: ignore
    except Exception:  # pragma: no cover - local mirror

        @dataclass
        class JobQuery:  # type: ignore[no-redef]
            titles: list = field(default_factory=list)
            city: str | None = None
            country_code: str | None = None
            remote: bool = False
            days: int = 30
            sort: str = "fit"
            limit: int = 30


PROVIDER_ID = "hirebase"
TIER = "hirebase_direct"  # registry tier; free 1,000 jobs/mo
ENV_VAR = "HIREBASE_API_KEY"
CONNECT_URL = "https://www.hirebase.org/pricing"
UNLOCKS = ("structured job search with salary and employer apply "
           "link on every row (free 1,000 jobs/month, no card)")
BASE_URL = "https://api.hirebase.org"
SEARCH_PATH = "/v2/jobs/search"

# Default pagination: bounded because metering is per job returned.
DEFAULT_PAGES = 3
DEFAULT_PAGE_SIZE = 10
BEST_PAYING_PAGES = 2
BEST_PAYING_PAGE_SIZE = 20

_SALARY_SORTS = {"salary", "best_paying", "best-paying", "pay",
                 "highest_paid", "highest-paid"}
_DATE_SORTS = {"date", "date_posted", "recent", "newest"}

# Hirebase geo_locations wants a country name; queries carry a code.
_COUNTRY_NAMES = {
    "NG": "Nigeria", "US": "United States", "GB": "United Kingdom",
    "UK": "United Kingdom", "CA": "Canada", "AU": "Australia",
    "DE": "Germany", "FR": "France", "NL": "Netherlands",
    "IE": "Ireland", "ES": "Spain", "IT": "Italy", "PT": "Portugal",
    "PL": "Poland", "SE": "Sweden", "NO": "Norway", "DK": "Denmark",
    "FI": "Finland", "CH": "Switzerland", "AT": "Austria",
    "BE": "Belgium", "AE": "United Arab Emirates",
    "SA": "Saudi Arabia", "ZA": "South Africa", "KE": "Kenya",
    "GH": "Ghana", "EG": "Egypt", "MA": "Morocco", "IN": "India",
    "PK": "Pakistan", "BD": "Bangladesh", "SG": "Singapore",
    "JP": "Japan", "KR": "South Korea", "BR": "Brazil",
    "MX": "Mexico", "AR": "Argentina", "CL": "Chile",
    "CO": "Colombia", "NZ": "New Zealand", "IL": "Israel",
    "TR": "Turkey", "UA": "Ukraine", "RO": "Romania",
    "CZ": "Czech Republic", "HU": "Hungary", "GR": "Greece",
}

# Salary periods normalised to annual figures, since JobRow carries
# no period field. Unknown/absent period is treated as yearly.
_PERIOD_MULTIPLIERS = {
    "yearly": 1, "year": 1, "annual": 1, "annually": 1, "yr": 1,
    "monthly": 12, "month": 12, "mo": 12,
    "weekly": 52, "week": 52,
    "daily": 260, "day": 260,
    "hourly": 2080, "hour": 2080, "hr": 2080,
}


class HirebaseError(RuntimeError):
    """A Hirebase request failed (HTTP error or bad payload)."""


def make_row(**kwargs):
    """Build a JobRow, tolerating field drift in base.py."""
    params = inspect.signature(JobRow).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        return JobRow(**kwargs)
    return JobRow(**{k: v for k, v in kwargs.items() if k in params})


def _not_connected():
    message = (f"{PROVIDER_ID} is not connected. Connect at "
               f"{CONNECT_URL} and set {ENV_VAR}. Unlocks: {UNLOCKS}")
    try:  # base.py signature: (message, *, provider, tier, ...)
        return NotConnected(message, provider=PROVIDER_ID, tier=TIER,
                            connect_url=CONNECT_URL, key_env=ENV_VAR)
    except TypeError:
        pass
    try:  # (provider, connect_url, unlocks=, env_var=) signature
        return NotConnected(PROVIDER_ID, CONNECT_URL, unlocks=UNLOCKS,
                            env_var=ENV_VAR)
    except TypeError:
        return NotConnected(message)


def _get(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def coerce_query(query):
    """Accept a JobQuery, a dict, or any object with matching attrs."""
    if query is None:
        query = {}
    titles = _get(query, "titles") or _get(query, "title") or []
    if isinstance(titles, str):
        titles = [titles]
    return {
        "titles": [str(t).strip() for t in titles if str(t).strip()],
        "city": _get(query, "city"),
        "region": _get(query, "region"),
        "country_code": (_get(query, "country_code")
                         or _get(query, "country")),
        "remote": bool(_get(query, "remote", False)),
        "days": _get(query, "days", 30),
        "sort": str(_get(query, "sort", "relevance") or "relevance"),
        "limit": _get(query, "limit"),
    }


def shorten_title(title):
    """Keep a job_titles entry to 1-3 words.

    Punctuation that separates a qualifier (``"Product Manager,
    Growth"``) is dropped first, then the title is cut to its first
    three words. Returns "" for an empty title.
    """
    text = re.sub(r"[,/|()\[\]]", " ", str(title or ""))
    words = [w for w in text.split() if w.strip("-\u2013\u2014")]
    return " ".join(words[:3])


def is_salary_sort(sort):
    return str(sort or "").strip().lower() in _SALARY_SORTS


def build_request_body(query, page=1, page_size=DEFAULT_PAGE_SIZE):
    """The JSON body for one ``POST /v2/jobs/search`` page."""
    q = coerce_query(query)
    body = {
        "hide_recruiting_agencies": "true",
        "page": int(page),
        "limit": int(page_size),
    }
    titles = [shorten_title(t) for t in q["titles"]]
    titles = [t for t in titles if t]
    if titles:
        body["job_titles"] = titles
    geo = {}
    if q["city"]:
        geo["city"] = str(q["city"]).strip()
    if q["region"]:
        geo["region"] = str(q["region"]).strip()
    if q["country_code"]:
        code = str(q["country_code"]).strip()
        geo["country"] = _COUNTRY_NAMES.get(code.upper(), code)
    if geo:
        body["geo_locations"] = [geo]
    if q["remote"]:
        body["location_types"] = ["Remote"]
    if q["days"] is not None:
        body["days_ago"] = int(q["days"])
    sort = q["sort"].strip().lower()
    if sort in _SALARY_SORTS:
        body["sort_by"] = "salary"
        body["sort_order"] = "desc"
    elif sort in _DATE_SORTS:
        body["sort_by"] = "date_posted"
        body["sort_order"] = "desc"
    elif sort and sort != "relevance":
        body["sort_by"] = sort
        body["sort_order"] = "desc"
    return body


def _num(value):
    if value is None or value == "":
        return None
    try:
        number = float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _salary(item):
    """(min, max, currency) annualised, from any documented shape."""
    raw = (item.get("salary_range") or item.get("salary")
           or item.get("compensation") or {})
    if not isinstance(raw, dict):
        raw = {}
    period = str(raw.get("period") or item.get("salary_period")
                 or "yearly").strip().lower()
    multiplier = _PERIOD_MULTIPLIERS.get(period, 1)
    low = _num(raw.get("min", item.get("salary_min")))
    high = _num(raw.get("max", item.get("salary_max")))
    currency = (raw.get("currency") or item.get("salary_currency")
                or item.get("currency"))
    if low is not None:
        low *= multiplier
    if high is not None:
        high *= multiplier
    if low is not None and high is not None and low > high:
        low, high = high, low
    return low, high, (str(currency).upper() if currency else None)


def _location(item):
    locations = item.get("locations") or []
    if locations and isinstance(locations[0], dict):
        first = locations[0]
        parts = [first.get("city"), first.get("region"),
                 first.get("country")]
        text = ", ".join(str(p).strip() for p in parts if p)
        if text:
            return text
    for key in ("raw_location", "location", "location_name"):
        if item.get(key):
            return str(item[key]).strip()
    return None


def parse_jobs(payload):
    """Parse one search response into JobRows. Pure; no network."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if isinstance(payload, dict):
        items = (payload.get("jobs") or payload.get("results")
                 or payload.get("data") or payload.get("items") or [])
    elif isinstance(payload, list):
        items = payload
    else:
        items = []
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = str(item.get("job_title") or item.get("title")
                    or "").strip()
        company_data = item.get("company_data") or {}
        if not isinstance(company_data, dict):
            company_data = {}
        company = str(item.get("company_name") or item.get("company")
                      or company_data.get("name") or "").strip()
        if not title and not company:
            continue
        salary_min, salary_max, currency = _salary(item)
        location_type = str(item.get("location_type")
                            or item.get("workplace_type") or "")
        remote = (location_type.strip().lower() == "remote"
                  or bool(item.get("remote"))
                  or bool(item.get("is_remote")))
        location = _location(item)
        if remote and not location:
            location = "Remote"
        apply_url = (item.get("application_link")
                     or item.get("apply_url")
                     or item.get("application_url")
                     or item.get("apply_link"))
        source_url = (item.get("job_board_link") or item.get("job_url")
                      or item.get("url") or apply_url)
        is_recruiter = bool(
            item.get("recruiter_agency")
            or item.get("is_recruiting_agency")
            or item.get("is_recruiter")
            or company_data.get("is_recruiting_agency")
            or company_data.get("recruiting_agency")
            or company_data.get("is_third_party_agency"))
        date_posted = item.get("date_posted") or item.get("posted_at")
        rows.append(make_row(
            title=title, company=company, location=location,
            remote=remote, salary_min=salary_min,
            salary_max=salary_max, salary_currency=currency,
            date_posted=str(date_posted)[:10] if date_posted else None,
            apply_url=str(apply_url) if apply_url else None,
            source_url=str(source_url) if source_url else None,
            provider=PROVIDER_ID, tier=TIER, is_recruiter=is_recruiter))
    return rows


def _total_pages(payload):
    if isinstance(payload, dict):
        for key in ("total_pages", "pages", "page_count"):
            value = payload.get(key)
            if isinstance(value, (int, float)) and value > 0:
                return int(value)
    return None


def default_transport(method, url, headers, body):
    """Stdlib urllib transport. Returns the parsed JSON payload."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise HirebaseError(
            f"Hirebase search returned HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        raise HirebaseError(f"Hirebase search failed: {exc.reason}") \
            from exc
    try:
        return json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as exc:
        raise HirebaseError("Hirebase search returned invalid JSON") \
            from exc


class HirebaseAdapter:
    """Direct Hirebase job search (primary lane, free tier first)."""

    provider_id = PROVIDER_ID
    tier = TIER
    cost_rank = 2  # registry waterfall order
    connect_url = CONNECT_URL
    env_var = ENV_VAR
    unlocks = UNLOCKS

    def __init__(self, api_key=None, transport=None, base_url=None):
        self.api_key = api_key or os.environ.get(ENV_VAR)
        self.transport = transport or default_transport
        self.base_url = (base_url or BASE_URL).rstrip("/")

    def is_connected(self):
        return bool(self.api_key)

    def search(self, query=None, pages=None, page_size=None):
        """Search jobs; returns a list of JobRow.

        Default pagination is 3 pages of 10, or 2 pages of 20 when
        the query sorts by salary (the best-paying lane). A
        ``query.limit`` below that plan caps the total returned; a
        larger limit does not widen the plan on its own -- pass
        ``pages=`` / ``page_size=`` to spend more of the allowance.
        Raises :class:`NotConnected` when no key is configured.
        """
        if not self.api_key:
            raise _not_connected()
        q = coerce_query(query)
        salary_sort = is_salary_sort(q["sort"])
        if page_size is None:
            page_size = (BEST_PAYING_PAGE_SIZE if salary_sort
                         else DEFAULT_PAGE_SIZE)
        if pages is None:
            pages = BEST_PAYING_PAGES if salary_sort else DEFAULT_PAGES
        limit = q["limit"]
        headers = {"x-api-key": self.api_key,
                   "Content-Type": "application/json",
                   "Accept": "application/json"}
        rows = []
        for page in range(1, int(pages) + 1):
            body = build_request_body(query, page=page,
                                      page_size=page_size)
            payload = self.transport(
                "POST", f"{self.base_url}{SEARCH_PATH}", headers, body)
            page_rows = parse_jobs(payload)
            rows.extend(page_rows)
            if limit is not None and len(rows) >= int(limit):
                rows = rows[:int(limit)]
                break
            total_pages = _total_pages(payload)
            if total_pages is not None and page >= total_pages:
                break
            if len(page_rows) < int(page_size):
                break  # short page: no more results to meter for
        return rows


# Aliases for registry/coordinator wiring.
HirebaseProvider = HirebaseAdapter
Adapter = HirebaseAdapter


def search_jobs(query=None, api_key=None, transport=None, **kwargs):
    """One-shot convenience wrapper around :class:`HirebaseAdapter`."""
    return HirebaseAdapter(api_key=api_key,
                           transport=transport).search(query, **kwargs)
