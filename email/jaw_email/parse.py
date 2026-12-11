"""Parse job-alert emails into role dicts. No network access here.

Role dict shape (the same shape discovery saves, plus email provenance):

    {
        "source": "email_imap",
        "alert_source": "linkedin" | "indeed" | "glassdoor" | "company"
                        | "generic",
        "company": str,
        "title": str,
        "location": str | None,
        "job_url": str,            # as found in the email
        "canonical_url": str,      # tracking parameters removed
        "date_posted": str | None,  # ISO date/datetime, real posting
                                   # date only; None means unknown
        "posted_date_hint": str | None,  # raw wording, e.g. "3 days ago"
        "ring": "ring1" | "ring2" | "ring3" | "unknown" | "stale",
        "message_id": str | None,
        "email_date": str | None,  # when the alert arrived; never used
                                   # as the posting date
    }

A relative hint such as "Posted 3 days ago" is a statement about the
posting date made in the alert, so it is resolved against the email
date and the raw wording is kept in ``posted_date_hint``. An alert with
no posting-date wording at all yields ``date_posted=None`` and ring
"unknown", however recent the email itself is.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from .rings import assign_ring

# ---------------------------------------------------------------- URLs

_TRACKING_PARAMS = {
    "trk", "trkinfo", "ref", "refid", "source", "campaign", "medium",
    "from", "tk", "vjk", "advn", "sjdu", "mo", "pos", "pub", "puid",
    "gclid", "fbclid", "mc_cid", "mc_eid", "lipi", "midtoken",
    "midsig", "eid", "otpToken", "recommendedFlavor", "refId",
}
_KEEP_PARAMS = {"jk", "joblistingid", "gh_jid", "lever-source"}
_JOB_URL_HINTS = (
    "/jobs/", "/job/", "viewjob", "/careers/", "/career/",
    "/positions/", "/position/", "/openings/", "/vacancies/",
    "/apply/", "jobs/view", "job-listing", "/listing/",
)
_NON_JOB_HINTS = (
    "unsubscribe", "/preferences", "/settings", "/help", "/privacy",
    "/terms", "email-preferences", "/notifications", "/login",
    "/signin", "/sign-in", "/password",
)
_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+")


def canonicalise_url(url):
    """Normalise a job URL for dedupe: drop tracking, keep identity."""
    if not url:
        return ""
    url = url.strip().rstrip(".,;")
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = re.sub(r"/+$", "", parsed.path or "")

    # LinkedIn job links carry the job id in the path; that id alone is
    # the identity, whatever tracking query arrived with it.
    match = re.search(r"/jobs/view/(\d+)", path)
    if "linkedin." in host and match:
        return f"https://www.linkedin.com/jobs/view/{match.group(1)}"

    kept = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=False):
        low = key.lower()
        if low.startswith("utm_") or key in _TRACKING_PARAMS:
            continue
        if "indeed." in host and low != "jk":
            continue
        if "glassdoor." in host and low not in _KEEP_PARAMS:
            continue
        kept.append((key, value))
    kept.sort()
    return urlunparse(
        ("https", host, path, "", urlencode(kept), "")
    )


def _is_job_url(url):
    low = url.lower()
    if any(hint in low for hint in _NON_JOB_HINTS):
        return False
    if any(hint in low for hint in _JOB_URL_HINTS):
        return True
    parsed = urlparse(low)
    query = dict(parse_qsl(parsed.query))
    return "jk" in query or "joblistingid" in query


# ------------------------------------------------------------ message io

def parse_eml_bytes(raw):
    """Parse raw .eml bytes into an email.message.EmailMessage."""
    return BytesParser(policy=policy.default).parsebytes(raw)


def load_eml_file(path):
    with open(path, "rb") as handle:
        return parse_eml_bytes(handle.read())


def load_mbox(path):
    """Load every message in an mbox file as EmailMessage objects."""
    import mailbox

    box = mailbox.mbox(path)
    try:
        return [parse_eml_bytes(msg.as_bytes()) for msg in box]
    finally:
        box.close()


def message_id(msg):
    value = msg.get("Message-ID") or msg.get("Message-Id")
    if value:
        return str(value).strip().strip("<>")
    # Fallback identity so dedupe still works on broken mail.
    seed = "|".join(
        str(msg.get(name) or "") for name in ("From", "Date", "Subject")
    )
    return "sha256:" + hashlib.sha256(seed.encode()).hexdigest()[:32]


def email_date(msg):
    raw = msg.get("Date")
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(str(raw))
    except (TypeError, ValueError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _header(msg, name):
    value = msg.get(name)
    return str(value).strip() if value else ""


class _TextExtractor(HTMLParser):
    """HTML to text, keeping link targets inline as 'text (url)'."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self._href = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
        if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.parts.append(f" ({self._href})")
            self._href = None
        if tag in ("p", "div", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def body_text(msg):
    """Best plain-text body: text/plain first, else stripped HTML."""
    plain, html = [], []
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        if part.get_content_maintype() == "multipart":
            continue
        try:
            content = part.get_content()
        except Exception:
            payload = part.get_payload(decode=True) or b""
            content = payload.decode("utf-8", "replace")
        if not isinstance(content, str):
            continue
        if part.get_content_type() == "text/plain":
            plain.append(content)
        elif part.get_content_type() == "text/html":
            extractor = _TextExtractor()
            extractor.feed(content)
            html.append("".join(extractor.parts))
    text = "\n".join(plain) if plain else "\n".join(html)
    return re.sub(r"[ \t]+", " ", text)


# --------------------------------------------------------- alert parsing

_ALERT_SUBJECT_HINTS = (
    "job alert", "jobs for you", "new jobs", "job matches",
    "jobs matching", "recommended jobs", "jobs you may",
    "new job", "job opening", "vacancies", "careers alert",
    "jobs in ", "hiring",
)
_ALERT_SENDERS = ("linkedin", "indeed", "glassdoor", "ziprecruiter",
                  "monster", "wellfound", "greenhouse", "lever",
                  "ashby", "workable", "smartrecruiters")
_NOISE_SUBJECT_HINTS = (
    "newsletter", "weekly digest", "your weekly", "tips for",
    "webinar", "course", "sale", "% off",
)


def alert_source(msg):
    sender = _header(msg, "From").lower()
    subject = _header(msg, "Subject").lower()
    for name in ("linkedin", "indeed", "glassdoor"):
        if name in sender or name in subject:
            return name
    if any(word in sender for word in ("careers", "jobs@", "recruit")):
        return "company"
    if any(hint in subject for hint in _ALERT_SUBJECT_HINTS):
        return "company"
    return "generic"


def is_job_alert(msg, text=None):
    """True when a message looks like a job alert, not noise.

    Confirmation and rejection mail is never an alert. A newsletter
    with no job links is dropped even if it mentions careers.
    """
    subject = _header(msg, "Subject").lower()
    sender = _header(msg, "From").lower()
    if text is None:
        text = body_text(msg)
    low = text.lower()
    if any(word in low for word in (
        "thank you for applying", "we have received your application",
        "your application has been received", "not moving forward",
        "decided to pursue other candidates",
    )):
        return False
    has_job_link = any(_is_job_url(u) for u in _URL_RE.findall(text))
    if not has_job_link:
        return False
    if any(hint in subject for hint in _NOISE_SUBJECT_HINTS) and not any(
        hint in subject for hint in _ALERT_SUBJECT_HINTS
    ):
        return False
    if any(name in sender for name in _ALERT_SENDERS):
        return True
    if any(hint in subject for hint in _ALERT_SUBJECT_HINTS):
        return True
    # Generic fallback: labelled job blocks with a job link.
    return bool(re.search(r"(?im)^\s*(job title|title)\s*:", text)
                and re.search(r"(?im)^\s*company\s*:", text))


_RELATIVE_RE = re.compile(
    r"(?:posted\s+)?(\d+)\s+(hour|day|week)s?\s+ago", re.I)
_POSTED_LABEL_RE = re.compile(
    r"posted(?:\s+on)?\s*[:\-]?\s*"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4}|"
    r"[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4})", re.I)
