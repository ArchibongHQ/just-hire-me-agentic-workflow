"""One-way Notion publish of tracker metadata (row 61).

Dry-run first, always: publish() defaults to dry_run=True and
returns the exact payloads it would send. A live run needs the
user's own Notion integration token, read at call time from the
environment or a secure-store callable. The token is never stored,
logged, or returned. Only tracker metadata travels: an allowlist
of fields, never resume or cover letter contents, never notes.
One-way only; nothing is read back into the tracker.
"""
from __future__ import annotations

import json
import os

NOTION_API = "https://api.notion.com/v1/pages"
NOTION_VERSION = "2022-06-28"

#: The only fields that may leave the machine, with Notion types.
METADATA_FIELDS = {
    "title": "title", "company": "rich_text", "status": "select",
    "stage": "select", "source": "select", "channel": "select",
    "applied_date": "date", "follow_up_date": "date",
    "apply_url": "url", "fit_score": "number",
    "salary": "rich_text", "location": "rich_text",
}


class NotionNotConfigured(Exception):
    """Live publish asked for, but no token or database is set."""


def metadata_record(row):
    """Allowlisted metadata from one tracker row, plus dropped keys."""
    record, dropped = {}, []
    for key, value in (row or {}).items():
        if key in METADATA_FIELDS:
            if value not in (None, ""):
                record[key] = value
        else:
            dropped.append(key)
    return record, sorted(dropped)


def page_payload(database_id, record):
    properties = {}
    for key, value in record.items():
        kind = METADATA_FIELDS[key]
        if kind == "title":
            properties[key] = {"title": [
                {"type": "text", "text": {"content": str(value)}}]}
        elif kind == "rich_text":
            properties[key] = {"rich_text": [
                {"type": "text", "text": {"content": str(value)}}]}
        elif kind == "select":
            properties[key] = {"select": {"name": str(value)}}
        elif kind == "date":
            properties[key] = {"date": {"start": str(value)}}
        elif kind == "url":
            properties[key] = {"url": str(value)}
        elif kind == "number":
            properties[key] = {"number": float(value)}
    return {"parent": {"database_id": database_id},
            "properties": properties}


def _urllib_transport(method, url, headers, body):
    import urllib.request
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method=method,
        headers={"Content-Type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def publish(rows, *, database_id="", dry_run=True, token=None,
            token_provider=None, env=None, transport=None):
    """Publish tracker metadata one-way. Dry-run unless told live.

    Returns {"dry_run", "pages", "dropped_keys", "payloads"} where
    pages counts created pages on a live run and payloads on a
    dry run. A live run without a token or database raises
    NotionNotConfigured and sends nothing.
    """
    records, dropped = [], set()
    for row in rows or []:
        record, keys = metadata_record(row)
        if record.get("title"):
            records.append(record)
        dropped.update(keys)
    payloads = [page_payload(database_id or "<database-id>", record)
                for record in records]
    if dry_run:
        return {"dry_run": True, "pages": len(payloads),
                "dropped_keys": sorted(dropped), "payloads": payloads}
    env = os.environ if env is None else env
    secret = token or (token_provider() if token_provider else None) \
        or env.get("NOTION_TOKEN")
    if not secret:
        raise NotionNotConfigured(
            "live Notion publish needs the user's integration token "
            "in secure storage (NOTION_TOKEN); nothing was sent")
    if not database_id:
        raise NotionNotConfigured(
            "live Notion publish needs a database id; nothing "
            "was sent")
    send = transport or _urllib_transport
    headers = {"Authorization": f"Bearer {secret}",
               "Notion-Version": NOTION_VERSION}
    created = []
    for payload in payloads:
        result = send("POST", NOTION_API, headers, payload)
        created.append({"id": result.get("id"),
                        "url": result.get("url")})
    return {"dry_run": False, "pages": len(created),
            "created": created, "dropped_keys": sorted(dropped),
            "payloads": payloads}
