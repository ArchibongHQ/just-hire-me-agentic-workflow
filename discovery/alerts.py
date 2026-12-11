"""Google Alerts email parser.

The user creates alerts (for example ``"product manager" remote`` or
a target company name) at google.com/alerts; Google emails new
matches. This parser turns one such email into canonical job leads.

Honest limits, by design:

* An alert result is a *lead*, not a posting. It carries a title, a
  snippet, and a link -- no reliable company, location, or posting
  date. ``date_posted`` is therefore always None here and the email
  date is kept only in provenance. The real posting date comes from
  following the link to the employer's page, never from the alert.
* Result links arrive wrapped (``google.com/url?...&url=<target>``);
  they are unwrapped to the target. Google's own settings/unsubscribe
  links are dropped.
* If the target is a hunt-only platform, the lead is marked
  ``hunt_only`` so the mirror hunt runs before anything else.

Input is raw email bytes/text or an ``email.message.Message`` -- the
mailbox fetching itself belongs to the email lane; this module only
parses what it is handed, so tests use fixtures and no network.
"""

from __future__ import annotations

import re
from email import policy
from email.parser import BytesParser, Parser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

from .canonical import canonicalise_url, make_job, strip_html
from .mirror import is_blocked_apply_url

_SUBJECT_RE = re.compile(r"google alert\s*[-\u2013:]\s*(.+)$", re.IGNORECASE)
_SKIP_HINTS = (
    "google.com/alerts", "google.com/preferences", "unsubscribe",
    "support.google.com", "accounts.google.com", "myaccount.google.com",
    "google.com/search",
)


def is_google_alert(message):
    subject = str(message.get("Subject") or "")
    sender = str(message.get("From") or "").lower()
    return bool(_SUBJECT_RE.search(subject)) \
        or "googlealerts" in sender.replace("-", "").replace("_", "")


def alert_query(message):
    match = _SUBJECT_RE.search(str(message.get("Subject") or ""))
    return match.group(1).strip() if match else None


def unwrap_google_redirect(url):
    """google.com/url?...&url=<target> (or q=) -> target; else as-is."""
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    if "google." in host and parsed.path.startswith("/url"):
        params = parse_qs(parsed.query)
        for key in ("url", "q"):
            if params.get(key):
                return unquote(params[key][0])
    return str(url or "")


class _LinkExtractor(HTMLParser):
    """Collect (href, anchor text) pairs in document order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self._href = None
        self._text = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append(
                (self._href, " ".join("".join(self._text).split())))
            self._href = None
            self._text = []


def _body_parts(message):
    html_body = ""
    text_body = ""
    if message.is_multipart():
        for part in message.walk():
            content_type = part.get_content_type()
            if content_type not in ("text/html", "text/plain"):
                continue
            try:
                payload = part.get_content()
            except Exception:
                payload = part.get_payload(decode=True) or b""
                if isinstance(payload, bytes):
                    payload = payload.decode("utf-8", errors="replace")
            if content_type == "text/html" and not html_body:
                html_body = str(payload)
            elif content_type == "text/plain" and not text_body:
                text_body = str(payload)
    else:
        try:
            payload = message.get_content()
        except Exception:
            payload = message.get_payload(decode=True) or b""
            if isinstance(payload, bytes):
                payload = payload.decode("utf-8", errors="replace")
        if message.get_content_type() == "text/html":
            html_body = str(payload)
        else:
            text_body = str(payload)
    return html_body, text_body


def _email_date(message):
    raw = message.get("Date")
    if not raw:
        return None
    try:
        moment = parsedate_to_datetime(str(raw))
    except (TypeError, ValueError):
        return None
    return moment.isoformat() if moment else None


def _usable(url):
    if not url or not url.startswith("http"):
        return False
    lowered = url.lower()
    return not any(hint in lowered for hint in _SKIP_HINTS)


def parse_google_alert(message):
    """Parse one Google Alerts email into canonical job leads.

    Accepts bytes, str, or an ``email.message.Message``. Returns []
    for non-alert mail rather than guessing.
    """
    if isinstance(message, (bytes, bytearray)):
        message = BytesParser(policy=policy.default).parsebytes(
            bytes(message))
    elif isinstance(message, str):
        message = Parser(policy=policy.default).parsestr(message)
    if not is_google_alert(message):
        return []

    query = alert_query(message)
    email_date = _email_date(message)
    html_body, text_body = _body_parts(message)

    results = []  # (url, title)
    if html_body:
        extractor = _LinkExtractor()
        extractor.feed(html_body)
        for href, anchor_text in extractor.links:
            url = unwrap_google_redirect(href)
            if _usable(url) and anchor_text:
                results.append((url, anchor_text))
    if not results and text_body:
        # Plain-text alerts: title line, then the URL on its own line
        # (often still wrapped). Pair each URL with the line above it.
        lines = [line.strip() for line in text_body.splitlines()]
        for index, line in enumerate(lines):
            match = re.search(r"https?://[^\s<>\"')\]]+", line)
            if not match:
                continue
            url = unwrap_google_redirect(match.group(0).rstrip(".,;"))
            if not _usable(url):
                continue
            title = ""
            for previous in range(index - 1, -1, -1):
                if lines[previous]:
                    title = lines[previous]
                    break
            results.append((url, title))

    jobs = []
    seen = set()
    for url, title in results:
        canonical = canonicalise_url(url)
        if canonical in seen:
            continue
        seen.add(canonical)
        jobs.append(make_job(
            source="google_alerts", source_family="email_alert",
            publisher="Google Alerts",
            company="",
            title=strip_html(title),
            job_url=url,
            # The alert states no posting date. Never substitute the
            # email date: follow the link and take the real date.
            date_posted=None,
            date_source="unknown",
            hunt_only=is_blocked_apply_url(url),
            provenance={
                "alert_query": query,
                "email_date": email_date,
                "needs_posting_date": True,
            },
        ))
    return jobs


# Registry-contract aliases: alerts arrive by email, so there is no
# URL to build; parse() is the entry point.
def parse(payload, **_context):
    return parse_google_alert(payload)
