"""Community sources: the Hacker News "Who is hiring?" thread parser.

Once a month a "Ask HN: Who is hiring?" thread collects one top-level
comment per employer, conventionally formatted:

    Company Name | Role Title | Location | Remote | ...
    <p>Free-text description, links, how to apply...</p>

This module parses that thread from either public API shape:

* Algolia (``https://hn.algolia.com/api/v1/search`` with
  ``tags=comment,story_<id>``, or ``/items/<id>``), and
* the Firebase API item shape (``children`` with ``text``/``author``).

Parsing is deliberately loose -- these are human-written posts. The
first line is split on ``|`` for company/title/location, the first
external link becomes the job URL, and anything unparseable still
returns a job with the raw first line as its title rather than being
dropped silently. Details must be verified on the employer's page
before tailoring; the thread is a lead source, not a record.

YC Work at a Startup is the other community-adjacent source; it is a
manual/deep-link registry entry (see ``registry.yc_deep_link``)
because it offers no public endpoint for this use and scraping it is
out of bounds.
"""

from __future__ import annotations

import json
import re
from urllib.parse import urlencode

from .canonical import make_job, normalise_workplace, strip_html
from .fetch import fetch_json

_HIRING_TITLE_RE = re.compile(r"who is hiring", re.IGNORECASE)
_LINK_RE = re.compile(r'href="([^"]+)"')
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")


def is_hiring_thread(title):
    return bool(title and _HIRING_TITLE_RE.search(title))


def build_url(config):
    """Algolia search URL for a thread's top-level comments."""
    story_id = (config or {}).get("story_id")
    if not story_id:
        raise ValueError("hn_who_is_hiring config requires 'story_id'")
    query = urlencode({
        "tags": f"comment,story_{story_id}",
        "hitsPerPage": 1000,
    })
    return f"https://hn.algolia.com/api/v1/search?{query}"


def build_search_url(month_label=""):
    """Algolia URL to find the current thread (stories, newest first)."""
    query = urlencode({
        "query": f"Ask HN: Who is hiring? {month_label}".strip(),
        "tags": "story,author_whoishiring",
        "hitsPerPage": 5,
    })
    return f"https://hn.algolia.com/api/v1/search_by_date?{query}"


def _first_external_link(html_text):
    for href in _LINK_RE.findall(html_text or ""):
        if "news.ycombinator.com" not in href:
            return href
    for url in _URL_RE.findall(strip_html(html_text or "")):
        if "news.ycombinator.com" not in url:
            return url.rstrip(".,;")
    return ""


def _parse_comment(comment_id, author, html_text, created_at, story_id):
    text = strip_html(html_text or "")
    if not text:
        return None
    first_line = text.split("\n", 1)[0].strip()
    parts = [part.strip() for part in first_line.split("|") if part.strip()]
    company = parts[0] if parts else ""
    title = parts[1] if len(parts) > 1 else first_line
    location = None
    for part in parts[2:]:
        lowered = part.lower()
        if any(word in lowered for word in
               ("remote", "hybrid", "onsite", "on-site")) \
                or "," in part or len(part.split()) <= 3:
            location = part
            break
    job_url = _first_external_link(html_text)
    email_match = _EMAIL_RE.search(text)
    return make_job(
        source="hn_who_is_hiring", source_family="community",
        publisher="Hacker News",
        company=company,
        title=title,
        location=location,
        workplace_type=normalise_workplace(first_line, location),
        description=text,
        job_url=job_url,
        external_id=comment_id,
        date_posted=created_at,
        date_source="comment_created" if created_at else "unknown",
        provenance={
            "story_id": story_id,
            "author": author,
            "comment_url": (
                f"https://news.ycombinator.com/item?id={comment_id}"
                if comment_id else None),
            "contact_email": email_match.group(0) if email_match else None,
            "header_parts": parts,
        },
    )


def _parse_algolia_hits(hits, story_id):
    jobs = []
    for hit in hits or []:
        # Top-level comments only: parent is the story itself.
        parent = hit.get("parent_id")
        if story_id and parent is not None \
                and str(parent) != str(story_id):
            continue
        job = _parse_comment(
            hit.get("objectID"), hit.get("author"),
            hit.get("comment_text") or hit.get("story_text") or "",
            hit.get("created_at") or hit.get("created_at_i"),
            story_id)
        if job:
            jobs.append(job)
    return jobs


def _parse_firebase_item(item, story_id):
    jobs = []
    for child in (item or {}).get("children") or []:
        if child.get("deleted") or child.get("dead"):
            continue
        job = _parse_comment(
            child.get("id"), child.get("author"), child.get("text", ""),
            child.get("created_at") or child.get("time"), story_id)
        if job:
            jobs.append(job)
    return jobs


def parse(payload, *, story_id=None, **_context):
    """Parse an Algolia search/items payload or Firebase item payload."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if not isinstance(payload, dict):
        return []
    if "hits" in payload:
        return _parse_algolia_hits(payload.get("hits"), story_id)
    if "children" in payload:
        # Algolia /items/<id> nests comments under children with
        # "text"; Firebase uses the same key. Both parse the same way,
        # except Algolia children carry created_at as ISO text.
        return _parse_firebase_item(payload, story_id or payload.get("id"))
    return []


def fetch(config, *, opener=None, user_agent=None):
    payload = fetch_json(build_url(config), opener=opener,
                         user_agent=user_agent)
    return parse(payload, story_id=config.get("story_id"))
