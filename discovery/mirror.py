"""Easy Apply mirror hunt: find the external posting, never apply inside.

LinkedIn and Indeed are hunt-only. A role found there -- especially
one offering only in-platform "Easy Apply" -- is a lead, not an
application route. The same role almost always exists on the
employer's own ATS board, where applying is external and trackable.
This module plans that hunt and judges candidate URLs:

* ``plan_mirror_hunt(job)`` -- search queries (company + title scoped
  to known ATS domains, then unscoped) plus the rules of the hunt.
  The caller runs the searches; nothing here networks.
* ``classify_url(url)`` -- "official_ats" (a known board domain),
  "employer_site" (plausible careers page), "blocked" (a hunt-only
  or aggregator domain that must never receive the application), or
  "unknown".
* ``rank_mirror_candidates(job, urls)`` -- best external mirror first,
  blocked URLs excluded and reported separately.
* ``BLOCKED_APPLY_DOMAINS`` / ``is_blocked_apply_url(url)`` -- the
  blocked list: platforms where application automation and in-platform
  applying are forbidden by standing rule, whatever the listing says.

If no mirror exists, the honest outcome is recorded plainly -- "only
in-platform apply found" -- and the role stops there. The hunt never
falls back to applying inside the platform.
"""

from __future__ import annotations

import re
from urllib.parse import urlparse

# Domains that must never receive an application from this workflow.
# Hunt-only platforms and aggregators that interpose their own apply
# flow. Subdomains match too.
BLOCKED_APPLY_DOMAINS = (
    "linkedin.com",
    "indeed.com",
    "indeed.co.uk",
    "indeed.ca",
    "glassdoor.com",
    "glassdoor.co.uk",
    "ziprecruiter.com",
    "monster.com",
    "dice.com",
    "simplyhired.com",
    "talent.com",
    "jooble.org",
    "adzuna.com",
    "neuvoo.com",
    "careerbuilder.com",
    "snagajob.com",
)

# Official ATS board domains: a posting here is the employer's own.
OFFICIAL_ATS_DOMAINS = {
    "boards.greenhouse.io": "greenhouse",
    "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.ashbyhq.com": "ashby",
    "myworkdayjobs.com": "workday",
    "jobs.smartrecruiters.com": "smartrecruiters",
    "apply.workable.com": "workable",
    "recruitee.com": "recruitee",
    "jobs.personio.com": "personio",
    "jobs.personio.de": "personio",
    "breezy.hr": "breezy",
}

_CAREERS_PATH_HINTS = (
    "/careers", "/jobs", "/job/", "/positions", "/openings",
    "/vacancies", "/work-with-us", "/join-us",
)


def _host(url):
    return (urlparse(str(url or "")).hostname or "").lower()


def _domain_matches(host, domain):
    return host == domain or host.endswith("." + domain)


def is_blocked_apply_url(url):
    host = _host(url)
    return any(_domain_matches(host, domain)
               for domain in BLOCKED_APPLY_DOMAINS)


def classify_url(url):
    """Classify a candidate mirror URL. See module docstring."""
    host = _host(url)
    if not host:
        return {"kind": "unknown", "ats": None, "host": host,
                "reason": "not a URL"}
    if is_blocked_apply_url(url):
        return {"kind": "blocked", "ats": None, "host": host,
                "reason": "hunt-only/aggregator domain; never apply here"}
    for domain, ats in OFFICIAL_ATS_DOMAINS.items():
        if _domain_matches(host, domain):
            return {"kind": "official_ats", "ats": ats, "host": host,
                    "reason": f"employer's own {ats} board"}
    path = urlparse(str(url)).path.lower()
    if any(hint in path for hint in _CAREERS_PATH_HINTS) \
            or host.startswith(("careers.", "jobs.")):
        return {"kind": "employer_site", "ats": None, "host": host,
                "reason": "looks like an employer careers page"}
    return {"kind": "unknown", "ats": None, "host": host,
            "reason": "no board or careers signal; verify by hand"}


def _clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def plan_mirror_hunt(job):
    """Search plan to find the external posting for a hunt-only lead.

    ``job`` is a canonical job dict (or any dict with company/title).
    Returns queries in the order to try them, the blocked list to
    exclude, and the stop rule.
    """
    company = _clean(job.get("company"))
    title = _clean(job.get("title"))
    location = _clean(job.get("location"))
    queries = []
    for domain in ("boards.greenhouse.io", "jobs.lever.co",
                   "jobs.ashbyhq.com", "myworkdayjobs.com",
                   "jobs.smartrecruiters.com", "apply.workable.com",
                   "recruitee.com", "breezy.hr"):
        queries.append(f'site:{domain} "{company}" "{title}"')
    queries.append(f'"{company}" "{title}" careers apply')
    if location:
        queries.append(f'"{company}" "{title}" {location}')
    queries.append(f"{company} careers page jobs")
    return {
        "company": company,
        "title": title,
        "origin_url": job.get("job_url") or job.get("canonical_url"),
        "hunt_only": True,
        "queries": queries,
        "blocked_domains": list(BLOCKED_APPLY_DOMAINS),
        "rules": [
            "Apply only on the employer's own board or careers page.",
            "Never use Easy Apply or any in-platform application.",
            "Confirm company and title match before treating a "
            "candidate as the mirror; a similar title at a different "
            "company is a different role.",
            "Take the posting date from the mirror, not the "
            "hunt-only listing.",
            "If no external mirror exists, record 'only in-platform "
            "apply found' and stop. Do not fall back to applying "
            "inside the platform.",
        ],
    }


def _title_overlap(job_title, url):
    words = [w for w in re.findall(r"[a-z0-9]+", (job_title or "").lower())
             if len(w) > 2]
    if not words:
        return 0.0
    slug = urlparse(str(url)).path.lower()
    hits = sum(1 for word in words if word in slug)
    return hits / len(words)


def rank_mirror_candidates(job, urls):
    """Rank candidate URLs as external mirrors for ``job``.

    Returns ``{"candidates": [...], "blocked": [...]}``; each entry
    carries the URL, its classification, and a score. Blocked URLs are
    never candidates, however well they match.
    """
    kind_rank = {"official_ats": 3, "employer_site": 2, "unknown": 1}
    candidates = []
    blocked = []
    seen = set()
    for url in urls or []:
        if not url or url in seen:
            continue
        seen.add(url)
        classification = classify_url(url)
        entry = {
            "url": url,
            "kind": classification["kind"],
            "ats": classification["ats"],
            "reason": classification["reason"],
            "title_overlap": round(
                _title_overlap(job.get("title"), url), 3),
        }
        if classification["kind"] == "blocked":
            blocked.append(entry)
            continue
        entry["score"] = kind_rank[classification["kind"]] \
            + entry["title_overlap"]
        candidates.append(entry)
    candidates.sort(key=lambda e: -e["score"])
    return {"candidates": candidates, "blocked": blocked}
