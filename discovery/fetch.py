"""Shared HTTP fetch for discovery adapters. Standard library only.

Terms-of-service posture, binding for every adapter in this package:

* Only public, unauthenticated board endpoints and feeds are fetched --
  the JSON/XML endpoints a board itself serves to anonymous visitors,
  or a feed the publisher offers for syndication.
* Rendered HTML pages are never scraped. If a source offers no public
  endpoint or feed, it is a manual/deep-link source in the registry,
  not a crawl target.
* No login, no cookies, no CAPTCHA solving, no apply automation.
  LinkedIn and Indeed are hunt-only: find the role, then find the
  external posting (see ``mirror.py``); never apply inside them.
* One request per board per scheduled run, with a timeout and a size
  cap. Cadence lives in ``scheduler.py``; do not tighten it to hammer
  a board.

User-Agent note: several public board endpoints answer ``403`` to the
default ``Python-urllib`` agent string while serving the same payload
to ordinary browsers. Adapters therefore send a real, current browser
User-Agent string by default. This is not a disguise for scraping --
the endpoints are public and the request rate is one board sweep per
cadence -- it is the difference between the endpoint working and not.
Operators who prefer to identify their own client can pass
``user_agent=`` to any fetch helper; some boards accept a descriptive
agent with a contact address just as happily.

Tests never touch the network: every fetch helper takes an injectable
``opener`` callable ``opener(request, timeout=...) -> response`` where
the response has ``read()`` and optionally ``status``/``headers``.
"""

from __future__ import annotations

import json
from urllib.request import Request, urlopen

# A real browser UA string; see the module docstring for why.
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_TIMEOUT_SECONDS = 30
DEFAULT_MAX_BYTES = 10 * 1024 * 1024


class FetchError(RuntimeError):
    """A fetch failed: HTTP error, oversize body, or bad payload."""


def build_request(url, *, method="GET", body=None, headers=None,
                  user_agent=None):
    """Build a urllib Request with the discovery headers applied."""
    final_headers = {
        "User-Agent": user_agent or DEFAULT_USER_AGENT,
        "Accept": "application/json, application/xml, text/xml, */*",
    }
    if headers:
        final_headers.update(headers)
    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            final_headers.setdefault("Content-Type", "application/json")
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = bytes(body)
    return Request(url, data=data, headers=final_headers, method=method)


def fetch_bytes(url, *, method="GET", body=None, headers=None,
                user_agent=None, timeout=DEFAULT_TIMEOUT_SECONDS,
                max_bytes=DEFAULT_MAX_BYTES, opener=None):
    """Fetch ``url`` and return the response body as bytes.

    ``opener`` is injectable for tests; the default is
    ``urllib.request.urlopen``. Raises :class:`FetchError` on HTTP
    errors and oversize bodies. Network errors propagate as
    ``urllib.error.URLError`` so callers can log them in source health.
    """
    request = build_request(url, method=method, body=body,
                            headers=headers, user_agent=user_agent)
    open_fn = opener or urlopen
    with open_fn(request, timeout=timeout) as response:
        status = getattr(response, "status", 200) or 200
        if status >= 400:
            raise FetchError(f"GET {url} returned HTTP {status}")
        payload = response.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise FetchError(
            f"response from {url} exceeds {max_bytes} bytes; refusing")
    return payload


def fetch_text(url, **kwargs):
    return fetch_bytes(url, **kwargs).decode("utf-8", errors="replace")


def fetch_json(url, **kwargs):
    text = fetch_text(url, **kwargs)
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise FetchError(f"response from {url} is not valid JSON: {exc}") \
            from exc
