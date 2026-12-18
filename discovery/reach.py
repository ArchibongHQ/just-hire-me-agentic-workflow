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

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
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


# ------------------------------------------- positive-evidence closure
# A role closes only on positive evidence: the ATS record behind it
# answers 404, the apply page answers 404 or 410, or the page says in
# so many words that it is closed or filled. A timeout, a 403, a login
# wall or an unreadable page is unknown and writes nothing. Detection
# sets closed_at plus evidence only; status and the user decision are
# never rewritten. Every real request passes an SSRF guard, redirects
# included. LinkedIn is hunt-only and is never fetched here.

CLOSED_MARKERS = (
    r"no longer accepting (?:applications|candidates)",
    r"(?:this|the) (?:job|role|position|posting) (?:is |has been )?"
    r"no longer (?:available|open|posted|accepting)",
    r"(?:this )?(?:job|posting|position|role) (?:is |has been )?closed",
    r"applications? (?:are |is )?(?:now )?closed",
    r"position (?:has been )?filled",
    r"we are no longer (?:hiring|accepting)",
    r"(?:job|posting) (?:not found|expired|removed)",
    r"this (?:position|role) has been removed",
)
LOGIN_MARKERS = (
    r"you must (?:log|sign) in",
    r"(?:log|sign) in to (?:view|see) this (?:job|role|posting)",
    r"login required",
    r"sign in required",
)
CLOSED_STATUSES = (404, 410)
MAX_BODY = 400_000
_CLOSED_UA = "just-hire-me closed-role check (local board, one pass)"


def _ip_blocked(text):
    try:
        ip = ipaddress.ip_address(str(text))
    except ValueError:
        return False
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def safe_url(url):
    """Return the URL when it is a public http(s) page, else raise."""
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https"):
        raise ValueError("only http and https URLs are accepted")
    if not parsed.hostname:
        raise ValueError("URL has no host")
    if parsed.username or parsed.password:
        raise ValueError("credentials in the URL are refused")
    host = parsed.hostname.casefold()
    if host == "localhost" or host.endswith(".local") \
            or _ip_blocked(host):
        raise ValueError("refused: private or local host")
    try:
        infos = socket.getaddrinfo(
            host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror as exc:
        raise ValueError(f"refused: host does not resolve ({exc})")
    for info in infos:
        if _ip_blocked(info[4][0]):
            raise ValueError("refused: URL resolves to a private address")
    return url


class _GuardedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers,
                                        newurl)


_OPENER = urllib.request.build_opener(_GuardedRedirect)


def http_fetch(url, timeout=8.0):
    """Fetch one URL. Never raises for network trouble.

    Returns status, text, final URL and error. The caller decides
    whether the result is evidence of closure or just unknown.
    """
    try:
        safe_url(url)
    except ValueError as exc:
        return {"status": None, "text": "", "url": url,
                "error": str(exc)}
    request = urllib.request.Request(
        url, headers={"User-Agent": _CLOSED_UA,
                      "Accept": "text/html,application/json"})
    try:
        with _OPENER.open(request, timeout=timeout) as resp:
            raw = resp.read(MAX_BODY)
            return {"status": getattr(resp, "status", 200),
                    "text": raw.decode("utf-8", "ignore"),
                    "url": resp.geturl(), "error": None}
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(MAX_BODY).decode("utf-8", "ignore")
        except Exception:
            body = ""
        return {"status": exc.code, "text": body, "url": url,
                "error": None}
    except Exception as exc:  # timeout, DNS, TLS, redirect refusal
        return {"status": None, "text": "", "url": url,
                "error": f"{type(exc).__name__}: {exc}"}


_GREENHOUSE = re.compile(
    r"^(?:boards|job-boards)\.greenhouse\.io/([^/]+)/jobs/(\d+)", re.I)
_LEVER = re.compile(r"^jobs\.lever\.co/([^/]+)/([0-9a-f-]{16,})", re.I)
_SMART = re.compile(r"^jobs\.smartrecruiters\.com/([^/]+)/(\d+)", re.I)
_BAMBOO = re.compile(
    r"^([a-z0-9-]+)\.bamboohr\.com/careers/(\d+)", re.I)
_RIPPLING = re.compile(
    r"^ats\.rippling\.com/([^/]+)/jobs/([0-9a-f-]{8,})", re.I)



def ats_api_url(url):
    """Public ATS record for this role, when the host is known."""
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https"):
        return None
    target = f"{parsed.netloc}{parsed.path}"
    match = _GREENHOUSE.match(target)
    if match:
        org, job_id = match.groups()
        return (f"https://boards-api.greenhouse.io/v1/boards/{org}"
                f"/jobs/{job_id}")
    match = _LEVER.match(target)
    if match:
        org, posting = match.groups()
        return f"https://api.lever.co/v0/postings/{org}/{posting}"
    match = _SMART.match(target)
    if match:
        org, posting = match.groups()
        return (f"https://api.smartrecruiters.com/v1/companies/{org}"
                f"/postings/{posting}")
    match = _BAMBOO.match(target)
    if match:
        slug, posting = match.groups()
        return f"https://{slug}.bamboohr.com/careers/{posting}/detail"
    match = _RIPPLING.match(target)
    if match:
        slug, posting = match.groups()
        return ("https://api.rippling.com/platform/api/ats/v1/board/"
                f"{slug}/jobs/{posting}")
    return None


def _page_text(text):
    plain = re.sub(r"<[^>]+>", " ", str(text or ""))
    return re.sub(r"\s+", " ", plain).casefold()


def closed_marker(text):
    """The phrase that says the role is closed, or None."""
    haystack = _page_text(text)
    for pattern in CLOSED_MARKERS:
        match = re.search(pattern, haystack)
        if match:
            return match.group(0)
    return None


