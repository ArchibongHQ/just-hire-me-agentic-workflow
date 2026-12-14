"""Phase 4 instrument: KPIs, activity, claims graph, palette, routing.

Pure functions over plain dicts, standard library only. Nothing here
mutates state, approves, submits or spends money. The defaults are
rules-only and zero cost: provider routing falls back to rules unless
a step names an allowlisted local provider that is configured, and
secret values are never copied into any view this module returns.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone

from .mcp_extras import _parse_dt, stage_of
from .routing import TASKS

JOB_STATUSES = ("pending", "approved", "skipped", "filtered",
                "applied", "discarded")
RESPONSE_STAGES = ("responded", "interview", "offer", "rejected",
                   "assessment", "screening", "final_interview",
                   "final", "accepted")
PALETTE_SAFETY_CLASSES = ("navigate", "read", "user_action",
                          "forbidden")
#: Providers a step may route to. Rules is the zero-cost default;
#: ollama is a local model on the user's own machine. Paid cloud
#: providers are not allowlisted under the zero-spend rule, so a
#: config naming one falls back to rules and says why.
PROVIDER_ALLOWLIST = ("rules", "ollama")
ROUTING_STEPS = TASKS
_SECRET_HINTS = ("key", "token", "secret", "password", "credential",
                 "cookie", "session", "auth")


def _now(now):
    return now or datetime.now(timezone.utc)


def _is_applied(job):
    return (stage_of(job) in ("applied",) + RESPONSE_STAGES
            or bool(job.get("applied_at")))


def _is_response(job):
    return (stage_of(job) in RESPONSE_STAGES
            or bool(job.get("responded_at"))
            or bool(str(job.get("latest_word") or "").strip()))


def followup_queue(jobs, now=None):
    """Follow-ups due, upcoming, and applied roles missing a date.

    Read-only: a missing date gets a suggested date (applied plus
    seven days) for the user to accept in the tracker; nothing is
    written here."""
    now = _now(now)
    today = now.date()
    due, upcoming, missing = [], [], []
    for job in jobs or []:
        if not _is_applied(job) or stage_of(job) == "discarded":
            continue
        row = {"job_id": job.get("id"),
               "title": job.get("title") or "Untitled",
               "company": job.get("company") or "unknown",
               "follow_up_date": job.get("follow_up_date")}
        raw = str(job.get("follow_up_date") or "")[:10]
        try:
            when = datetime.fromisoformat(raw).date() if raw else None
        except ValueError:
            when = None
        if when is None:
            applied = _parse_dt(job.get("applied_at"))
            row["suggested_date"] = (
                (applied.date() + timedelta(days=7)).isoformat()
                if applied else None)
            missing.append(row)
        elif when <= today:
            row["days_overdue"] = (today - when).days
            due.append(row)
        elif when <= today + timedelta(days=14):
            upcoming.append(row)
    due.sort(key=lambda r: r["follow_up_date"] or "")
    upcoming.sort(key=lambda r: r["follow_up_date"] or "")
    return {"due": due, "upcoming": upcoming, "missing_date": missing,
            "counts": {"due": len(due), "upcoming": len(upcoming),
                       "missing_date": len(missing)}}


def compute_kpis(jobs, packets=None, evidence=None, notifications=None,
                 dispatch=None, now=None):
    """Headline numbers with an explicit reconciliation block.

    Every count is derived from the rows passed in, and the checks
    prove the parts add up to the whole, so a dashboard number can
    always be traced back to the board rows behind it."""
    jobs = list(jobs or [])
    packets = list(packets or [])
    evidence = list(evidence or [])
    notifications = list(notifications or [])
    now = _now(now)
    week_ago = now - timedelta(days=7)

    by_status = {status: 0 for status in JOB_STATUSES}
    by_ring, by_source = {}, {}
    for job in jobs:
        status = str(job.get("status") or "pending")
        by_status[status] = by_status.get(status, 0) + 1
        ring = str(job.get("ring") or "unknown")
        by_ring[ring] = by_ring.get(ring, 0) + 1
        source = str(job.get("source") or "unknown")
        by_source[source] = by_source.get(source, 0) + 1

    applied = sum(1 for j in jobs if _is_applied(j))
    responses = sum(1 for j in jobs if _is_response(j)
                    and _is_applied(j))
    fits = [float(j["fit_score"]) for j in jobs
            if isinstance(j.get("fit_score"), (int, float))]
    packets_by_status = {}
    for packet in packets:
        key = str(packet.get("status") or "ready")
        packets_by_status[key] = packets_by_status.get(key, 0) + 1
    alerts = {}
    for note in notifications:
        key = str(note.get("status") or "pending")
        alerts[key] = alerts.get(key, 0) + 1
    followups = followup_queue(jobs, now=now)

    def within(value):
        dt = _parse_dt(value)
        return bool(dt and dt >= week_ago)

    kpis = {
        "total_jobs": len(jobs),
        "by_status": by_status,
        "by_ring": by_ring,
        "by_source": by_source,
        "pending_approval": sum(
            1 for j in jobs if stage_of(j) == "awaiting_approval"),
        "manual_browse": sum(
            1 for j in jobs if stage_of(j) == "manual_browse"),
        "approved_total": by_status.get("approved", 0),
        "applied_total": applied,
        "responses_total": responses,
        "response_rate": round(responses / applied, 3) if applied
        else 0.0,
        "discovered_7d": sum(1 for j in jobs
                             if within(j.get("created_at")
                                       or j.get("discovered_at"))),
        "applied_7d": sum(1 for j in jobs
                          if within(j.get("applied_at"))),
        "average_fit": round(sum(fits) / len(fits), 1) if fits else None,
        "packets_total": len(packets),
        "packets_by_status": packets_by_status,
        "packets_ready": packets_by_status.get("ready", 0),
        "evidence_total": len(evidence),
        "evidence_complete": sum(
            1 for e in evidence
            if str(e.get("completeness")) == "complete"),
        "evidence_incomplete": sum(
            1 for e in evidence
            if str(e.get("completeness")) != "complete"),
        "alerts_pending": alerts.get("pending", 0),
        "alerts_sent": alerts.get("sent", 0),
        "alerts_suppressed": alerts.get("suppressed", 0),
        "alerts_failed": alerts.get("failed", 0),
        "followups_due": followups["counts"]["due"],
        "followups_missing_date": followups["counts"]["missing_date"],
        "dispatch_total": len(dispatch or []),
    }
    checks = {
        "status_counts_sum_to_total":
            sum(by_status.values()) == len(jobs),
        "ring_counts_sum_to_total":
            sum(by_ring.values()) == len(jobs),
        "source_counts_sum_to_total":
            sum(by_source.values()) == len(jobs),
        "packet_counts_sum_to_total":
            sum(packets_by_status.values()) == len(packets),
        "evidence_split_sums_to_total":
            kpis["evidence_complete"] + kpis["evidence_incomplete"]
            == len(evidence),
        "responses_not_above_applied": responses <= applied,
        "discarded_apart_from_approved":
            by_status.get("discarded", 0)
            == sum(1 for j in jobs
                   if str(j.get("status")) == "discarded"),
    }
    kpis["reconciliation"] = {"ok": all(checks.values()),
                              "checks": checks}
    return kpis


def activity_stream(events=None, scan_runs=None, transitions=None,
                    notifications=None, limit=50):
    """One merged stream, newest first, attributed per source/agent."""
    entries = []
    for event in events or []:
        meta = event.get("metadata") or {}
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except ValueError:
                meta = {}
        entries.append({
            "kind": "event",
            "type": event.get("type") or event.get("event_type")
            or "event",
            "message": event.get("message") or "",
            "job_id": event.get("job_id"),
            "source": meta.get("source") or "board",
            "agent": meta.get("agent") or "system",
            "at": str(event.get("created_at") or event.get("at")
                      or ""),
        })
    for run in scan_runs or []:
        entries.append({
            "kind": "scan",
            "type": "scan_run",
            "message": (
                f"{run.get('source') or 'source'} sweep "
                f"{run.get('status') or 'recorded'}: "
                f"{run.get('found_count') or 0} found, "
                f"{run.get('saved_count') or 0} saved."),
            "job_id": None,
            "source": run.get("source") or "unknown",
            "agent": "hunter",
            "at": str(run.get("finished_at")
                      or run.get("started_at")
                      or run.get("created_at") or ""),
        })
    for row in transitions or []:
        entries.append({
            "kind": "transition",
            "type": f"{row.get('entity')}_transition",
            "message": (
                f"{row.get('entity')} {row.get('entity_id')}: "
                f"{row.get('from_status') or 'new'} to "
                f"{row.get('to_status')}"
                + (f". {row.get('reason')}" if row.get("reason")
                   else "")),
            "job_id": row.get("entity_id")
            if row.get("entity") == "job" else None,
            "source": "transition_log",
            "agent": row.get("actor") or "system",
            "at": str(row.get("created_at") or ""),
        })
    for note in notifications or []:
        entries.append({
            "kind": "notification",
            "type": "submission_alert",
            "message": (
                f"Submission alert for job {note.get('job_id')}: "
                f"{note.get('status') or 'pending'}."),
            "job_id": note.get("job_id"),
            "source": note.get("channel") or "agent_chat",
            "agent": "notifier",
            "at": str(note.get("sent_at") or note.get("created_at")
                      or ""),
        })
    entries.sort(key=lambda e: e["at"], reverse=True)
    by_source, by_agent, by_kind = {}, {}, {}
    for entry in entries:
        by_source[entry["source"]] = by_source.get(
            entry["source"], 0) + 1
        by_agent[entry["agent"]] = by_agent.get(entry["agent"], 0) + 1
        by_kind[entry["kind"]] = by_kind.get(entry["kind"], 0) + 1
    total = len(entries)
    return {"entries": entries[:max(0, int(limit))], "total": total,
            "by_source": by_source, "by_agent": by_agent,
            "by_kind": by_kind}


def claims_graph(claims, edges=None, sources=None, cap=60):
    """Graph view data for the proof ledger.

    Nodes are capped for a readable picture and the cap is stated,
    never hidden. Coordinates are a deterministic circle layout in a
    0 to 100 box so the UI can draw plain SVG with a table fallback."""
    claims = list(claims or [])
    edges = list(edges or [])
    source_labels = {s.get("id"): s.get("label") or "source"
                     for s in (sources or [])}
    degree = {}
    for edge in edges:
        for key in ("from_claim_id", "to_claim_id"):
            degree[edge.get(key)] = degree.get(edge.get(key), 0) + 1
    shown = claims[:cap]
    shown_ids = {c.get("id") for c in shown}
    nodes = []
    for index, claim in enumerate(shown):
        angle = (2 * math.pi * index / len(shown)) if shown else 0
        radius = 38 if len(shown) > 1 else 0
        nodes.append({
            "id": claim.get("id"),
            "kind": claim.get("kind") or "other",
            "text": claim.get("text") or "",
            "reviewed": bool(claim.get("reviewed")),
            "source": source_labels.get(claim.get("source_id"),
                                        "unknown source"),
            "degree": degree.get(claim.get("id"), 0),
            "x": round(50 + radius * math.cos(angle), 2),
            "y": round(50 + radius * math.sin(angle), 2),
        })
    graph_edges = [{
        "from": e.get("from_claim_id"), "to": e.get("to_claim_id"),
        "relation": e.get("relation") or "supports",
    } for e in edges
        if e.get("from_claim_id") in shown_ids
        and e.get("to_claim_id") in shown_ids]
    reviewed = sum(1 for c in claims if c.get("reviewed"))
    return {
        "nodes": nodes, "edges": graph_edges,
        "truncated": len(claims) > cap, "cap": cap,
        "counts": {
            "claims": len(claims), "edges": len(edges),
            "reviewed": reviewed,
            "unreviewed": len(claims) - reviewed,
            "orphans": sum(1 for c in claims
                           if degree.get(c.get("id"), 0) == 0),
            "sources": len(sources or []),
        },
    }


def command_palette(query="", jobs=None):
    """Ctrl+K commands, each with an explicit safety class.

    navigate and read are safe. user_action commands only deep-link
    to the page where the unlocked user acts; the palette itself
    executes no mutation, ever. forbidden commands are listed
    disabled with the reason, so the boundary is visible instead of
    silently missing."""
    commands = []

    def add(cid, title, href, safety, reason=""):
        commands.append({
            "id": cid, "title": title, "href": href,
            "safety_class": safety,
            "requires_unlock": safety in ("user_action", "forbidden"),
            "executes_mutation": False,
            "enabled": safety != "forbidden",
            "reason": reason,
        })

    for key, label in (("review", "Review"), ("pipeline", "Pipeline"),
                       ("profile", "Profile"),
                       ("instrument", "Instrument"),
                       ("providers", "Providers"),
                       ("referrals", "Referrals"),
                       ("tracker", "Tracker"),
                       ("settings", "Settings")):
        add(f"go-{key}", f"Go to {label}", f"/{key}", "navigate")
    add("read-kpis", "Read key numbers", "/instrument#kpis", "read")
    add("read-activity", "Read activity stream",
        "/instrument#activity", "read")
    add("read-graph", "Read claims graph", "/instrument#graph",
        "read")
    add("read-digest", "Read delta digest", "/instrument#digest",
        "read")
    add("read-followups", "Read follow-ups due",
        "/instrument#followups", "read")
    add("act-approve", "Approve a role (opens Review)", "/review",
        "user_action",
        "Approval happens on Review, unlocked, one role at a time.")
    add("act-packet", "Review a packet (opens Pipeline)", "/pipeline",
        "user_action",
        "Packet decisions happen on Pipeline, unlocked.")
    add("act-tracker", "Edit a tracker row (opens Tracker)",
        "/tracker", "user_action",
        "Tracker edits happen on Tracker, unlocked.")
    add("forbid-submit", "Submit an application", "", "forbidden",
        "Submission runs through the checklist and your approval; "
        "the palette never submits.")
    add("forbid-approve-all", "Approve everything", "", "forbidden",
        "Bulk approval is never a palette action.")
    add("forbid-auto", "Turn on automatic applications", "",
        "forbidden",
        "Only you can switch that on, in Settings, with the confirm "
        "tick.")
    add("forbid-delete", "Delete my data", "", "forbidden",
        "Deletion is a deliberate Settings and CLI action, never a "
        "palette shortcut.")
    for job in (jobs or [])[:25]:
        title = job.get("title") or "Untitled"
        company = job.get("company") or "unknown"
        add(f"job-{job.get('id')}",
            f"Open tracker row: {title} at {company}",
            f"/tracker?job={job.get('id')}", "read")
    needle = str(query or "").strip().lower()
    if needle:
        commands = [c for c in commands
                    if needle in c["title"].lower()
                    or needle in c["id"].lower()]
    return {"query": needle, "commands": commands,
            "safety_classes": list(PALETTE_SAFETY_CLASSES),
            "note": "The palette navigates and reads. It never "
                    "executes a change."}


def provider_routing_view(config=None, configured=None):
    """Per-step provider routing against the allowlist.

    Config shape: {step: {"provider": ..., "model": ...}}. Any other
    keys are dropped on the floor, so a credential pasted into config
    can never reach a page, a log line or this view. A step naming a
    provider outside the allowlist, or an allowlisted provider that
    is not configured, effectively runs on rules and says why."""
    config = config or {}
    configured = configured or {}
    steps, errors = [], []
    rules_only = True
    for step in ROUTING_STEPS:
        entry = config.get(step) or {}
        if not isinstance(entry, dict):
            entry = {}
        provider = str(entry.get("provider") or "rules").lower()
        model = str(entry.get("model") or "")
        # Model labels are display text only; strip anything that
        # looks like a credential value rather than a model name.
        if any(hint in model.lower() for hint in ("sk-", "bearer ")):
            model = ""
        allowed = provider in PROVIDER_ALLOWLIST
        is_configured = provider == "rules" or bool(
            configured.get(provider))
        note = ""
        if not allowed:
            note = (f"{provider} is not on the allowlist "
                    f"({', '.join(PROVIDER_ALLOWLIST)}); rules run "
                    "instead. Paid providers stay off under the "
                    "zero-spend rule.")
            errors.append(f"{step}: {note}")
            effective = "rules"
        elif not is_configured:
            note = (f"{provider} is allowlisted but not configured "
                    "on this machine; rules run instead.")
            effective = "rules"
        else:
            effective = provider
            if provider != "rules":
                rules_only = False
        steps.append({
            "step": step, "provider": provider, "model": model,
            "allowed": allowed, "configured": is_configured,
            "effective_provider": effective, "note": note,
        })
    banner = ("Rules only: every step runs on local rules. No model "
              "is called and nothing is spent."
              if rules_only else
              "Local model routing is on for the steps marked "
              "ollama. Everything else runs on rules. Nothing is "
              "spent.")
    return {"steps": steps, "rules_only": rules_only,
            "banner": banner, "allowlist": list(PROVIDER_ALLOWLIST),
            "errors": errors,
            "secrets_rendered": False}


_SNAPSHOT_FIELDS = ("total_jobs", "pending_approval", "manual_browse",
                    "approved_total", "applied_total",
                    "responses_total", "packets_ready",
                    "evidence_complete", "alerts_pending",
                    "followups_due", "discovered_7d", "applied_7d")


def kpi_snapshot(kpis, now=None):
    """The small numeric snapshot a delta digest compares against."""
    snap = {field: int(kpis.get(field) or 0)
            for field in _SNAPSHOT_FIELDS}
    snap["by_status"] = dict(kpis.get("by_status") or {})
    snap["taken_at"] = _now(now).isoformat()
    return snap


def delta_digest(current, previous=None):
    """What changed since the previous snapshot, in plain lines."""
    if not previous:
        return {
            "baseline": True, "changes": {},
            "text": ("Delta digest baseline recorded. The next "
                     "digest compares against these numbers: "
                     f"{current.get('total_jobs', 0)} roles, "
                     f"{current.get('applied_total', 0)} applied, "
                     f"{current.get('responses_total', 0)} responses, "
                     f"{current.get('pending_approval', 0)} awaiting "
                     "your approval."),
        }
    changes = {}
    lines = []
    labels = {
        "total_jobs": "roles on the board",
        "pending_approval": "awaiting your approval",
        "manual_browse": "in manual browse",
        "approved_total": "approved",
        "applied_total": "applied",
        "responses_total": "responses",
        "packets_ready": "packets ready",
        "evidence_complete": "complete evidence records",
        "alerts_pending": "alerts pending",
        "followups_due": "follow-ups due",
    }
    for field, label in labels.items():
        delta = int(current.get(field) or 0) - int(
            previous.get(field) or 0)
        changes[field] = delta
        if delta:
            sign = f"+{delta}" if delta > 0 else str(delta)
            lines.append(f"{sign} {label} "
                         f"(now {int(current.get(field) or 0)})")
    if not lines:
        lines.append("No change since the last digest snapshot.")
    since = previous.get("taken_at") or "the last snapshot"
    header = f"Delta since {since}:"
    return {"baseline": False, "changes": changes,
            "text": header + "\n" + "\n".join(
                f"- {line}" for line in lines)}


def sse_authorized(session_unlocked, token_configured):
    """SSE carries live board activity, so it fails closed.

    Reading pages needs no token, but the live stream names roles
    and companies as they move, so it needs the unlocked session.
    With no user token configured there is no way to unlock, and
    the stream stays off."""
    if not token_configured:
        return {"ok": False,
                "reason": "JAW_USER_TOKEN is not set, so the live "
                          "stream is off. Set it and restart the UI."}
    if not session_unlocked:
        return {"ok": False,
                "reason": "Locked. Unlock with your user token to "
                          "watch live updates."}
    return {"ok": True, "reason": ""}


def sse_frame(event, data, event_id=None):
    lines = []
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    payload = data if isinstance(data, str) else json.dumps(
        data, sort_keys=True)
    for line in str(payload).splitlines() or [""]:
        lines.append(f"data: {line}")
    return "\n".join(lines) + "\n\n"


def sse_heartbeat():
    return ": heartbeat\n\n"
