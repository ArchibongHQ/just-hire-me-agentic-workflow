"""Queue triage counts that never double count (v0.4.6).

The board headline used to say "ready to submit: 24" when 17 of those
were deferred by the 5-per-hour-per-site cap, 5 waited on knockout
review, and the rest were blocked on writing, eligibility or a
duplicate. It also said "checklist blocked: 38" and "self-heal queue:
38" while heal only ever checked the ready-stage subset, so 14 blocked
packets at the needs-handoff stage were counted but never healed.

This module is the single counting rule both surfaces share:

- Every ready packet lands in exactly one bucket, so the buckets sum
  to the ready total. Only ``submittable_now`` headlines as ready.
- Needs-handoff roles are discarded, not parked (addendum): they
  leave every active queue, the heal queue no longer visits them,
  and sitting totals never count them. A role still sitting at the
  needs-handoff stage is counted once as a handoff-discard
  candidate, so the board can discard it with its reason. A count
  must never name a queue the healer does not actually visit.
- Caps-deferred ETA uses the real cap, 5 starts per hour per site,
  never the pass batch capacity (15 per 10 minutes reads as 90/h and
  was the old, wrong ETA basis). ``cap_frees_at`` is when the oldest
  start inside the rolling hour leaves the window.
- Movement is split honestly: ``applied_today`` counts confirmed
  applications today; ``attempts_started_today`` counts browser agents
  started today. The two were conflated under one "submissions today"
  label (72 starts against 30 applied on 11 Dec 2026).
- ``in_flight`` is submitting plus live-claimed, and every queue
  carries its oldest age and the reason it waits.

Pure functions over plain dicts. No network, no state, no approval:
counting never approves, submits, or waives anything.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from .handoff_discard import is_discarded, sitting_totals

HOST_CAP_PER_HOUR = 5

READY_STAGES = ("packet_approved", "packet_ready")
HEAL_STAGES = READY_STAGES  # handoff discards; never healed

# Failed checklist keys that mean "waits on the user", not the healer.
KNOCKOUT_KEYS = ("knockout", "screening", "knockout_preflight")
WRITING_KEYS = ("writing_compliance", "writing")
ELIGIBILITY_KEYS = ("eligibility", "country_eligibility")
DUPLICATE_KEYS = ("no_duplicate", "duplicate")
CAPS_KEYS = ("submission_caps", "caps", "rate_limit")


def _parse_dt(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(float(value), tz=timezone.utc)
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _host(job):
    host = str(job.get("host") or "").strip().lower()
    if host:
        return host.removeprefix("www.")
    url = job.get("jobUrl") or job.get("job_url") or job.get("apply_url") or ""
    return (urlparse(str(url)).hostname or "").lower().removeprefix("www.")


def _failed_keys(job, packet):
    keys = []
    for source in (job, packet or {}):
        for field in ("failedKeys", "failed_keys", "failedItems",
                      "failed_items"):
            for item in source.get(field) or []:
                keys.append(str(item).lower())
    return keys


def _has(keys, needles):
    return any(any(n in k for n in needles) for k in keys)


def _oldest_age_minutes(items, now):
    stamps = []
    for item in items:
        for field in ("queuedAt", "queued_at", "updatedAt", "updated_at",
                      "createdAt", "created_at", "decidedAt", "decided_at"):
            dt = _parse_dt(item.get(field))
            if dt is not None:
                stamps.append(dt)
                break
    if not stamps:
        return None
    return max(0, round((now - min(stamps)).total_seconds() / 60))


def _bucket(items, now, why):
    return {"count": len(items),
            "job_ids": [j.get("id") for j in items],
            "oldest_age_minutes": _oldest_age_minutes(items, now),
            "why": why}


# Failed keys no agent can heal. A packet blocked only by these
# waits on the user or the facts; requeueing it every pass is the
# stall this split ends. Mixed blocks still heal the healable part.
UNHEALABLE_KEYS = KNOCKOUT_KEYS + DUPLICATE_KEYS + ELIGIBILITY_KEYS
INACTIVE_PACKET_STATUSES = ("superseded", "discarded", "rejected")


def _unhealable_only(keys):
    return bool(keys) and all(
        any(n in k for n in UNHEALABLE_KEYS) for k in keys)


def waiting_candidates(jobs, packets):
    """Blocked ready packets waiting unhealable, never requeued."""
    job_by_id = {j.get("id"): j for j in jobs or []}
    out = []
    for packet in packets or []:
        if packet.get("status") in INACTIVE_PACKET_STATUSES:
            continue
        if packet.get("checklistPassed") is not False and \
                packet.get("checklist_passed") is not False:
            continue
        job = job_by_id.get(packet.get("jobId", packet.get("job_id")))
        if not job or job.get("workflowStage") not in HEAL_STAGES:
            continue
        if job.get("status") in ("applied", "discarded") \
                or is_discarded(job):
            continue
        if _unhealable_only(_failed_keys(job, packet)):
            out.append({"job": job, "packet": packet,
                        "stage": job.get("workflowStage")})
    return out


def heal_candidates(jobs, packets):
    """Blocked, unsent packets the healer must visit, ready stage.

    A packet counts when its checklist failed on a healable item
    and its job is at a ready stage. Blocks that are only knockout
    review, duplicate, or eligibility wait instead: they are not
    heal work and are never requeued pass after pass. Needs-handoff
    work is discarded, not healed. Submitted, applied and discarded
    work is history and is never rewritten.
    """
    job_by_id = {j.get("id"): j for j in jobs or []}
    out = []
    for packet in packets or []:
        if packet.get("status") in INACTIVE_PACKET_STATUSES:
            continue
        if packet.get("checklistPassed") is not False and \
                packet.get("checklist_passed") is not False:
            continue
        job = job_by_id.get(packet.get("jobId", packet.get("job_id")))
        if not job:
            continue
        if job.get("workflowStage") not in HEAL_STAGES:
            continue
        if job.get("status") in ("applied", "discarded") \
                or is_discarded(job):
            continue
        if _unhealable_only(_failed_keys(job, packet)):
            continue
        out.append({"job": job, "packet": packet,
                    "stage": job.get("workflowStage")})
    return out


def triage_queues(jobs, packets=(), attempts=(), *, now=None,
                  today=None):
    """Mutually exclusive queue counts plus movement, for one board.

    ``today`` is an ISO date string in the user's timezone; applied
    and attempt counts compare against it so the caller owns the
    timezone rule (Africa/Lagos on the live board).
    """
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    jobs = list(jobs or [])
    packet_by_job = {}
    jobs_with_packets = set()
    for packet in packets or []:
        owner = packet.get("jobId", packet.get("job_id"))
        jobs_with_packets.add(owner)
        if packet.get("status") in INACTIVE_PACKET_STATUSES:
            continue
        # Latest active packet wins; a superseded or discarded
        # packet never makes its job ready.
        packet_by_job[owner] = packet

    # Rolling-hour starts per host, for the caps bucket and its ETA.
    hour_ago = now_dt - timedelta(hours=1)
    starts_by_host = {}
    attempts_started_today = 0
    attempts_today = {"started": 0, "submitted": 0,
                      "blocked": 0, "failed": 0}
    for attempt in attempts or []:
        created = _parse_dt(attempt.get("createdAt")
                             or attempt.get("created_at"))
        if created is None:
            continue
        outcome = str(attempt.get("outcome") or "").lower()
        if today and created.date().isoformat() == today:
            if outcome == "started":
                attempts_started_today += 1
            if outcome in attempts_today:
                attempts_today[outcome] += 1
            elif outcome == "checklist_blocked":
                attempts_today["blocked"] += 1
        if outcome != "started":
            continue
        host = str(attempt.get("host") or "").lower().removeprefix("www.")
        if host and hour_ago <= created <= now_dt:
            starts_by_host.setdefault(host, []).append(created)
    for starts in starts_by_host.values():
        starts.sort()

    ready = [j for j in jobs
             if j.get("workflowStage") == "packet_approved"
             and j.get("status") == "approved"
             and not is_discarded(j)
             and not (j.get("id") in jobs_with_packets
                      and j.get("id") not in packet_by_job)]
    buckets = {name: [] for name in (
        "submittable_now", "caps_deferred", "knockout_awaiting_review",
        "writing_or_eligibility", "duplicate_blocked",
        "linkedin_hunt", "other_blocked")}
    for job in ready:
        keys = _failed_keys(job, packet_by_job.get(job.get("id")))
        host = _host(job)
        if _has(keys, DUPLICATE_KEYS):
            buckets["duplicate_blocked"].append(job)
        elif _has(keys, KNOCKOUT_KEYS) or job.get("knockoutNeedsReview"):
            buckets["knockout_awaiting_review"].append(job)
        elif _has(keys, WRITING_KEYS + ELIGIBILITY_KEYS):
            buckets["writing_or_eligibility"].append(job)
        elif host.endswith("linkedin.com"):
            buckets["linkedin_hunt"].append(job)
        elif _has(keys, CAPS_KEYS) or \
                len(starts_by_host.get(host, [])) >= HOST_CAP_PER_HOUR:
            buckets["caps_deferred"].append(job)
        elif keys:
            buckets["other_blocked"].append(job)
        else:
            buckets["submittable_now"].append(job)

    # Caps ETA from the cap itself: each site frees 5 slots an hour,
    # so a site with n deferred needs ceil(n / 5) hourly windows.
    caps_by_host = {}
    for job in buckets["caps_deferred"]:
        caps_by_host.setdefault(_host(job) or "unknown site", []).append(job)
    caps_hosts = []
    for host, host_jobs in sorted(caps_by_host.items()):
        starts = starts_by_host.get(host, [])
        frees_at = (starts[0] + timedelta(hours=1)) if starts else None
        windows = math.ceil(len(host_jobs) / HOST_CAP_PER_HOUR)
        caps_hosts.append({
            "host": host, "count": len(host_jobs),
            "cap_per_hour": HOST_CAP_PER_HOUR,
            "cap_frees_at": frees_at.isoformat() if frees_at else None,
            "eta_hours": windows,
            "why": (f"{len(host_jobs)} deferred at {host}: the cap is "
                    f"{HOST_CAP_PER_HOUR} starts per hour per site, so "
                    f"this site needs about {windows} hourly "
                    f"window{'s' if windows != 1 else ''} to clear."),
        })

    blocked = heal_candidates(jobs, packets)
    blocked_ready = [b for b in blocked if b["stage"] in READY_STAGES]
    waiting = waiting_candidates(jobs, packets)
    # Still parked at needs-handoff: discard candidates, counted
    # once here and nowhere in the active queues.
    handoff_candidates = [
        j for j in jobs
        if j.get("workflowStage") == "needs_handoff"
        and not is_discarded(j)]
    discarded_jobs = [j for j in jobs if is_discarded(j)]

    applied_today = 0
    for job in jobs:
        if job.get("status") != "applied" or is_discarded(job):
            continue
        applied_at = _parse_dt(job.get("appliedAt")
                                or job.get("applied_at")
                                or job.get("dateApplied"))
        if today and applied_at and \
                applied_at.date().isoformat() == today:
            applied_today += 1

    submitting = [j for j in jobs
                  if j.get("workflowStage") == "submitting"
                  and not is_discarded(j)]
    claimed = [j for j in jobs
               if (j.get("claimedNow") or j.get("claimed"))
               and not is_discarded(j)]
    in_flight_ids = {j.get("id") for j in submitting + claimed}

    why = {
        "submittable_now": "Passes the checklist on an external route "
                           "with cap room. The next pass starts these.",
        "caps_deferred": "Passing, but the site already took 5 starts "
                         "this hour. Retries automatically as the "
                         "rolling hour frees.",
        "knockout_awaiting_review": "A knockout question needs the "
                                    "user's review. Never guessed.",
        "writing_or_eligibility": "Writing or eligibility item failed. "
                                  "Self-heal rewords and rechecks; "
                                  "eligibility waits on the user.",
        "duplicate_blocked": "Looks like a duplicate of an application "
                             "already sent. Never applied twice.",
        "linkedin_hunt": "LinkedIn link only: external-link hunt runs, "
                         "nothing applies inside LinkedIn.",
        "other_blocked": "Checklist item failed; exact items on the "
                         "card, self-heal queue owns the retry.",
    }
    ready_buckets = {name: _bucket(items, now_dt, why[name])
                     for name, items in buckets.items()}
    ready_buckets["caps_deferred"]["hosts"] = caps_hosts
    ready_buckets["caps_deferred"]["eta_hours"] = max(
        (h["eta_hours"] for h in caps_hosts), default=0)

    return {
        "ready_total": len(ready),
        "ready": ready_buckets,
        "headline_ready": len(buckets["submittable_now"]),
        "checklist_blocked": {
            "total": len(blocked),
            "ready_stage": len(blocked_ready),
            "needs_handoff_stage": len(handoff_candidates),
            "why": "Ready-stage blocked packets heal. Needs-handoff "
                   "roles discard with their reason; they are not "
                   "checklist-blocked work waiting on anyone.",
        },
        "heal_queue": {
            "total": len(blocked),
            "ready_stage": len(blocked_ready),
            "needs_handoff_stage": 0,
            "waiting_unhealable": len(waiting),
            "waiting_job_ids": [w["job"].get("id") for w in waiting],
            "covers": "ready stage healable blocks only; "
                      "needs-handoff discards",
            "why": "Heal visits healable blocked packets at the "
                   "ready stage. Knockout review, duplicate and "
                   "eligibility blocks wait on the user or the "
                   "facts and are never requeued. Needs-handoff "
                   "roles are discarded, not healed or parked.",
        },
        "handoff_discard": {
            "total": len(handoff_candidates),
            "job_ids": [j.get("id") for j in handoff_candidates],
            "why": "Roles still at needs-handoff. Discard each with "
                   "its reason; out of every active queue, never "
                   "resubmitted, named in the digest.",
        },
        "discarded": {
            "total": len(discarded_jobs),
            "job_ids": [j.get("id") for j in discarded_jobs],
            "why": "Discarded needs-handoff records, kept with "
                   "their reasons. Never counted in sitting totals.",
        },
        "sitting_totals": sitting_totals([
            {**j, "workflow_stage": j.get("workflowStage")
             or j.get("workflow_stage")} for j in jobs]),
        "movement": {
            "applied_today": applied_today,
            "attempts_started_today": attempts_started_today,
            "attempts_today": attempts_today,
            "applied_total": sum(
                1 for j in jobs
                if j.get("status") == "applied"
                and not is_discarded(j)),
            "discarded_total": len(discarded_jobs),
            "in_flight": len(in_flight_ids),
            "submitting": len(submitting),
            "claimed_now": len(claimed),
            "why": "Applied today is confirmed applications. Attempts "
                   "started today is browser agents started. They are "
                   "different numbers and are labelled as such. "
                   "attempts_today splits today's attempts into "
                   "started, submitted, blocked and failed.",
        },
    }