_POSTED_WORD_RE = re.compile(r"posted\s+(today|yesterday)", re.I)


def _parse_posted_hint(block, arrived):
    """Return (date_posted_iso_or_None, raw_hint_or_None) for a block.

    Only wording about the posting itself counts. The email date is
    used solely as the anchor for a relative hint ("3 days ago").
    """
    match = _POSTED_LABEL_RE.search(block)
    if match:
        raw = match.group(1)
        for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y",
                    "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y"):
            try:
                return datetime.strptime(raw, fmt).date().isoformat(), raw
            except ValueError:
                continue
        return None, raw
    match = _RELATIVE_RE.search(block)
    if match and arrived is not None:
        amount, unit = int(match.group(1)), match.group(2).lower()
        delta = {"hour": timedelta(hours=amount),
                 "day": timedelta(days=amount),
                 "week": timedelta(weeks=amount)}[unit]
        posted = arrived - delta
        if unit == "hour":
            return posted.isoformat(), match.group(0)
        return posted.date().isoformat(), match.group(0)
    match = _POSTED_WORD_RE.search(block)
    if match and arrived is not None:
        days = 0 if match.group(1).lower() == "today" else 1
        return (arrived - timedelta(days=days)).date().isoformat(), \
            match.group(0)
    return None, None


