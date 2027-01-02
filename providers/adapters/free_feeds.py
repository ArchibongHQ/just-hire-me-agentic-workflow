"""Keyless free-feed job adapters: Himalayas, RemoteOK, Arbeitnow.

The zero-cost filler lane. All three feeds are public JSON endpoints
that need no key; they lean remote and have no city-level on-site
depth, so they widen a hunt rather than replace the primary lane.
Every row names its provider and the ``free_feeds`` tier.

Attribution terms (binding -- keep the source link on every row):

* **Himalayas** -- link back to himalayas.app, name Himalayas as the
  source, and send Apply to the feed's ``applicationLink``. Do not
  resubmit its jobs to other job boards or aggregators.
* **RemoteOK** -- link back to the Remote OK job URL with a followed
  (not ``nofollow``) link and name Remote OK as the source. Do not
  use its logo.
* **Arbeitnow** -- free public API, link back appreciated; do not
  abuse it (one page per hunt). Its listing ``url`` is kept as
  ``source_url`` for attribution; ``apply_url`` is that URL plus
  ``/apply``, which redirects to the employer's ATS.

Salary and apply URL are mapped wherever the feed states them.
Arbeitnow states no salary, so its rows carry ``salary_* = None`` --
never invented. RemoteOK salaries are USD. Himalayas salary keeps
its stated period: yearly pay fills the yearly fields, other
periods stay labelled with their period.

Feeds return broad recent listings, so rows are filtered client-side
against the query: title relevance (a query title's words mostly
present, not a single shared word), posting age within ``days`` when
a date is stated, and remote-only when the query asks for it.

Transport is injectable: ``transport(method, url, headers, body)``
returning a parsed JSON payload (dict/list) or raw bytes/str. Tests
pass a fake; the default uses ``urllib``. Parsing is pure and
fixture-tested offline; no test touches the network.
"""

from __future__ import annotations

import inspect
import json
import re
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

try:  # Sibling-owned foundation; fall back to a local mirror.
    from ..base import JobRow  # type: ignore
except Exception:  # pragma: no cover - exercised until base lands
    try:
        from providers.base import JobRow  # type: ignore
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



try:
    from ..row_guards import admit_rows, salary_fields
except Exception:  # pragma: no cover
    from providers.row_guards import admit_rows, salary_fields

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


TIER = "free_feeds"  # registry tier

ATTRIBUTION = {
    "himalayas": {
        "name": "Himalayas",
        "url": "https://himalayas.app",
        "terms": ("Link back to himalayas.app and name Himalayas as "
                  "the source; send Apply to applicationLink; do not "
                  "resubmit jobs to other boards or aggregators."),
    },
    "remoteok": {
        "name": "Remote OK",
        "url": "https://remoteok.com",
        "terms": ("Link back to the Remote OK job URL with a "
                  "followed (not nofollow) link and name Remote OK "
                  "as the source; do not use its logo."),
    },
    "remotive": {
        "name": "Remotive",
        "url": "https://remotive.com",
        "terms": ("Link back to the Remotive URL and mention "
                  "Remotive as source. Jobs delayed 24h. Max 4 "
                  "calls a day. Never resubmit to other boards."),
    },
    "jobicy": {
        "name": "Jobicy",
        "url": "https://jobicy.com",
        "terms": ("Credit Jobicy as original source; apply links "
                  "stay on Jobicy pages. 3h publication delay."),
    },
    "weworkremotely": {
        "name": "We Work Remotely",
        "url": "https://weworkremotely.com",
        "terms": ("Attribute links back to We Work Remotely; apply "
                  "through their site. Off by default: API terms "
                  "conflict with aggregator use, opt in knowingly."),
    },
    "arbeitnow": {
        "name": "Arbeitnow",
        "url": "https://www.arbeitnow.com",
        "terms": ("Free public API; link back to the Arbeitnow "
                  "listing and do not abuse the endpoint."),
    },
}

