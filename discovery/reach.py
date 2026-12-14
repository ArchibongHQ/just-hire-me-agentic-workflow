"""Phase 3 reach lanes: Reddit, GitHub, closed roles, calibration.

Terms checked live 14 Dec 2026. Reddit: unauthenticated JSON access
was shut down in May 2026; traffic without OAuth is blocked and API
use needs approval, so this lane is manual deep-link plus a parser
for payloads the user supplies (for example from their own approved
OAuth client). Nothing here fetches Reddit without credentials, and
every parsed job carries Reddit attribution. GitHub: the REST API
allows unauthenticated requests for public data at 60 requests per
hour per IP, so the keyless lane fetches public hiring issues at
sweep cadence and stops on rate-limit responses.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from urllib.parse import quote_plus, urlencode

from .canonical import make_job, normalise_workplace, strip_html
from .fetch import fetch_json


class TermsError(RuntimeError):
    """The source terms do not allow the requested access mode."""


# ------------------------------------------------------------------ Reddit

def reddit_deep_link(subreddit="forhire", query=""):
    sub = re.sub(r"[^A-Za-z0-9_]", "", str(subreddit or "forhire"))
    base = f"https://www.reddit.com/r/{sub}/"
    if query:
        return base + "search/?" + urlencode(
            {"q": query, "restrict_sr": "1", "sort": "new"})
    return base + "new/"


def parse_reddit(payload, *, subreddit=None, **_context):
    """Parse a Reddit listing payload the user supplied. Pure."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", "replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    children = (((payload or {}).get("data") or {}).get("children")
                or [])
    jobs = []
    for child in children:
        data = child.get("data") or {}
        title = str(data.get("title") or "").strip()
        if not title:
            continue
        title = re.sub(r"^\[(hiring|for hire)\]\s*", "", title,
                       flags=re.IGNORECASE)
        permalink = data.get("permalink") or ""
        attribution = ("https://www.reddit.com" + permalink
                       if permalink.startswith("/") else permalink)
        body = strip_html(data.get("selftext") or "")
        link = ""
        match = re.search(r"https?://[^\s<>\"')\]]+", body)
        if match and "reddit.com" not in match.group(0):
            link = match.group(0).rstrip(".,;")
        company = ""
        match = re.search(r",\s*([^,|]+)$", title)
        if match:
            company = match.group(1).strip()
            title = title[:match.start()].strip()
        jobs.append(make_job(
            source="reddit_jobs", source_family="community",
            publisher="Reddit", company=company, title=title,
            location="Remote" if "remote" in body.lower() else None,
            workplace_type=normalise_workplace(body),
            description=body, job_url=link or attribution,
            external_id=data.get("id"),
            date_posted=data.get("created_utc"),
            date_source="created_utc" if data.get("created_utc")
            else "unknown",
            provenance={
                "author": data.get("author"),
                "subreddit": data.get("subreddit") or subreddit,
                "attribution_url": attribution,
                "attribution": "Source: Reddit, "
                               f"u/{data.get('author') or 'unknown'}",
            }))
    return jobs


def fetch_reddit(config, **_kwargs):
    raise TermsError(
        "Reddit blocks unauthenticated API traffic and requires "
        "approved OAuth access. This lane is manual: open "
        + reddit_deep_link((config or {}).get("subreddit", "forhire"),
                           (config or {}).get("query", ""))
        + " and save findings, or supply a payload from your own "
          "approved OAuth client for parsing. Nothing is scraped.")


# ------------------------------------------------------------------ GitHub

def build_github_url(config):
    query = str((config or {}).get("query")
                or "product manager hiring").strip()
    search = f"{query} in:title,body label:hiring state:open"
    return ("https://api.github.com/search/issues?"
            + urlencode({"q": search, "sort": "created",
                         "order": "desc", "per_page": 50}))


