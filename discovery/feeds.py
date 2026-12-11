"""Generic RSS 2.0 / Atom adapter for boards that offer a feed.

One adapter serves every named board feed: register the feed URL as a
source config (``feed_url``, plus optional ``company``/``publisher``
labels) and this module fetches and parses it. Only feeds a publisher
offers for syndication are used -- a feed is an invitation, a rendered
page is not, and this package never scrapes the latter.

Date rule: Atom ``published`` is preferred over ``updated``; RSS
``pubDate`` (or Dublin Core ``dc:date``) is the publication date. A
feed item with no date yields ``date_posted=None`` -- the fetch date
is never substituted.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from .canonical import make_job, strip_html
from .fetch import fetch_text

_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "dc": "http://purl.org/dc/elements/1.1/",
    "content": "http://purl.org/rss/1.0/modules/content/",
}


def build_url(config):
    feed_url = (config or {}).get("feed_url")
    if not feed_url:
        raise ValueError("rss config requires 'feed_url'")
    return str(feed_url).strip()


def _text(element, path):
    if element is None:
        return None
    found = element.find(path, _NS)
    if found is None or not (found.text or "").strip():
        return None
    return found.text.strip()


def _split_company_title(raw_title, default_company):
    """Many job feeds title items "Company: Role" or "Role at Company"."""
    title = (raw_title or "").strip()
    if default_company:
        return default_company, title
    match = re.match(r"^(.{2,60}?)\s*[:|\u2013-]\s+(.+)$", title)
    if match and len(match.group(1).split()) <= 6:
        return match.group(1).strip(), match.group(2).strip()
    match = re.match(r"^(.+?)\s+at\s+(.{2,60})$", title, re.IGNORECASE)
    if match:
        return match.group(2).strip(), match.group(1).strip()
    return "", title


def _parse_rss(root, *, company, publisher):
    channel = root.find("channel")
    if channel is None:
        return []
    feed_title = _text(channel, "title")
    jobs = []
    for item in channel.findall("item"):
        link = _text(item, "link") or ""
        guid = _text(item, "guid")
        if not link and guid and guid.startswith("http"):
            link = guid
        item_company, title = _split_company_title(
            _text(item, "title"), company)
        description = _text(item, "content:encoded") \
            or _text(item, "description") or ""
        date_posted = _text(item, "pubDate") or _text(item, "dc:date")
        jobs.append(make_job(
            source="rss", source_family="aggregator",
            publisher=publisher or feed_title,
            company=item_company or _text(item, "dc:creator") or "",
            title=title,
            location=_text(item, "location"),
            description=description,
            job_url=link,
            external_id=guid,
            date_posted=date_posted,
            date_source="pub_date" if date_posted else "unknown",
            provenance={"feed_title": feed_title,
                        "categories": [c.text for c in
                                       item.findall("category")
                                       if c.text]},
        ))
    return jobs


def _parse_atom(root, *, company, publisher):
    feed_title = _text(root, "atom:title")
    jobs = []
    for entry in root.findall("atom:entry", _NS):
        link = ""
        for link_el in entry.findall("atom:link", _NS):
            rel = link_el.get("rel") or "alternate"
            if rel == "alternate" and link_el.get("href"):
                link = link_el.get("href")
                break
            if not link and link_el.get("href"):
                link = link_el.get("href")
        item_company, title = _split_company_title(
            _text(entry, "atom:title"), company)
        author = _text(entry, "atom:author/atom:name")
        description = _text(entry, "atom:content") \
            or _text(entry, "atom:summary") or ""
        # published is first publication; updated is only an edit stamp.
        published = _text(entry, "atom:published")
        updated = _text(entry, "atom:updated")
        jobs.append(make_job(
            source="rss", source_family="aggregator",
            publisher=publisher or feed_title,
            company=item_company or author or "",
            title=title,
            description=strip_html(description),
            job_url=link,
            external_id=_text(entry, "atom:id"),
            date_posted=published or updated,
            date_updated=updated if published else None,
            date_source="published" if published else
            ("updated" if updated else "unknown"),
            provenance={"feed_title": feed_title, "format": "atom"},
        ))
    return jobs


def parse(payload, *, company="", publisher="", **_context):
    """Parse an RSS 2.0 or Atom document (str/bytes) to canonical jobs."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if not isinstance(payload, str) or not payload.strip():
        return []
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    tag = root.tag.rsplit("}", 1)[-1].lower()
    if tag == "feed":
        return _parse_atom(root, company=company, publisher=publisher)
    return _parse_rss(root, company=company, publisher=publisher)


def fetch(config, *, opener=None, user_agent=None):
    """Fetch one configured feed and parse it. Live path; tests use a
    fake ``opener``."""
    payload = fetch_text(build_url(config), opener=opener,
                         user_agent=user_agent)
    return parse(payload, company=config.get("company", ""),
                 publisher=config.get("publisher", ""))