HIMALAYAS_SEARCH_URL = "https://himalayas.app/jobs/api/search"
REMOTEOK_API_URL = "https://remoteok.com/api"
ARBEITNOW_API_URL = "https://www.arbeitnow.com/api/job-board-api"

# Words that carry no role signal on their own; a title sharing only
# one of these with the query is not a match.
# Seniority and filler only. Role nouns (manager, analyst...) stay
# signal, so "Product Designer" does not match a "Product Manager"
# hunt on the single shared word "product".
_GENERIC_WORDS = {
    "senior", "junior", "lead", "principal", "staff", "head",
    "chief", "intern", "trainee", "remote",
    "the", "and", "for", "of", "a", "an",
}


class FreeFeedError(RuntimeError):
    """A free-feed request failed (HTTP error or bad payload)."""


def make_row(**kwargs):
    """Build a JobRow, tolerating field drift in base.py."""
    params = inspect.signature(JobRow).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        return JobRow(**kwargs)
    return JobRow(**{k: v for k, v in kwargs.items() if k in params})


def _get(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def coerce_query(query):
    if query is None:
        query = {}
    titles = _get(query, "titles") or _get(query, "title") or []
    if isinstance(titles, str):
        titles = [titles]
    return {
        "titles": [str(t).strip() for t in titles if str(t).strip()],
        "city": _get(query, "city"),
        "country_code": (_get(query, "country_code")
                         or _get(query, "country")),
        "remote": bool(_get(query, "remote", False)),
        "days": _get(query, "days", 30),
        "sort": str(_get(query, "sort", "relevance") or "relevance"),
        "limit": _get(query, "limit"),
    }


def _tokens(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [t for t in re.split(r"[^a-z0-9+#]+", text.lower()) if t]


# Titles that share the query's words but are a different job. Kept
# narrow on purpose: "Product Manager, Developer Platform" is a real
# PM role, so "developer" alone is not excluded.
_TITLE_EXCLUDES = re.compile(
    r"product marketing|project manager|program manager|"
    r"product design|product designer|product engineer|"
    r"product specialist|product analyst|"
    r"sales representative|account executive|recruiter|"
    r"\bintern\b|unpaid|commission-only|co-?founder|"
    r"\bsap\b|abap", re.IGNORECASE)


_PRODUCT_ROLE = re.compile(
    r"\bproduct\b.*\b(manager|owner|lead|management)\b|"
    r"\bproduct (owner|lead|management)\b|"
    r"\b(head|director|vp|vice president|chief) of product\b",
    re.IGNORECASE)
_PRODUCT_ROLE_BAD = re.compile(
    r"engineer|developer|designer|\bdesign\b|marketing|sales|support|"
    r"assistant|analyst|recruiter|\bintern\b|architect|specialist|"
    r"counsel|lawyer|writer|copywriter|accountant|enablement|"
    r"project manager|program manager|product marketing",
    re.IGNORECASE)


def is_product_role_title(title):
    """Strict test for an actual product-management title.

    Used by board sweeps, where a loose word match pulls in design,
    engineering, support and marketing roles that merely say
    "product". A true product title names the product function *and*
    a role word, and is not one of the adjacent roles.
    """
    text = str(title or "")
    if _PRODUCT_ROLE_BAD.search(text):
        return False
    return bool(_PRODUCT_ROLE.search(text))


def title_matches(title, query_titles):
    """True when a feed title is relevant to a query title.

    Relevant means most of a query title's signal words are present
    (all of them, or all but one for longer titles). Sharing a single
    generic word -- "Manager" in "Project Manager" for a "Product
    Manager" hunt -- is not a match. No query titles means no filter.
    """
    if not query_titles:
        return True
    if any("product" in str(q).lower() for q in query_titles) \
            and _TITLE_EXCLUDES.search(str(title or "")):
        return False
    title_tokens = set(_tokens(title))
    for query_title in query_titles:
        signal = [t for t in _tokens(query_title)
                  if t not in _GENERIC_WORDS]
        if not signal:
            signal = _tokens(query_title)
        if not signal:
            continue
        present = sum(1 for t in signal if t in title_tokens)
        needed = len(signal) if len(signal) <= 2 else len(signal) - 1
        if present >= needed and present > 0:
            return True
    return False


def _num(value):
    if value is None or value == "":
        return None
    try:
        number = float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None



def _iso_date(value):
    """Normalise epoch seconds / ISO strings to YYYY-MM-DD or None."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) or (
            isinstance(value, str) and value.strip().isdigit()
            and len(value.strip()) >= 9):
        try:
            moment = datetime.fromtimestamp(float(value),
                                            tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
        return moment.date().isoformat()
    text = str(value).strip()
    match = re.match(r"(\d{4}-\d{2}-\d{2})", text)
    return match.group(1) if match else None


def _payload_items(payload, *keys):
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in keys:
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def _filter_rows(rows, query, now=None):
    """Client-side title / age / remote filter, then the limit cap."""
    q = coerce_query(query)
    now = now or datetime.now(timezone.utc)
    kept = []
    for row in rows:
        if not title_matches(_get(row, "title"), q["titles"]):
            continue
        if q["remote"] and not _get(row, "remote"):
            continue
        if q["days"] is not None and _get(row, "date_posted"):
            try:
                posted = datetime.fromisoformat(
                    str(_get(row, "date_posted"))[:10]).replace(
                        tzinfo=timezone.utc)
            except ValueError:
                posted = None
            if posted is not None and posted < now - timedelta(
                    days=int(q["days"])):
                continue
        kept.append(row)
    if q["limit"] is not None:
        kept = kept[:int(q["limit"])]
    return kept


# ------------------------------------------------------------------
# Himalayas
# ------------------------------------------------------------------

def build_himalayas_url(query=None):
    q = coerce_query(query)
    params = {}
    if q["titles"]:
        params["q"] = q["titles"][0]
    if q["country_code"]:
        params["country"] = str(q["country_code"]).strip().upper()
    params["limit"] = "20"  # feed caps at 20 per request
    return f"{HIMALAYAS_SEARCH_URL}?{urllib.parse.urlencode(params)}"


def parse_himalayas(payload):
    rows = []
    for item in _payload_items(payload, "jobs", "data", "results"):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        company = str(item.get("companyName") or item.get("company")
                      or "").strip()
        if not title and not company:
            continue
        salary = item.get("salary") if isinstance(
            item.get("salary"), dict) else {}
        low = _num(item.get("minSalary", salary.get("min")))
        high = _num(item.get("maxSalary", salary.get("max")))
        pay = salary_fields(
            low, high,
            item.get("salaryPeriod") or salary.get("period"))
        low, high = pay["salary_min"], pay["salary_max"]
        currency = item.get("currency") or salary.get("currency")
        restrictions = (item.get("locationRestrictions")
                        or item.get("locations") or [])
        if isinstance(restrictions, list) and restrictions:
            location = "Remote (" + ", ".join(
                str(r) for r in restrictions) + ")"
        else:
            location = "Remote"
        apply_url = (item.get("applicationLink")
                     or item.get("applicationUrl")
                     or item.get("apply_url"))
        source_url = (item.get("guid") or item.get("url")
                      or apply_url)
        rows.append(make_row(
            title=title, company=company, location=location,
            remote=True, salary_min=low, salary_max=high,
            salary_period=pay["salary_period"],
            salary_period_min=pay["salary_period_min"],
            salary_period_max=pay["salary_period_max"],
            salary_currency=(str(currency).upper()
                             if currency and (pay["salary_period_min"]
                                              or pay["salary_period_max"])
                             else None),
            date_posted=_iso_date(item.get("pubDate")
                                  or item.get("publishedAt")
                                  or item.get("date_posted")),
            apply_url=str(apply_url) if apply_url else None,
            source_url=str(source_url) if source_url else None,
            provider="himalayas", tier=TIER, is_recruiter=False))
    return admit_rows(rows)


# ------------------------------------------------------------------
# RemoteOK
# ------------------------------------------------------------------

def build_remoteok_url(query=None):
    return REMOTEOK_API_URL


def parse_remoteok(payload):
    rows = []
    for item in _payload_items(payload, "jobs", "data"):
        # First array element is the legal/attribution notice.
        if not isinstance(item, dict) or not (
                item.get("position") or item.get("title")):
            continue
        title = str(item.get("position") or item.get("title")
                    or "").strip()
        company = str(item.get("company") or "").strip()
        pay = salary_fields(_num(item.get("salary_min")),
                            _num(item.get("salary_max")), "yearly")
        low, high = pay["salary_min"], pay["salary_max"]
        location = str(item.get("location") or "").strip() or "Remote"
        apply_url = item.get("apply_url") or item.get("url")
        source_url = item.get("url") or apply_url
        rows.append(make_row(
            title=title, company=company, location=location,
            remote=True, salary_min=low, salary_max=high,
            salary_currency="USD" if (low or high) else None,
            date_posted=_iso_date(item.get("date")
                                  or item.get("epoch")),
            apply_url=str(apply_url) if apply_url else None,
            source_url=str(source_url) if source_url else None,
            provider="remoteok", tier=TIER, is_recruiter=False))
    return rows


# ------------------------------------------------------------------
# Arbeitnow
# ------------------------------------------------------------------

def build_arbeitnow_url(query=None, page=1):
    params = {"page": str(int(page))}
    return f"{ARBEITNOW_API_URL}?{urllib.parse.urlencode(params)}"


def parse_arbeitnow(payload):
    rows = []
    for item in _payload_items(payload, "data", "jobs", "results"):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        company = str(item.get("company_name") or item.get("company")
                      or "").strip()
        if not title and not company:
            continue
        # No salary field in this feed; map it only if ever stated.
        pay = salary_fields(_num(item.get("salary_min")),
                            _num(item.get("salary_max")),
                            item.get("salary_period"))
        low, high = pay["salary_min"], pay["salary_max"]
        currency = item.get("salary_currency")
        source_url = item.get("url")
        apply_url = item.get("apply_url") or (
            str(source_url).rstrip("/") + "/apply"
            if source_url else None)
        location = str(item.get("location") or "").strip() or None
        remote = bool(item.get("remote"))
        if remote and not location:
            location = "Remote"
        rows.append(make_row(
            title=title, company=company, location=location,
            remote=remote, salary_min=low, salary_max=high,
            salary_period=pay["salary_period"],
            salary_period_min=pay["salary_period_min"],
            salary_period_max=pay["salary_period_max"],
            salary_currency=(str(currency).upper()
                             if currency and (pay["salary_period_min"]
                                              or pay["salary_period_max"])
                             else None),
            date_posted=_iso_date(item.get("created_at")
                                  or item.get("date_posted")),
            apply_url=str(apply_url) if apply_url else None,
            source_url=str(source_url) if source_url else None,
            provider="arbeitnow", tier=TIER, is_recruiter=False))
    return admit_rows(rows)


# ------------------------------------------------------------------
# Adapters
# ------------------------------------------------------------------

def default_transport(method, url, headers, body):
    """Stdlib urllib transport. Returns the parsed JSON payload."""
    request = urllib.request.Request(url, headers=headers,
                                     method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raise FreeFeedError(
            f"free feed returned HTTP {exc.code} for {url}") from exc
    except urllib.error.URLError as exc:
        raise FreeFeedError(
            f"free feed request failed for {url}: {exc.reason}") \
            from exc
    try:
        return json.loads(text) if text.strip() else {}
    except json.JSONDecodeError as exc:
        raise FreeFeedError(
            f"free feed returned invalid JSON for {url}") from exc


_HEADERS = {"Accept": "application/json",
            "User-Agent": "just-hire-me/0.4 (+free-feed adapter)"}


class _FeedAdapter:
    provider_id = ""
    tier = TIER
    cost_rank = 0  # registry waterfall order: cheapest first
    attribution = None

    def __init__(self, transport=None):
        self.transport = transport or default_transport
        self.attribution = ATTRIBUTION.get(self.provider_id)

    def is_connected(self):
        return True  # keyless

    def _fetch(self, url):
        return self.transport("GET", url, dict(_HEADERS), None)


class HimalayasAdapter(_FeedAdapter):
    provider_id = "himalayas"

    def search(self, query=None, now=None):
        payload = self._fetch(build_himalayas_url(query))
        return _filter_rows(parse_himalayas(payload), query, now=now)


class RemoteOKAdapter(_FeedAdapter):
    provider_id = "remoteok"

    def search(self, query=None, now=None):
        payload = self._fetch(build_remoteok_url(query))
        return _filter_rows(parse_remoteok(payload), query, now=now)


class ArbeitnowAdapter(_FeedAdapter):
    provider_id = "arbeitnow"

    def search(self, query=None, now=None):
        payload = self._fetch(build_arbeitnow_url(query))
        return _filter_rows(parse_arbeitnow(payload), query, now=now)


class FreeFeedsAdapter:
    """All three keyless feeds as one lane.

    One feed failing does not sink the lane: its error is recorded
    in ``last_errors`` (provider id -> message) and the other feeds'
    rows are returned.
    """

    provider_id = "free_feeds"
    tier = TIER
    cost_rank = 0
    attribution = ATTRIBUTION

    def __init__(self, transport=None, adapters=None):
        self.adapters = adapters or [
            HimalayasAdapter(transport=transport),
            RemoteOKAdapter(transport=transport),
            ArbeitnowAdapter(transport=transport),
        ]
        self.last_errors = {}

    def is_connected(self):
        return True  # keyless

    def search(self, query=None, now=None):
        self.last_errors = {}
        rows = []
        unbounded = coerce_query(query)
        unbounded["limit"] = None  # cap once, on the combined lane
        for adapter in self.adapters:
            try:
                rows.extend(adapter.search(unbounded, now=now))
            except Exception as exc:  # one feed down, lane stays up
                self.last_errors[adapter.provider_id] = str(exc)
        q = coerce_query(query)
        if q["limit"] is not None:
            rows = rows[:int(q["limit"])]
        return rows


# Aliases for registry/coordinator wiring.
FreeFeedsProvider = FreeFeedsAdapter
Adapter = FreeFeedsAdapter
FEED_ADAPTERS = {
    "himalayas": HimalayasAdapter,
    "remoteok": RemoteOKAdapter,
    "arbeitnow": ArbeitnowAdapter,
}


def search_jobs(query=None, transport=None, now=None):
    """One-shot convenience wrapper over all three feeds."""
    return FreeFeedsAdapter(transport=transport).search(query, now=now)


# ------------------------------------------------------------------
# Remotive, Jobicy, We Work Remotely (terms checked 13 Dec 2026)
# ------------------------------------------------------------------

REMOTIVE_API_URL = "https://remotive.com/api/remote-jobs"
JOBICY_API_URL = "https://jobicy.com/api/jobs"
WWR_PRODUCT_RSS = ("https://weworkremotely.com/categories/"
                   "remote-product-jobs.rss")


def parse_remotive(payload):
    rows = []
    for item in _payload_items(payload, "jobs"):
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        rows.append(make_row(
            title=str(item.get("title") or "").strip(),
            company=str(item.get("company_name") or "").strip(),
            location=item.get("candidate_required_location") or "Remote",
            remote=True,
            date_posted=_iso_date(item.get("publication_date")),
            apply_url=str(url) if url else None,
            source_url=str(url) if url else None,
            provider="remotive", tier=TIER, is_recruiter=False,
            raw={"attribution": "Source: Remotive (remotive.com)",
                 "age_label": "delayed 24h by Remotive terms; "
                              "posting is at least a day old",
                 "salary_text": item.get("salary")}))
    return admit_rows(rows)


def parse_jobicy(payload):
    rows = []
    for item in _payload_items(payload, "jobs"):
        if not isinstance(item, dict):
            continue
        pay = salary_fields(_num(item.get("salaryMin")),
                            _num(item.get("salaryMax")),
                            item.get("salaryPeriod"))
        low, high = pay["salary_min"], pay["salary_max"]
        url = item.get("url")
        rows.append(make_row(
            title=str(item.get("jobTitle") or "").strip(),
            company=str(item.get("companyName") or "").strip(),
            location=item.get("jobGeo") or "Remote", remote=True,
            salary_min=low, salary_max=high,
            salary_period=pay["salary_period"],
            salary_period_min=pay["salary_period_min"],
            salary_period_max=pay["salary_period_max"],
            salary_currency=(str(item["salaryCurrency"]).upper()
                             if item.get("salaryCurrency")
                             and (pay["salary_period_min"]
                                  or pay["salary_period_max"]) else None),
            date_posted=_iso_date(item.get("pubDate")),
            apply_url=str(url) if url else None,
            source_url=str(url) if url else None,
            provider="jobicy", tier=TIER, is_recruiter=False,
            raw={"attribution": "Source: Jobicy (jobicy.com)",
                 "age_label": "3h publication delay; last 7 days"}))
    return admit_rows(rows)


def parse_wwr_rss(xml_text):
    import xml.etree.ElementTree as ET
    rows = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return rows
    for item in root.iter("item"):
        def text(tag):
            node = item.find(tag)
            return (node.text or "").strip() if node is not None else ""
        title = text("title")
        company, _, role = title.partition(":")
        if not role:
            company, role = "", title
        link = text("link")
        rows.append(make_row(
            title=role.strip(), company=company.strip(),
            location=text("region") or "Remote", remote=True,
            date_posted=_iso_date(text("pubDate")),
            apply_url=link or None, source_url=link or None,
            provider="weworkremotely", tier=TIER, is_recruiter=False,
            raw={"attribution": "Source: We Work Remotely",
                 "age_label": "RSS date as published"}))
    return rows


class RemotiveAdapter(_FeedAdapter):
    """Max 4 calls a day per Remotive terms, enforced in-process."""
    provider_id = "remotive"
    DAILY_CAP = 4

    def __init__(self, transport=None):
        super().__init__(transport=transport)
        self._calls_today = 0
        self._call_day = None

    def search(self, query=None, now=None):
        today = (now or datetime.now(timezone.utc)).date()
        if self._call_day != today:
            self._call_day, self._calls_today = today, 0
        if self._calls_today >= self.DAILY_CAP:
            raise FreeFeedError(
                "Remotive terms cap reached: max 4 calls a day")
        self._calls_today += 1
        payload = self._fetch(REMOTIVE_API_URL)
        return _filter_rows(parse_remotive(payload), query, now=now)


class JobicyAdapter(_FeedAdapter):
    provider_id = "jobicy"

    def search(self, query=None, now=None):
        payload = self._fetch(JOBICY_API_URL + "?count=100")
        return _filter_rows(parse_jobicy(payload), query, now=now)


class WwrAdapter(_FeedAdapter):
    """Off by default. WWR API terms forbid building a job search
    service and storing data, which conflicts with this workflow.
    Set JAW_WWR_RSS=1 only with that understood."""
    provider_id = "weworkremotely"

    def __init__(self, transport=None, env=None):
        super().__init__(transport=transport)
        import os
        self.env = env if env is not None else os.environ

    def search(self, query=None, now=None):
        if self.env.get("JAW_WWR_RSS") != "1":
            raise FreeFeedError(
                "We Work Remotely is off by default: its API terms "
                "conflict with aggregator use. Set JAW_WWR_RSS=1 "
                "only with that understood.")
        payload = self._fetch(WWR_PRODUCT_RSS)
        text = payload if isinstance(payload, str) else ""
        return _filter_rows(parse_wwr_rss(text), query, now=now)
