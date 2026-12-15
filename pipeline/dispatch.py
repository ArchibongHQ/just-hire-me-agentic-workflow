"""One agent per application: per-application dispatch (v0.4.7).

Batch claiming is retired. Every approved application creates its own
dispatch task and agent record in the state store. This module is the
pure planner over those records:

- Concurrency is governed by a CPU and load cap. At most
  ``max_running`` application agents run at once. The default is the
  smaller of 5 and the CPU count, cut further when the 1-minute load
  average already exceeds the CPU count.
- The per-site cap still holds: at most 5 starts per hour per site.
  Applications past the cap stay queued with the wait reason and the
  time the oldest start leaves the rolling hour. They are never
  dropped, never failed for waiting, and never sent early.
- No duplicates: one dispatch record per job. Planning dedupes by
  job id, first record wins, and names the duplicates it refused.
- Reporting splits dispatched, running and queued, with wait
  reasons, so a headline never conflates them.

Pure functions over plain dicts. Planning never approves, submits, or
waives the 16-item checklist, the CAPTCHA stop, or LinkedIn
hunt-only. The runner still executes one application per agent task.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

try:
    from pipeline.email_code import submission_agent_instruction
    from pipeline.form_guide import form_guide_instruction
except ImportError:  # pipeline package imported as top-level modules
    from email_code import submission_agent_instruction
    from form_guide import form_guide_instruction

SITE_CAP_PER_HOUR = 5
MAX_RUNNING_CEILING = 5


def _parse_dt(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(float(value), tz=timezone.utc)
    else:
        try:
            dt = datetime.fromisoformat(
                str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def site_of(record):
    site = str(record.get("site") or record.get("host") or "")
    site = site.strip().lower().removeprefix("www.")
    if site:
        return site
    url = (record.get("apply_url") or record.get("job_url")
           or record.get("url") or "")
    host = (urlparse(str(url)).hostname or "").lower()
    return host.removeprefix("www.") or "unknown site"


def concurrency_cap(max_running=None, cpu_count=None, load1=None):
    """Governed concurrency: CPU count, load, and a hard ceiling."""
    cpus = int(cpu_count or os.cpu_count() or 1)
    cap = min(MAX_RUNNING_CEILING, max(1, cpus))
    if load1 is None:
        try:
            load1 = os.getloadavg()[0]
        except (OSError, AttributeError):
            load1 = 0.0
    if load1 and load1 > cpus:
        # Machine already saturated: run fewer agents, never zero.
        cap = max(1, cap // 2)
    if max_running is not None:
        cap = min(cap, max(1, int(max_running)))
    return {"max_running": cap, "cpu_count": cpus,
            "load1": round(float(load1 or 0), 2),
            "ceiling": MAX_RUNNING_CEILING}


def plan_dispatch(records, site_starts=None, *, now=None,
                  max_running=None, cpu_count=None, load1=None,
                  running=0):
    """Assign queued records to dispatched or queued, with reasons.

    ``site_starts`` maps site to start timestamps inside the rolling
    hour. ``running`` counts agents already running, which consume
    concurrency slots. Returns assignments plus a report that splits
    dispatched, running and queued.
    """
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    cap = concurrency_cap(max_running, cpu_count, load1)
    slots = max(0, cap["max_running"] - int(running or 0))
    starts = {}
    for site, stamps in (site_starts or {}).items():
        recent = sorted(
            dt for dt in (_parse_dt(s) for s in stamps or [])
            if dt is not None
            and now_dt - timedelta(hours=1) < dt <= now_dt)
        starts[str(site).lower().removeprefix("www.")] = recent

    seen = set()
    duplicates = []
    assignments = []
    dispatched = queued = waiting = 0
    wait_reasons = {}
    for record in records or []:
        job_id = record.get("job_id", record.get("id"))
        if job_id in seen:
            duplicates.append(job_id)
            continue
        seen.add(job_id)
        if record.get("status") == "waiting":
            # Unhealable block: marked waiting, never dispatched,
            # never requeued, no agent started for it.
            waiting += 1
            assignments.append({
                "job_id": job_id, "site": site_of(record),
                "status": "waiting",
                "wait_reason": record.get("wait_reason")
                or "waiting: unhealable block",
                "eta_at": None})
            continue
        if record.get("status") not in (None, "queued", "dispatched"):
            assignments.append({
                "job_id": job_id, "site": site_of(record),
                "status": record.get("status"),
                "wait_reason": record.get("wait_reason") or "",
                "eta_at": record.get("eta_at")})
            continue
        site = site_of(record)
        recent = starts.setdefault(site, [])
        if len(recent) >= SITE_CAP_PER_HOUR:
            frees = recent[0] + timedelta(hours=1)
            reason = (f"site cap: {SITE_CAP_PER_HOUR} starts per "
                      f"hour at {site}; next slot frees "
                      f"{frees.isoformat()}")
            assignments.append({
                "job_id": job_id, "site": site, "status": "queued",
                "wait_reason": reason, "eta_at": frees.isoformat()})
            queued += 1
            wait_reasons[reason.split(";")[0]] = \
                wait_reasons.get(reason.split(";")[0], 0) + 1
        elif slots <= 0:
            reason = ("concurrency cap: "
                      f"{cap['max_running']} application agents at "
                      "once (CPU and load governed); queued for the "
                      "next free agent")
            assignments.append({
                "job_id": job_id, "site": site, "status": "queued",
                "wait_reason": reason, "eta_at": None})
            queued += 1
            wait_reasons["concurrency cap"] = \
                wait_reasons.get("concurrency cap", 0) + 1
        else:
            slots -= 1
            recent.append(now_dt)
            assignments.append({
                "job_id": job_id, "site": site,
                "status": "dispatched",
                "wait_reason": "dispatched to its own agent",
                "agent_instruction": (
                    submission_agent_instruction(
                        site=site,
                        account_email=record.get("account_email"))
                    + "\n\n" + form_guide_instruction(
                        record.get("form_filling_guide"))),
                "eta_at": None})
            dispatched += 1
    return {
        "assignments": assignments,
        "report": {
            "total": len(seen),
            "dispatched": dispatched,
            "running": int(running or 0),
            "queued": queued,
            "waiting": waiting,
            "duplicates_refused": duplicates,
            "wait_reasons": wait_reasons,
            "concurrency": cap,
            "site_cap_per_hour": SITE_CAP_PER_HOUR,
        },
    }


def simulate_approvals(count=90, sites=("boards.example.com",),
                       **plan_kwargs):
    """Mock proof: N approvals, one dispatch record each, caps held.

    No real submissions. Records are plain dicts shaped like store
    dispatch rows. Returns the records and the plan.
    """
    records = []
    for index in range(int(count)):
        site = sites[index % len(sites)]
        records.append({
            "job_id": index + 1,
            "packet_id": index + 1,
            "kind": "application",
            "status": "queued",
            "site": site,
            "agent_id": f"agent-job-{index + 1}",
            "apply_url": f"https://{site}/apply/{index + 1}",
        })
    plan = plan_dispatch(records, **plan_kwargs)
    return {"records": records, "plan": plan}
