"""Discovery scheduler: which sources are due, in what order.

Cadence is per source instance (one employer board, one feed, one
thread), defaulting to the registry cadence for its source. The
calculator is pure: given the instances, their last-run times, and
their health, it returns what is due now. The caller owns the clock
and the actual fetching; nothing here sleeps, spawns, or networks.

Rules:

* A source never run before is due immediately.
* A degraded source (see ``health.py``) backs off: its effective
  cadence multiplies, so a broken board is retried occasionally, not
  hammered, and never silently dropped.
* Due sources sort by how overdue they are relative to cadence, then
  by priority (seed priority, lower first), so a fresh Ring 1 board
  beats a weekly sweep that is an hour late.
* Disabled sources are never due. Keyed sources start disabled (the
  registry enforces it) and stay that way until the user enables them.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

DEGRADED_BACKOFF_MULTIPLIER = 4.0


def _parse(moment):
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return moment if moment.tzinfo else moment.replace(
            tzinfo=timezone.utc)
    return datetime.fromisoformat(str(moment).replace("Z", "+00:00"))


def effective_cadence_hours(instance, health=None):
    cadence = float(instance["cadence_hours"])
    if health and health.get("degraded"):
        cadence *= DEGRADED_BACKOFF_MULTIPLIER
    return cadence


def next_due_at(instance, *, last_run_at=None, health=None):
    """When this instance next becomes due (None means due now/never
    run, or disabled)."""
    if not instance.get("enabled", True):
        return None
    last = _parse(last_run_at if last_run_at is not None
                  else instance.get("last_run_at"))
    if last is None:
        return None
    return last + timedelta(
        hours=effective_cadence_hours(instance, health))


def is_due(instance, *, now, last_run_at=None, health=None):
    if not instance.get("enabled", True):
        return False
    due_at = next_due_at(instance, last_run_at=last_run_at, health=health)
    if due_at is None:
        # Never run (enabled) is due; disabled handled above.
        return _parse(last_run_at if last_run_at is not None
                      else instance.get("last_run_at")) is None
    return _parse(now) >= due_at


def due_sources(instances, *, now, last_runs=None, health_by_instance=None):
    """Instances due at ``now``, most overdue first.

    ``instances`` are dicts as produced by ``seeds.expand_to_sources``
    (plus any feed/thread/manual instances the caller registers), each
    with ``instance_id`` and ``cadence_hours``; optional ``enabled``
    (default True), ``priority`` (default 5), ``last_run_at``.
    ``last_runs`` maps instance_id -> ISO time/datetime and overrides
    the instance field. ``health_by_instance`` maps instance_id ->
    ``health.evaluate_health`` verdict for backoff.
    """
    now = _parse(now)
    last_runs = last_runs or {}
    health_by_instance = health_by_instance or {}
    due = []
    for instance in instances:
        instance_id = instance["instance_id"]
        last = last_runs.get(instance_id, instance.get("last_run_at"))
        health = health_by_instance.get(instance_id)
        if not is_due(instance, now=now, last_run_at=last, health=health):
            continue
        cadence = effective_cadence_hours(instance, health)
        last_moment = _parse(last)
        if last_moment is None:
            overdue_ratio = float("inf")
            overdue_hours = None
        else:
            overdue_hours = (
                (now - last_moment).total_seconds() / 3600.0 - cadence)
            overdue_ratio = overdue_hours / cadence if cadence else 0.0
        entry = dict(instance)
        entry["due"] = True
        entry["overdue_hours"] = (
            round(overdue_hours, 3) if overdue_hours is not None else None)
        entry["overdue_ratio"] = (
            None if overdue_ratio == float("inf")
            else round(overdue_ratio, 3))
        entry["effective_cadence_hours"] = cadence
        entry["degraded"] = bool(health and health.get("degraded"))
        due.append((overdue_ratio, instance.get("priority", 5), entry))
    due.sort(key=lambda item: (-item[0], item[1]))
    return [entry for _ratio, _priority, entry in due]


def schedule_summary(instances, *, now, last_runs=None,
                     health_by_instance=None):
    """Counts for a status screen: due, waiting, disabled, degraded."""
    now = _parse(now)
    last_runs = last_runs or {}
    health_by_instance = health_by_instance or {}
    due = due_sources(instances, now=now, last_runs=last_runs,
                      health_by_instance=health_by_instance)
    disabled = [i for i in instances if not i.get("enabled", True)]
    degraded = [i for i in instances
                if (health_by_instance.get(i["instance_id"]) or {})
                .get("degraded")]
    return {
        "total": len(instances),
        "due": len(due),
        "waiting": len(instances) - len(due) - len(disabled),
        "disabled": len(disabled),
        "degraded": len(degraded),
        "due_instance_ids": [entry["instance_id"] for entry in due],
    }
