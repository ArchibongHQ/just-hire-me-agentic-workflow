"""Missed-hunt catch-up: expected hunts versus actual scan runs.

Hunts are scheduled (hunt_times setting, five a day by default) but a
closed app or a reboot skips them silently. This module names the gap
plainly for the digest and allows exactly one catch-up rerun per start,
respecting the daily source rate cap. It never invents results: the
catch-up is recorded as a requested scan run for the agent to execute
through the normal discovery route, budget guard included.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta, timezone

GRACE = timedelta(minutes=30)
COVER_BEFORE = timedelta(minutes=15)
COVER_AFTER = timedelta(minutes=90)
DEFAULT_DAILY_RUN_CAP = 10


def _tz(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(str(name)) if name else timezone.utc
    except Exception:
        return timezone.utc


def parse_hunt_times(value):
    times = []
    for part in str(value or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            hour, minute = part.split(":")
            times.append(time(int(hour), int(minute)))
        except (ValueError, TypeError):
            continue
    return sorted(times)


def _run_moment(run, tz):
    for key in ("started_at", "created_at", "finished_at"):
        raw = run.get(key)
        if not raw:
            continue
        try:
            moment = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            continue
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(tz)
    return None


def missed_slots(now, hunt_times, scan_runs, tz_name=None):
    """Today's expected hunt slots, past grace, with no scan run near."""
    tz = _tz(tz_name) if tz_name else (now.tzinfo or timezone.utc)
    local_now = now.astimezone(tz)
    moments = [m for m in (_run_moment(r, tz) for r in scan_runs or [])
               if m is not None]
    missed = []
    for slot_time in parse_hunt_times(hunt_times):
        slot = datetime.combine(local_now.date(), slot_time, tzinfo=tz)
        if local_now < slot + GRACE:
            continue
        covered = any(slot - COVER_BEFORE <= m <= slot + COVER_AFTER
                      for m in moments)
        if not covered:
            missed.append(slot_time.strftime("%H:%M"))
    return missed


def catchup_decision(missed, runs_today, catchups_today,
                     daily_run_cap=DEFAULT_DAILY_RUN_CAP):
    if not missed:
        return {"run": False, "reason": "nothing_missed"}
    if catchups_today >= 1:
        return {"run": False, "reason": "already_caught_up"}
    if runs_today >= daily_run_cap:
        return {"run": False, "reason": "rate_cap"}
    return {"run": True, "reason": "missed_hunts"}


def format_gap(missed):
    if not missed:
        return ""
    return ("Hunts missed today: " + ", ".join(missed)
            + ". One catch-up hunt runs at next start, inside source "
              "rate caps.")


def catchup_check(store, now=None):
    """Run once per start. Records at most one catch-up scan request."""
    tz_name = store.get_setting("timezone", "") or None
    tz = _tz(tz_name)
    now = now or datetime.now(tz)
    hunt_times = store.get_setting(
        "hunt_times", "06:00, 09:00, 12:00, 15:00, 18:00")
    runs = store.list_scan_runs(limit=200)
    missed = missed_slots(now, hunt_times, runs, tz_name=tz_name)
    today = now.astimezone(tz).date()
    todays = [r for r in runs
              if (_run_moment(r, tz) or now).date() == today]
    catchups = [r for r in todays if r.get("source") == "catchup"]
    decision = catchup_decision(missed, len(todays), len(catchups))
    decision["missed"] = missed
    decision["gap_line"] = format_gap(missed)
    if decision["run"]:
        store.add_scan_run({
            "source": "catchup", "status": "requested",
            "summary": "Catch-up for missed hunts: " + ", ".join(missed)
                       + ". Agent runs normal discovery, ring order, "
                         "budget guard and rate caps apply."})
        store.add_event("hunt_catchup_requested", decision["gap_line"])
    elif missed:
        store.add_event("hunt_gap", decision["gap_line"]
                        + f" Catch-up not run: {decision['reason']}.")
    return decision