def parse_github(payload, **_context):
    """Parse GitHub search-issues payload (public hiring issues)."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", "replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    jobs = []
    for item in (payload or {}).get("items") or []:
        title = re.sub(r"^(hiring[:\s-]*)+", "",
                       str(item.get("title") or "").strip(),
                       flags=re.IGNORECASE)
        if not title:
            continue
        repo = str(item.get("repository_url") or "")
        owner = repo.rstrip("/").split("/")[-2] if "/" in repo else ""
        body = strip_html(item.get("body") or "")
        jobs.append(make_job(
            source="github_jobs", source_family="community",
            publisher="GitHub", company=owner, title=title,
            location="Remote" if "remote" in body.lower() else None,
            workplace_type=normalise_workplace(body),
            description=body, job_url=item.get("html_url") or "",
            external_id=item.get("id"),
            date_posted=item.get("created_at"),
            date_source="created_at" if item.get("created_at")
            else "unknown",
            provenance={
                "author": (item.get("user") or {}).get("login"),
                "repository": repo,
                "labels": [label.get("name") for label in
                           item.get("labels") or []
                           if isinstance(label, dict)],
                "attribution": "Source: GitHub public issue",
            }))
    return jobs


def fetch_github(config, *, opener=None):
    """Keyless public fetch. 60 requests/hour/IP unauthenticated."""
    payload = fetch_json(
        build_github_url(config), opener=opener,
        headers={"Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28"},
        user_agent="just-hire-me-agentic-workflow (public data, "
                   "one sweep per cadence)")
    return parse_github(payload)


# ------------------------------------------------------- multi-city dedupe

def collapse_multicity(jobs):
    """One row per company+title, listing every city it appears in."""
    order, by_key = [], {}
    for job in jobs or []:
        key = ((job.get("company") or "").strip().casefold(),
               (job.get("title") or "").strip().casefold())
        if not key[0] or not key[1] or key not in by_key:
            row = dict(job)
            cities = []
            for city in (job.get("cities") or [job.get("location")]):
                if city and city not in cities:
                    cities.append(city)
            row["cities"] = cities
            if cities:
                row["location"] = "; ".join(cities)
            if key[0] and key[1]:
                by_key[key] = row
            order.append(row)
            continue
        row = by_key[key]
        for city in (job.get("cities") or [job.get("location")]):
            if city and city not in row["cities"]:
                row["cities"].append(city)
        row["location"] = "; ".join(row["cities"])
        row["also_posted"] = int(row.get("also_posted") or 0) + 1
    return order


# ------------------------------------------------------------ closed roles

def apply_sweep_presence(existing, seen_ids, *, now, sweep_id="",
                         source=None):
    """Two consecutive missed sweeps mark a role closed.

    Approval state (status, workflow_stage, decided_by) is never
    touched. Evidence names the sweeps that missed the role. A role
    seen again reopens and its miss counter resets.
    """
    seen = {str(item) for item in (seen_ids or [])}
    updated = []
    for job in existing or []:
        row = dict(job)
        if source and row.get("source") not in (None, source):
            updated.append(row)
            continue
        if str(row.get("id")) in seen:
            row["missed_sweeps"] = 0
            row["closed_at"] = None
            row["closed_evidence"] = None
            row["last_seen_sweep"] = sweep_id
        else:
            misses = int(row.get("missed_sweeps") or 0) + 1
            row["missed_sweeps"] = misses
            evidence = [e for e in str(
                row.get("closed_evidence") or "").split("; ") if e]
            evidence.append(f"missing in sweep {sweep_id or now}")
            row["closed_evidence"] = "; ".join(evidence[-4:])
            if misses >= 2 and not row.get("closed_at"):
                row["closed_at"] = now
        updated.append(row)
    return updated


# -------------------------------------------------------- source calibration

_POSITIVE = {"interview", "offer", "hired", "applied_reply"}
_NEGATIVE = {"rejection", "no_response", "ghosted", "scam"}
MIN_SAMPLE = 5
MAX_ADJUSTMENT = 5


def calibrate_sources(outcomes):
    """Per-source quality from outcomes. Bounded, labelled, honest.

    Adjustment is capped at 5 points and stays 0 until a source has
    at least MIN_SAMPLE scored outcomes. It reorders close calls
    only; it never overrides approval or the fit bar.
    """
    totals, positive = Counter(), Counter()
    for row in outcomes or []:
        source = str(row.get("source") or "unknown")
        outcome = str(row.get("outcome") or "").strip().lower()
        if outcome in _POSITIVE:
            totals[source] += 1
            positive[source] += 1
        elif outcome in _NEGATIVE:
            totals[source] += 1
    result = {}
    for source in sorted(totals):
        sample = totals[source]
        rate = positive[source] / sample if sample else 0.0
        if sample < MIN_SAMPLE:
            adjustment = 0
            label = (f"insufficient data ({sample} scored outcomes, "
                     f"need {MIN_SAMPLE}); no adjustment")
        else:
            adjustment = max(-MAX_ADJUSTMENT, min(
                MAX_ADJUSTMENT, round((rate - 0.5) * 10)))
            label = (f"{positive[source]}/{sample} positive outcomes; "
                     f"bounded adjustment {adjustment:+d}")
        result[source] = {
            "source": source, "sample": sample,
            "positive": positive[source],
            "positive_rate": round(rate, 3),
            "adjustment": adjustment, "label": label,
            "method": "bounded outcome rate, cap 5 points",
        }
    return result
