"""Pre-tailoring safety checks: dedup, repost flag, liveness ladder.

Written for this project. Three rules hold everywhere here:

* A duplicate is proven by identity, in layers: canonical URL, then
  source plus external id, then company plus title plus location.
  Company plus title alone is only "possible": the same title in a
  new city is a distinct role until identity proves otherwise.
* A repost is a flag with reasons, never a gate. It informs ranking
  and ghost risk; it never blocks saving or applying by itself.
* Liveness closes a role only on positive evidence, rung by rung:
  recorded closure evidence, the employer board record, then the
  posting page. Unknown (a wall, a timeout, a login) closes nothing.
"""

from __future__ import annotations

from datetime import datetime, timezone

from . import reach
from .canonical import canonicalise_url, parse_datetime


def _norm(value):
    return " ".join(str(value or "").strip().casefold().split())


def _url_of(job):
    return canonicalise_url(
        job.get("canonical_url") or job.get("job_url")
        or job.get("apply_url") or job.get("url") or "")


def _source_of(job):
    source = _norm(job.get("source"))
    return source[4:] if source.startswith("ats:") else source


def repost_flag(candidate, existing):
    """Flag a likely repost of a known role. Never a gate."""
    reasons = []
    matched = None
    for job in existing or []:
        if _norm(job.get("company")) != _norm(candidate.get("company")) \
                or _norm(job.get("title")) != _norm(candidate.get("title")):
            continue
        if candidate.get("id") is not None \
                and job.get("id") == candidate.get("id"):
            continue
        matched = job
        cand_id = candidate.get("external_id")
        old_id = job.get("external_id")
        if cand_id and old_id and str(cand_id) != str(old_id):
            reasons.append(
                "same company and title under a different posting id")
        cand_url, old_url = _url_of(candidate), _url_of(job)
        if cand_url and old_url and cand_url != old_url:
            reasons.append("same company and title at a new posting URL")
        cand_date = parse_datetime(candidate.get("date_posted"))
        old_date = parse_datetime(job.get("date_posted")
                                  or job.get("posted_at"))
        if cand_date and old_date and cand_date > old_date:
            gap = (cand_date - old_date).days
            if gap >= 7:
                reasons.append(
                    f"posting date moved {gap} days after the known role")
        times = job.get("repost_count") or job.get("times_seen") or 0
        try:
            if int(times) >= 2:
                reasons.append(f"known role already seen {int(times)} times")
        except (TypeError, ValueError):
            pass
        if not reasons:
            reasons.append(
                "same company and title already known; check whether "
                "this is a repost or a second opening")
        break
    return {"flagged": bool(reasons), "gate": False,
            "reasons": reasons,
            "matched_job_id": matched.get("id") if matched else None}


def dedup_precheck(candidate, existing):
    """Layered duplicate check before tailoring or saving.

    Returns verdict duplicate, possible, or new, with the layer that
    decided it and the matched job id. Possible carries a repost
    flag; it is not a duplicate and must not be dropped as one.
    """
    cand_url = _url_of(candidate)
    cand_source = _source_of(candidate)
    cand_external = str(candidate.get("external_id") or "")
    for job in existing or []:
        if candidate.get("id") is not None \
                and job.get("id") == candidate.get("id"):
            continue
        if cand_url and cand_url == _url_of(job):
            return {"verdict": "duplicate", "layer": "canonical_url",
                    "matched_job_id": job.get("id"),
                    "reason": "canonical URL already on the board",
                    "repost": {"flagged": False, "gate": False,
                               "reasons": []}}
    for job in existing or []:
        if cand_external and cand_source \
                and cand_source == _source_of(job) \
                and cand_external == str(job.get("external_id") or ""):
            return {"verdict": "duplicate",
                    "layer": "source_external_id",
                    "matched_job_id": job.get("id"),
                    "reason": "same source posting id already known",
                    "repost": {"flagged": False, "gate": False,
                               "reasons": []}}
    company, title = _norm(candidate.get("company")), \
        _norm(candidate.get("title"))
    location = _norm(candidate.get("location"))
    possible = None
    for job in existing or []:
        if _norm(job.get("company")) != company \
                or _norm(job.get("title")) != title or not company:
            continue
        if location and location == _norm(job.get("location")):
            return {"verdict": "duplicate",
                    "layer": "company_title_location",
                    "matched_job_id": job.get("id"),
                    "reason": "same company, title, and location known",
                    "repost": repost_flag(candidate, [job])}
        possible = job
    if possible is not None:
        return {"verdict": "possible", "layer": "company_title",
                "matched_job_id": possible.get("id"),
                "reason": "same company and title, different or "
                          "unknown location; distinct until identity "
                          "proves otherwise",
                "repost": repost_flag(candidate, [possible])}
    return {"verdict": "new", "layer": None, "matched_job_id": None,
            "reason": "no known role matches",
            "repost": {"flagged": False, "gate": False, "reasons": []}}


def liveness_check(job, fetcher=None, now=None):
    """Liveness ladder for one role. Unknown never closes.

    Rung 1: recorded closure evidence stands until a recheck proves
    the role open again. Rung 2: the employer board record behind
    the posting URL, when the host is known. Rung 3: the posting
    page itself. Rungs 2 and 3 run through the positive-evidence
    checker in reach.py, which refuses private hosts and never
    fetches hunt-only platforms.
    """
    checked_at = now or datetime.now(timezone.utc).isoformat()
    if job.get("closed_at"):
        return {"job_id": job.get("id"), "verdict": "closed",
                "rung": "recorded_evidence", "closes_role": True,
                "checked_at": checked_at,
                "reason": job.get("closed_evidence")
                or f"closed at {job['closed_at']}"}
    result = reach.check_role_closed(job, fetcher=fetcher)
    url = result.get("url") or ""
    rung = "ats_record" if reach.ats_api_url(
        reach._role_url(job)) and url == reach.ats_api_url(
            reach._role_url(job)) else "posting_page"
    return {"job_id": job.get("id"), "verdict": result["verdict"],
            "rung": rung, "closes_role": result["verdict"] == "closed",
            "checked_at": checked_at, "reason": result["reason"],
            "url": url}
