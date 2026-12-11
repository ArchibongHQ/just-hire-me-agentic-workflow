"""Dashboard data builders for the UI integrator.

All pure functions over job/packet/event/source dicts, returning plain
JSON-able data. The UI renders; nothing here mutates state or approves.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .mcp_extras import _parse_dt, get_tracker_summary, stage_of


def _now(now):
    return now or datetime.now(timezone.utc)


def aggregate_dashboard(jobs, packets=None, now=None):
    """Headline stats: pending, this week, response rate, fit spread."""
    jobs = jobs or []
    packets = packets or []
    now = _now(now)
    week_ago = now - timedelta(days=7)
    summary = get_tracker_summary(jobs, now=now)

    def within(value, start):
        dt = _parse_dt(value)
        return bool(dt and dt >= start)

    fits = [float(j["fit_score"]) for j in jobs
            if isinstance(j.get("fit_score"), (int, float))]
    buckets = {"0-34": 0, "35-49": 0, "50-69": 0, "70-100": 0}
    for fit in fits:
        key = ("0-34" if fit < 35 else "35-49" if fit < 50
               else "50-69" if fit < 70 else "70-100")
        buckets[key] += 1
    return {
        "pending_approval": sum(
            1 for j in jobs if stage_of(j) == "awaiting_approval"),
        "manual_browse": sum(
            1 for j in jobs if stage_of(j) == "manual_browse"),
        "packets_awaiting_review": sum(
            1 for p in packets
            if str(p.get("status") or "") in ("awaiting_review",
                                              "pending_review",
                                              "ready_to_submit")),
        "discovered_this_week": sum(
            1 for j in jobs if within(j.get("discovered_at"), week_ago)),
        "applied_this_week": sum(
            1 for j in jobs if within(j.get("applied_at"), week_ago)),
        "applied_total": summary["applied"],
        "responses_total": summary["responses"],
        "response_rate": summary["response_rate"],
        "fit_distribution": buckets,
        "by_stage": summary["by_stage"],
        "by_ring": summary["by_ring"],
        "by_source": summary["by_source"],
        "total_jobs": len(jobs),
    }


def today_journal(events, jobs=None, now=None):
    """Today's activity journal: events grouped by type, newest first."""
    now = _now(now)
    today = now.date().isoformat()
    entries = []
    for event in events or []:
        at = str(event.get("at") or event.get("created_at") or "")
        if at[:10] != today:
            continue
        entries.append({"at": at,
                        "type": event.get("type") or event.get("event_type")
                        or "event",
                        "message": event.get("message") or "",
                        "job_id": event.get("job_id")})
    entries.sort(key=lambda e: e["at"], reverse=True)
    counts = {}
    for entry in entries:
        counts[entry["type"]] = counts.get(entry["type"], 0) + 1
    return {"date": today, "entries": entries, "counts_by_type": counts,
            "total": len(entries)}


def sources_screen(sources, jobs=None, now=None):
    """Rows for a Sources screen: toggle state plus honest health.

    Source dict: name, kind/family, enabled, last_success_at,
    last_error, error_count, cadence_hours. Health is derived, never
    assumed: disabled / degraded (recent errors or stale success) /
    healthy / unknown (never run).
    """
    now = _now(now)
    found = {}
    for job in jobs or []:
        name = str(job.get("source") or "unknown")
        found[name] = found.get(name, 0) + 1
    rows = []
    for source in sources or []:
        name = str(source.get("name") or "unnamed")
        enabled = bool(source.get("enabled", True))
        last_ok = _parse_dt(source.get("last_success_at"))
        errors = int(source.get("error_count") or 0)
        cadence = float(source.get("cadence_hours") or 24)
        if not enabled:
            health = "disabled"
        elif last_ok is None and not errors:
            health = "unknown"
        elif errors >= 3 or (last_ok and
                             now - last_ok > timedelta(hours=cadence * 2)):
            health = "degraded"
        else:
            health = "healthy"
        rows.append({
            "name": name,
            "kind": source.get("kind") or source.get("family") or "other",
            "enabled": enabled,
            "health": health,
            "last_success_at": source.get("last_success_at"),
            "last_error": source.get("last_error"),
            "error_count": errors,
            "cadence_hours": cadence,
            "jobs_found": found.get(name, 0),
        })
    rows.sort(key=lambda r: (not r["enabled"], r["name"]))
    return {"sources": rows,
            "counts": {h: sum(1 for r in rows if r["health"] == h)
                       for h in ("healthy", "degraded", "disabled",
                                 "unknown")}}


def targeting_automation_panel(profile=None, settings=None):
    """Data for a Targeting & Automation panel.

    Automation level defaults to approve-each. Anything beyond it is
    shown as enabled only with an explicit opt-in, a consent timestamp,
    and a user token present (boolean only; the token value never
    appears here). Warnings explain every gap in plain language.
    """
    profile = profile or {}
    settings = settings or {}
    merged = {**profile, **settings}
    level = str(merged.get("automation_level")
                or merged.get("submit_mode") or "approve_each")
    consent_at = merged.get("auto_apply_consent_at") or ""
    token_present = bool(merged.get("user_token_present"))
    auto_enabled = bool(merged.get("auto_apply_enabled"))
    warnings = []
    if level != "approve_each" and not consent_at:
        warnings.append("automation beyond approve-each needs an explicit "
                        "opt-in with a consent timestamp")
    if auto_enabled and not token_present:
        warnings.append("auto-apply is marked on but no user token is "
                        "present; it will refuse to run")
    if auto_enabled and not consent_at:
        warnings.append("auto-apply is marked on without a consent "
                        "timestamp; it will refuse to run")
    effective = level if (level == "approve_each"
                          or (consent_at and token_present)) \
        else "approve_each"
    return {
        "targeting": {
            "target_roles": merged.get("target_roles") or [],
            "locations": merged.get("locations") or [],
            "work_modes": merged.get("work_modes") or [],
            "whitelist": merged.get("whitelist") or [],
            "blacklist": merged.get("blacklist") or [],
            "min_fit": merged.get("min_fit")
            or merged.get("fit_threshold"),
            "comp_floor": merged.get("comp_floor"),
            "daily_cap": merged.get("daily_cap"),
        },
        "automation": {
            "level_requested": level,
            "level_effective": effective,
            "auto_apply_enabled": bool(auto_enabled and consent_at
                                       and token_present),
            "consent_at": consent_at or None,
            "user_token_present": token_present,
            "approval_gate": "The user approves; automation never "
                             "approves on the user's behalf.",
        },
        "warnings": warnings,
    }