_LABEL_RE = re.compile(
    r"^\s*(job title|title|company|employer|location|posted|"
    r"apply|view job|job link|link)\s*:\s*(.+)$", re.I)
_SEPARATORS = (" \u00b7 ", " \u2022 ", " | ", " \u2014 ", " \u2013 ", " - ")


def _clean(value):
    value = re.sub(r"^[\s\-*•·>]+", "", value or "")
    return re.sub(r"\s+", " ", value).strip(" .")


def _split_company_location(line):
    for sep in _SEPARATORS:
        if sep in line:
            company, _, location = line.partition(sep)
            return _clean(company), _clean(location) or None
    return _clean(line), None


def _roles_from_labelled(lines, context):
    roles, current = [], {}
    for line in lines:
        match = _LABEL_RE.match(line)
        url_match = _URL_RE.search(line)
        if match:
            label, value = match.group(1).lower(), match.group(2).strip()
            if label in ("job title", "title"):
                if current.get("title"):
                    roles.append(current)
                    current = {}
                current["title"] = _clean(_URL_RE.sub("", value))
            elif label in ("company", "employer"):
                current["company"] = _clean(value)
            elif label == "location":
                current["location"] = _clean(value)
            elif label == "posted":
                current["posted_block"] = line
            if url_match and _is_job_url(url_match.group(0)):
                current["job_url"] = url_match.group(0).rstrip(".,;")
        elif url_match and _is_job_url(url_match.group(0)) \
                and current.get("title") and "job_url" not in current:
            current["job_url"] = url_match.group(0).rstrip(".,;")
    if current.get("title"):
        roles.append(current)
    return [r for r in roles if r.get("company") and r.get("job_url")]


