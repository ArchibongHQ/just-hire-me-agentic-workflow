"""HarvestAPI LinkedIn profile posts via Apify (direct adapter).

Public posts only, read through a no-cookie actor: the user's own
LinkedIn session is never used, nothing is posted, liked, or messaged,
and private/non-public items are dropped. Only posts from the last
three months (90 days) are returned; undated items are dropped because
their recency cannot be shown.

The API key comes from the ``APIFY_API_KEY`` environment variable only.
Without it the adapter raises :class:`NotConnected` carrying the
connect link, so setup can show what the lane unlocks and wait --
other lanes keep running.

Transport is injectable for tests: a callable
``(method, url, headers, json_body, timeout) -> (status, payload)``
(or a plain payload). The default transport is stdlib ``urllib`` and
sends the key in an ``Authorization`` header, never in the URL.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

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


try:
    from providers.base import NotConnected  # noqa: F401
except Exception:
    try:
        from ..base import NotConnected  # noqa: F401
    except Exception:

        class NotConnected(RuntimeError):
            """Provider is not connected; carries the connect link."""

            def __init__(self, message, provider="", tier="",
                         connect_url="", key_env=""):
                super().__init__(message)
                self.provider = provider
                self.tier = tier
                self.connect_url = connect_url
                self.key_env = key_env


PROVIDER_ID = "apify_harvestapi_linkedin_posts"
TIER = "apify_direct"
ENV_VAR = "APIFY_API_KEY"
CONNECT_URL = "https://apify.com/harvestapi/linkedin-profile-posts"
ACTOR_ID = "harvestapi/linkedin-profile-posts"
MAX_WINDOW_DAYS = 90  # last three months, hard cap for this lane
API_BASE = "https://api.apify.com/v2"

_PROFILE_RE = re.compile(
    r"^https?://(?:[\w-]+\.)?linkedin\.com/in/[^/?#\s]+/?$", re.I)


class ApifyPostsError(RuntimeError):
    """The Apify run failed or returned an unusable payload."""


def _parse_date(value):
    """Best-effort date parse: date/datetime, ISO text, epoch s/ms."""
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
    if not text:
        return None
    iso = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(iso).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y",
                "%b %d, %Y", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _clean(text, limit=500):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."
    return text


def profile_url_of(person_or_url):
    """Extract a public LinkedIn profile URL from a person or string."""
    if isinstance(person_or_url, str):
        url = person_or_url.strip()
    else:
        url = ""
        for attr in ("linkedin_url", "profile_url", "linkedin", "url"):
            value = getattr(person_or_url, attr, "")
            if value:
                url = str(value).strip()
                break
    if not _PROFILE_RE.match(url):
        raise ValueError(
            "a public LinkedIn profile URL (linkedin.com/in/...) is "
            f"required; got {url!r}")
    return url.rstrip("/")


def build_actor_input(profile_url, max_posts=20, since=None):
    """Actor input: one public profile, capped, date-bounded."""
    payload = {
        "profileUrls": [profile_url],
        "maxPosts": int(max_posts),
        # No-cookie actor: no session cookie is ever supplied.
        "scrapeComments": False,
        "scrapeReactions": False,
    }
    if since is not None:
        payload["postedLimitDate"] = since.isoformat()
    return payload


# Fixture payload in the actor's dataset-item shape, for offline tests
# and contract checks. Dates are relative to a 2026-12-11 "today".
SAMPLE_FIXTURE = [
    {
        "text": "We cut onboarding time in half this quarter. "
                "The fix was boring: fewer steps, clearer owners.",
        "url": "https://www.linkedin.com/posts/example-onboarding",
        "postedAt": "2026-11-20T09:30:00Z",
        "author": {"profileUrl": "https://www.linkedin.com/in/example-exec"},
        "visibility": "public",
    },
    {
        "text": "Old post that falls outside the three-month window.",
        "url": "https://www.linkedin.com/posts/example-old",
        "postedAt": "2026-06-01T09:30:00Z",
        "author": {"profileUrl": "https://www.linkedin.com/in/example-exec"},
        "visibility": "public",
    },
    {
        "text": "Private item that must never be returned.",
        "url": "https://www.linkedin.com/posts/example-private",
        "postedAt": "2026-12-01T09:30:00Z",
        "author": {"profileUrl": "https://www.linkedin.com/in/example-exec"},
        "visibility": "private",
    },
]


def parse_items(payload, profile_url="", now=None, days=MAX_WINDOW_DAYS):
    """Dataset items -> PostItem list, public + in-window only."""
    today = _parse_date(now) or datetime.now(timezone.utc).date()
    window = max(1, min(int(days), MAX_WINDOW_DAYS))
    since = today - timedelta(days=window)
    if isinstance(payload, dict):
        items = payload.get("items") or payload.get("data") or []
    else:
        items = payload or []
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        visibility = str(item.get("visibility") or "").lower()
        if item.get("isPrivate") or visibility in (
                "private", "connections", "connections_only", "only_me"):
            continue  # public posts only
        author = item.get("author") or {}
        author_url = ""
        if isinstance(author, dict):
            author_url = str(author.get("profileUrl")
                             or author.get("url") or "").rstrip("/")
        if profile_url and author_url and \
                author_url.lower() != profile_url.rstrip("/").lower():
            continue  # someone else's post, not this person's words
        url = str(item.get("url") or item.get("postUrl")
                  or item.get("link") or "").strip()
        text = _clean(item.get("text") or item.get("content")
                      or item.get("postText") or item.get("quote") or "")
        when = _parse_date(item.get("postedAt") or item.get("date")
                           or item.get("publishedAt")
                           or item.get("postedDate")
                           or item.get("timestamp"))
        if not url or not text or when is None:
            continue  # no link, no words, or recency cannot be shown
        if when < since or when > today + timedelta(days=1):
            continue
        if url in seen:
            continue
        seen.add(url)
        title = _clean(item.get("title") or text.split(". ")[0], limit=90)
        out.append(PostItem(
            kind="linkedin", title=title, url=url, date=when.isoformat(),
            quote=text, provider=PROVIDER_ID, tier=TIER))
    out.sort(key=lambda p: p.date, reverse=True)
    return out


def _urllib_transport(method, url, headers, json_body, timeout):
    data = json.dumps(json_body).encode("utf-8") if json_body else None
    request = urllib.request.Request(url, data=data, method=method)
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    if data:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            return response.status, json.loads(body) if body else []
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return exc.code, json.loads(body)
        except ValueError:
            return exc.code, {"error": body[:500]}


class ApifyLinkedInPostsAdapter:
    """Recent public LinkedIn posts for one exec, via HarvestAPI."""

    provider_id = PROVIDER_ID
    tier = TIER
    connect_url = CONNECT_URL
    env_var = ENV_VAR

    def __init__(self, api_key=None, transport=None, actor_id=ACTOR_ID,
                 max_posts=20, timeout=30):
        self.api_key = api_key if api_key is not None \
            else os.environ.get(ENV_VAR, "")
        self.transport = transport or _urllib_transport
        self.actor_id = actor_id
        self.max_posts = max_posts
        self.timeout = timeout

    @classmethod
    def from_env(cls, transport=None, **kwargs):
        return cls(api_key=os.environ.get(ENV_VAR, ""),
                   transport=transport, **kwargs)

    @property
    def connected(self):
        return bool(self.api_key)

    def capability(self):
        return {
            "provider": PROVIDER_ID,
            "tier": TIER,
            "connected": self.connected,
            "env_var": ENV_VAR,
            "connect_url": CONNECT_URL,
            "unlocks": "public LinkedIn profile posts from the last "
                       "three months (no-cookie, read-only)",
            "cost_note": "per-result actor pricing; free monthly "
                         "credit may cover low volume",
        }

    def _require_key(self):
        if not self.api_key:
            raise NotConnected(
                f"{ENV_VAR} is not set. Connect Apify to unlock public "
                f"LinkedIn profile posts: {CONNECT_URL}",
                provider=PROVIDER_ID, tier=TIER,
                connect_url=CONNECT_URL, key_env=ENV_VAR)

    def recent_posts(self, person, days=MAX_WINDOW_DAYS, now=None):
        """Public posts from the last ``days`` (capped at 90)."""
        self._require_key()
        profile_url = profile_url_of(person)
        today = _parse_date(now) or datetime.now(timezone.utc).date()
        window = max(1, min(int(days), MAX_WINDOW_DAYS))
        since = today - timedelta(days=window)
        actor = self.actor_id.replace("/", "~")
        url = f"{API_BASE}/acts/{actor}/run-sync-get-dataset-items"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        body = build_actor_input(profile_url, self.max_posts, since)
        result = self.transport("POST", url, headers, body, self.timeout)
        status, payload = result if isinstance(result, tuple) \
            else (200, result)
        if status >= 400:
            raise ApifyPostsError(
                f"Apify actor run failed with status {status}")
        return parse_items(payload, profile_url=profile_url,
                           now=today, days=window)