def classify_closed_response(status, text):
    """One response in words: closed, open, or unknown plus reason."""
    if status in CLOSED_STATUSES:
        return ("closed", f"the page answered HTTP {status}, so the "
                          "posting is gone")
    if status is None:
        return ("unknown", "the page could not be reached")
    if 200 <= int(status) < 300:
        haystack = _page_text(text)
        for pattern in LOGIN_MARKERS:
            if re.search(pattern, haystack):
                return ("unknown", "the page asks for a login; a wall "
                                   "is not proof of closure")
        marker = closed_marker(text)
        if marker:
            return ("closed", f'the page says "{marker}"')
        return ("open", f"the page is live (HTTP {status})")
    if status in (401, 403, 429):
        return ("unknown", f"the page refused the check (HTTP "
                           f"{status}); a wall is not proof of closure")
    return ("unknown", f"the page answered HTTP {status}")


def _role_url(job):
    return str(job.get("apply_url") or job.get("job_url")
               or job.get("canonical_url") or job.get("url") or "")


def check_role_closed(job, fetcher=None):
    """Check one role. Returns verdict, reason and the URL probed.

    ``fetcher`` is injectable for tests: fetcher(url) returns a dict
    with status, text and error. The default fetcher is SSRF guarded.
    """
    fetch = fetcher or http_fetch
    url = _role_url(job)
    base = {"job_id": job.get("id")}
    if not url:
        return {**base, "verdict": "unknown",
                "reason": "no apply or job URL on the role", "url": ""}
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").casefold()
    if "linkedin.com" in host:
        return {**base, "verdict": "unknown",
                "reason": "LinkedIn stays hunt-only; this check never "
                          "crawls it", "url": url}
    if parsed.scheme not in ("http", "https") or not host \
            or parsed.username or parsed.password \
            or host == "localhost" or host.endswith(".local") \
            or _ip_blocked(host):
        return {**base, "verdict": "unknown",
                "reason": "refused: private or local host", "url": url}
    probes = []
    api = ats_api_url(url)
    if api:
        probes.append(("ats", api))
    probes.append(("page", url))
    reasons = []
    for kind, probe in probes:
        try:
            result = fetch(probe) or {}
        except Exception as exc:  # timeout and friends: unknown
            reasons.append(f"{type(exc).__name__}: {exc}")
            continue
        if result.get("error"):
            reasons.append(str(result["error"]))
            continue
        status = result.get("status")
        verdict, reason = classify_closed_response(
            status, result.get("text") or "")
        if kind == "ats":
            if verdict == "closed":
                return {**base, "verdict": "closed",
                        "reason": "the employer's ATS no longer lists "
                                  f"this role (record answered HTTP "
                                  f"{status})", "url": probe}
            if verdict == "open":
                return {**base, "verdict": "open",
                        "reason": "the employer's ATS still lists "
                                  "this role", "url": probe}
            reasons.append(reason)
            continue
        if verdict in ("closed", "open"):
            return {**base, "verdict": verdict, "reason": reason,
                    "url": probe}
        reasons.append(reason)
    return {**base, "verdict": "unknown",
            "reason": "; ".join(r for r in reasons if r) or "no result",
            "url": url}


def detect_closed_roles(jobs, fetcher=None, now=None, limit=20,
                        dry_run=False, recheck_closed=False):
    """Check active roles and report positive-evidence closures.

    Pure: returns a report whose ``updates`` list carries the exact
    closed_at and closed_evidence writes for the caller to persist.
    Status is never in an update. Unknown writes nothing. A dry run
    reports findings with no updates. Evidence is additive and the
    earliest closed_at stands.
    """
    try:
        limit = max(1, min(50, int(limit)))
    except (TypeError, ValueError):
        limit = 20
    selected = []
    for job in jobs or []:
        if str(job.get("status")) not in ("pending", "approved"):
            continue
        if job.get("closed_at") and not recheck_closed:
            continue
        if not _role_url(job):
            continue
        selected.append(job)
        if len(selected) >= limit:
            break
    report = {"status": "ok", "checked": 0, "written": 0,
              "closed_count": 0, "closed": [], "reopened": [],
              "unknown": [], "open": [], "updates": [],
              "dry_run": bool(dry_run), "checked_at": now}
    for job in selected:
        result = check_role_closed(job, fetcher=fetcher)
        report["checked"] += 1
        label = {"job_id": job.get("id"), "company": job.get("company"),
                 "title": job.get("title"), "url": result.get("url"),
                 "reason": result.get("reason")}
        if result["verdict"] == "closed":
            report["closed"].append(label)
            report["closed_count"] += 1
            if not dry_run:
                evidence = [e for e in str(
                    job.get("closed_evidence") or "").split("; ") if e]
                note = (f"positive evidence {now}: {result['reason']} "
                        f"({result.get('url')})")
                if note not in evidence:
                    evidence.append(note)
                report["updates"].append({
                    "id": job.get("id"),
                    "closed_at": job.get("closed_at") or now,
                    "closed_evidence": "; ".join(evidence[-4:])})
        elif result["verdict"] == "open":
            report["open"].append(label)
            if job.get("closed_at"):
                report["reopened"].append(label)
                if not dry_run:
                    report["updates"].append({
                        "id": job.get("id"), "closed_at": None,
                        "closed_evidence": None, "missed_sweeps": 0})
        else:
            report["unknown"].append(label)
    report["written"] = len(report["updates"])
    if not selected:
        report["note"] = ("Nothing to check: no active role carries "
                          "an apply URL.")
    report["next_step"] = (
        "Findings only; nothing was written." if dry_run else
        "Closed roles leave the review queue and cannot be approved. "
        "They keep their record, status and reason.")
    return report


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