def _roles_from_blocks(lines, context):
    """LinkedIn/Indeed/Glassdoor style: title, company line, link."""
    roles = []
    for index, line in enumerate(lines):
        urls = [u.rstrip(".,;") for u in _URL_RE.findall(line)
                if _is_job_url(u)]
        if not urls:
            continue
        # Look back over the few lines above the link for the title and
        # the company/location line, skipping posted-date wording.
        window = [ln for ln in lines[max(0, index - 4):index]
                  if ln and not _RELATIVE_RE.search(ln)
                  and not _POSTED_LABEL_RE.search(ln)
                  and not _URL_RE.search(ln)]
        # The link line itself may carry "Title (url)".
        link_text = _clean(_URL_RE.sub("", line).strip(" ()"))
        if link_text.lower().startswith(
                ("see all", "view all", "browse", "more jobs",
                 "manage", "unsubscribe")):
            continue
        if link_text and link_text.lower() not in (
                "view job", "apply", "apply now", "see job", "view"):
            window.append(link_text)
        if not window:
            continue
        title, company, location = None, None, None
        at_match = re.match(r"^(.+?)\s+at\s+(.+)$", window[-1], re.I)
        if len(window) >= 2:
            title = _clean(window[-2])
            company, location = _split_company_location(window[-1])
        elif at_match:
            title, company = _clean(at_match.group(1)), _clean(at_match.group(2))
        else:
            parts = re.split(r"\s[-\u2013\u2014|]\s", window[-1])
            if len(parts) >= 2:
                title, company = _clean(parts[0]), _clean(parts[1])
                location = _clean(parts[2]) if len(parts) > 2 else None
        if not title or not company:
            continue
        if title.lower() in ("view job", "apply now", "see all jobs"):
            continue
        block = "\n".join(lines[max(0, index - 4):index + 3])
        roles.append({
            "title": title, "company": company, "location": location,
            "job_url": urls[0], "posted_block": block,
        })
    return roles


def extract_roles(msg, now=None):
    """Extract role dicts from one alert message. [] for noise."""
    text = body_text(msg)
    if not is_job_alert(msg, text):
        return []
    arrived = email_date(msg)
    lines = [_clean(ln) if not _URL_RE.search(ln) else ln.strip()
             for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    context = {
        "alert_source": alert_source(msg),
        "message_id": message_id(msg),
        "email_date": arrived.isoformat() if arrived else None,
    }
    raw_roles = _roles_from_labelled(lines, context)
    if not raw_roles:
        raw_roles = _roles_from_blocks(lines, context)

    roles = []
    for raw in raw_roles:
        block = raw.get("posted_block") or ""
        date_posted, hint = _parse_posted_hint(block, arrived)
        if date_posted is None and hint is None:
            # The hint may sit just after the link; search the whole
            # message only when it holds a single role, so one role's
            # date is never lent to another.
            if len(raw_roles) == 1:
                date_posted, hint = _parse_posted_hint(text, arrived)
        roles.append({
            "source": "email_imap",
            "alert_source": context["alert_source"],
            "company": raw["company"],
            "title": raw["title"],
            "location": raw.get("location"),
            "job_url": raw["job_url"],
            "canonical_url": canonicalise_url(raw["job_url"]),
            "date_posted": date_posted,
            "posted_date_hint": hint,
            "ring": assign_ring(date_posted, now),
            "message_id": context["message_id"],
            "email_date": context["email_date"],
        })
    return roles


# ---------------------------------------------------------------- dedupe

def dedupe_messages(messages):
    """Drop repeat messages by Message-ID, keeping the first copy."""
    seen, kept = set(), []
    for msg in messages:
        key = message_id(msg)
        if key in seen:
            continue
        seen.add(key)
        kept.append(msg)
    return kept


def _norm(value):
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def dedupe_roles(roles):
    """Drop duplicate roles.

    A role is a duplicate when its company + title + canonical URL
    matches an earlier role, or when the same message repeats it.
    Two different roles in one alert share a message-id and are both
    kept, because their company/title/URL differ.
    """
    seen, kept = set(), []
    for role in roles:
        identity = (_norm(role.get("company")), _norm(role.get("title")),
                    role.get("canonical_url") or "")
        by_message = (role.get("message_id"),) + identity
        if identity in seen or by_message in seen:
            continue
        seen.add(identity)
        seen.add(by_message)
        kept.append(role)
    return kept


def scan_messages(messages, now=None, include_stale=False):
    """Offline scan: messages in, deduped role dicts out.

    Stale roles (posted over 30 days ago) are dropped unless
    ``include_stale`` is true, per the rulebook.
    """
    roles = []
    for msg in dedupe_messages(messages):
        roles.extend(extract_roles(msg, now=now))
    roles = dedupe_roles(roles)
    if not include_stale:
        roles = [r for r in roles if r["ring"] != "stale"]
    return roles
