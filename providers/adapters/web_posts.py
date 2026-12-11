"""Web search + scrape lane for exec posts: X, talks, podcasts, blogs.

This is the keyless lane. It needs two injectable transports, supplied
by whatever search/scrape provider the user has connected:

- ``search(query, limit) -> list[dict]`` with ``title``, ``url`` and,
  when known, ``date``/``published_at`` and ``snippet``/``quote``.
- ``scrape(url) -> dict | str`` page HTML or a dict with
  ``html``/``text``/``date``/``quote``. Used only to fill a missing
  date or quote, never to invent one.

Dates are extracted from structured fields first (meta tags, JSON-LD,
``<time datetime>``), then from plain date text. An item whose date
cannot be found is dropped: recency must be shown, not assumed.
Company-news items are labelled ``kind="company_news"`` so they are
never mistaken for the person's own words.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse

try:  # Sibling-owned base module; fall back until it lands.
    from providers.base import ExecPerson, PostItem  # noqa: F401
except Exception:  # pragma: no cover - exercised only pre-base
    try:
        from ..base import ExecPerson, PostItem  # noqa: F401
    except Exception:

        @dataclass
        class PostItem:  # local fallback, same field contract
            kind: str
            title: str
            url: str
            date: object = None
            quote: str = ""
            provider: str = ""
            tier: str = ""

        @dataclass
        class ExecPerson:  # local fallback
            name: str
            title: str = ""
            company: str = ""
            linkedin_url: str = ""
            email: str = ""
            do_not_contact: bool = False


PROVIDER_ID = "web_search_scrape"
TIER = "web"
KINDS = ("x", "talk", "podcast", "blog")
MAX_WINDOW_DAYS = 90


class WebLaneNotConfigured(RuntimeError):
    """No search transport was supplied for the web lane."""


def _parse_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)):
        seconds = value / 1000.0 if value > 10_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).date()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y",
                "%b %d, %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


_MONTHS = ("January|February|March|April|May|June|July|August|"
           "September|October|November|December|Jan|Feb|Mar|Apr|Jun|"
           "Jul|Aug|Sep|Sept|Oct|Nov|Dec")
_DATE_PATTERNS = [
    # Structured: meta / JSON-LD / <time datetime="...">
    re.compile(r'(?:article:published_time|datePublished|pubDate|'
               r'datetime)\D{0,40}?(\d{4}-\d{2}-\d{2})', re.I),
    re.compile(r'\b(\d{4}-\d{2}-\d{2})\b'),
    re.compile(r'\b(\d{1,2}\s+(?:' + _MONTHS + r')\s+\d{4})\b', re.I),
    re.compile(r'\b((?:' + _MONTHS + r')\s+\d{1,2},\s*\d{4})\b', re.I),
]


def extract_date(text):
    """First plausible publication date in HTML or plain text."""
    if not text:
        return None
    for pattern in _DATE_PATTERNS:
        for match in pattern.finditer(str(text)):
            parsed = _parse_date(match.group(1).replace("Sept", "Sep"))
            if parsed and 2000 <= parsed.year <= 2100:
                return parsed
    return None


def _strip_html(raw):
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", str(raw))
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def extract_quote(raw, person_name="", limit=500):
    """First substantial paragraph, preferring one naming the person."""
    if not raw:
        return ""
    paragraphs = re.findall(r"(?is)<p[^>]*>(.*?)</p>", str(raw))
    candidates = [_strip_html(p) for p in paragraphs]
    candidates = [c for c in candidates if len(c) >= 40]
    if not candidates:
        text = _strip_html(raw)
        candidates = [text] if len(text) >= 40 else []
    if person_name:
        surname = person_name.strip().split()[-1].lower()
        for candidate in candidates:
            if surname in candidate.lower():
                return candidate[:limit].rsplit(" ", 1)[0] \
                    if len(candidate) > limit else candidate
    if not candidates:
        return ""
    first = candidates[0]
    return first[:limit].rsplit(" ", 1)[0] if len(first) > limit else first


def classify_kind(url, title=""):
    """Kind from the URL/title shape; default is blog."""
    host = (urlparse(url or "").hostname or "").lower()
    path = (urlparse(url or "").path or "").lower()
    blob = f"{host}{path} {title}".lower()
    if host in ("x.com", "twitter.com") or host.endswith(".x.com"):
        return "x"
    if any(word in blob for word in (
            "podcast", "spotify.com/episode", "podcasts.apple.com",
            "anchor.fm", "buzzsprout")):
        return "podcast"
    if any(word in blob for word in (
            "youtube.com", "youtu.be", "vimeo.com", "/talk", "keynote",
            "conference", "summit", "webinar", "ted.com")):
        return "talk"
    return "blog"


def person_name_of(person):
    if isinstance(person, str):
        return person.strip()
    for attr in ("name", "full_name", "display_name"):
        value = getattr(person, attr, "")
        if value:
            return str(value).strip()
    return ""


def build_queries(person, company=""):
    """One targeted query per kind, name-quoted to cut noise."""
    name = person_name_of(person)
    if not name:
        raise ValueError("a person name is required for web post search")
    quoted = f'"{name}"'
    scope = f" {company}" if company else ""
    return {
        "x": f"{quoted}{scope} site:x.com",
        "talk": f"{quoted}{scope} talk OR keynote OR conference",
        "podcast": f"{quoted}{scope} podcast interview",
        "blog": f"{quoted}{scope} blog OR article OR wrote",
    }


# Fixture search results + page, for offline tests. "Today" is
# 2026-12-11 in the tests that use these.
SAMPLE_SEARCH_FIXTURE = [
    {"title": "Example Exec on X: hiring is a product problem",
     "url": "https://x.com/exampleexec/status/123",
     "date": "2026-12-02",
     "snippet": "Hiring is a product problem. Fix the funnel first."},
    {"title": "Example Exec keynote at Product Summit",
     "url": "https://www.youtube.com/watch?v=example",
     "snippet": "A talk on roadmap discipline."},  # date via scrape
    {"title": "Example Company raises a new round",
     "url": "https://example.com/news/round",
     "date": "2026-11-28",
     "snippet": "The company announced new funding.",
     "company_news": True},
    {"title": "Undated podcast appearance",
     "url": "https://example.com/podcast/undated",
     "snippet": "No date anywhere; must be dropped."},
]
SAMPLE_PAGE_FIXTURE = (
    '<html><head><meta property="article:published_time" '
    'content="2026-11-15T10:00:00Z"></head><body>'
    "<p>Example Exec told the summit that a roadmap is a promise "
    "about outcomes, not a list of features with dates attached.</p>"
    "</body></html>")


class WebPostsAdapter:
    """Recent X posts, talks, podcasts, and blogs for one exec."""

    provider_id = PROVIDER_ID
    tier = TIER

    def __init__(self, search=None, scrape=None):
        self.search = search
        self.scrape = scrape

    @property
    def connected(self):
        return self.search is not None

    def capability(self):
        return {
            "provider": PROVIDER_ID,
            "tier": TIER,
            "connected": self.connected,
            "env_var": "",
            "connect_url": "",
            "unlocks": "X posts, talks, podcasts, and blogs via the "
                       "connected search/scrape lane",
            "cost_note": "keyless lane; cost depends on the search "
                         "provider the user connected",
        }

    def _enrich(self, result, name):
        """Fill missing date/quote by scraping; never invent either."""
        when = _parse_date(result.get("date")
                           or result.get("published_at")
                           or result.get("publishedAt"))
        quote = re.sub(r"\s+", " ", str(
            result.get("quote") or result.get("snippet") or "")).strip()
        if (when is None or not quote) and self.scrape is not None:
            try:
                page = self.scrape(result["url"])
            except Exception:
                page = None  # a failed scrape drops the item, loudly
            if isinstance(page, dict):
                when = when or _parse_date(page.get("date")
                                           or page.get("published_at"))
                raw = page.get("html") or page.get("text") or ""
                scraped = str(page.get("quote") or "").strip() \
                    or extract_quote(raw, name)
                when = when or extract_date(raw)
            elif page:
                when = when or extract_date(page)
                scraped = extract_quote(page, name)
            else:
                scraped = ""
            # A thin search snippet loses to a fuller scraped quote.
            if len(scraped) > len(quote):
                quote = scraped
        return when, quote[:500]

    def recent_posts(self, person, days=MAX_WINDOW_DAYS, now=None,
                     kinds=KINDS, company="", limit_per_kind=5):
        if self.search is None:
            raise WebLaneNotConfigured(
                "the web post lane needs a search transport; connect "
                "a search/scrape provider or use another posts lane")
        name = person_name_of(person)
        company = company or str(getattr(person, "company", "") or "")
        today = _parse_date(now) or datetime.now(timezone.utc).date()
        window = max(1, min(int(days), MAX_WINDOW_DAYS))
        since = today - timedelta(days=window)
        queries = build_queries(person, company=company)
        out, seen = [], set()
        for kind in kinds:
            if kind not in queries:
                continue
            for result in self.search(queries[kind],
                                      limit_per_kind) or []:
                if not isinstance(result, dict):
                    continue
                url = str(result.get("url") or result.get("link")
                          or "").strip()
                if not url or url in seen:
                    continue
                seen.add(url)
                when, quote = self._enrich(result, name)
                if when is None or when < since \
                        or when > today + timedelta(days=1):
                    continue  # recency must be shown, within window
                title = re.sub(r"\s+", " ", str(
                    result.get("title") or quote[:80] or url)).strip()
                item_kind = "company_news" if result.get("company_news") \
                    else classify_kind(url, title)
                out.append(PostItem(
                    kind=item_kind, title=title[:120], url=url,
                    date=when.isoformat(), quote=quote,
                    provider=PROVIDER_ID,
                    tier=TIER))
        out.sort(key=lambda p: p.date, reverse=True)
        return out
