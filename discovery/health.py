"""Source health logging and degraded marking.

Every fetch attempt -- success or failure -- appends one record. From
those records each source instance gets a health verdict:

* ``healthy``  -- recent success within its cadence.
* ``degraded`` -- failing repeatedly, or silent far beyond its
  cadence. Degraded sources are backed off by the scheduler and
  surfaced to the user; they are never silently dropped, because a
  board that 404s may have moved rather than closed.
* ``unknown``  -- no records yet.

An empty result is not a failure: a board with zero open roles is a
successful fetch with ``jobs_found=0``. A failure records the error
kind (``http_403``, ``timeout``, ``bad_payload``, ...) so the user can
tell a moved board from a blocked agent string from a dead feed.

Records are plain dicts, appendable to a JSON Lines log file. No
secrets are ever recorded: URLs are stored without query strings that
could carry keys, and error text is truncated.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

DEGRADED_AFTER_CONSECUTIVE_FAILURES = 3
STALE_CADENCE_MULTIPLIER = 3.0


def _iso(moment):
    if isinstance(moment, str):
        return moment
    return moment.astimezone(timezone.utc).isoformat()


def _parse(moment):
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return moment if moment.tzinfo else moment.replace(
            tzinfo=timezone.utc)
    return datetime.fromisoformat(str(moment).replace("Z", "+00:00"))


def safe_url(url):
    """URL with query/fragment stripped (keys never reach the log)."""
    if not url:
        return None
    parsed = urlparse(str(url))
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path,
                       "", "", ""))


def make_record(instance_id, *, ok, jobs_found=0, error_kind=None,
                error_detail=None, url=None, at=None, duration_ms=None):
    return {
        "instance_id": instance_id,
        "at": _iso(at or datetime.now(timezone.utc)),
        "ok": bool(ok),
        "jobs_found": int(jobs_found) if ok else 0,
        "error_kind": None if ok else (error_kind or "unknown"),
        "error_detail": None if ok else (
            str(error_detail)[:300] if error_detail else None),
        "url": safe_url(url),
        "duration_ms": duration_ms,
    }


def classify_error(exc):
    """Map an exception to a stable error_kind string."""
    name = type(exc).__name__
    text = str(exc)
    if "HTTP Error 403" in text or "HTTP 403" in text:
        return "http_403"
    if "HTTP Error 404" in text or "HTTP 404" in text:
        return "http_404"
    if "HTTP Error 429" in text or "HTTP 429" in text:
        return "http_429_rate_limited"
    if "timed out" in text.lower() or name == "TimeoutError":
        return "timeout"
    if name in ("JSONDecodeError", "ParseError") or "not valid JSON" in text:
        return "bad_payload"
    if name == "URLError":
        return "network"
    return name.lower()


class HealthLog:
    """Append-only health records, optionally backed by a JSONL file."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.records = []
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    self.records.append(json.loads(line))

    def record(self, instance_id, **kwargs):
        entry = make_record(instance_id, **kwargs)
        self.records.append(entry)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        return entry

    def record_success(self, instance_id, *, jobs_found, **kwargs):
        return self.record(instance_id, ok=True,
                           jobs_found=jobs_found, **kwargs)

    def record_failure(self, instance_id, exc, **kwargs):
        return self.record(
            instance_id, ok=False, error_kind=classify_error(exc),
            error_detail=str(exc), **kwargs)

    def for_instance(self, instance_id):
        return [r for r in self.records
                if r["instance_id"] == instance_id]

    def evaluate(self, instance_id, *, cadence_hours=None, now=None):
        return evaluate_health(
            self.for_instance(instance_id),
            cadence_hours=cadence_hours, now=now)


def evaluate_health(records, *, cadence_hours=None, now=None,
                    degraded_after=DEGRADED_AFTER_CONSECUTIVE_FAILURES):
    """Verdict for one source instance from its records (any order)."""
    now = _parse(now) or datetime.now(timezone.utc)
    ordered = sorted(records, key=lambda r: _parse(r["at"]))
    if not ordered:
        return {
            "status": "unknown", "degraded": False, "attempts": 0,
            "successes": 0, "consecutive_failures": 0,
            "last_attempt_at": None, "last_success_at": None,
            "last_error_kind": None, "reason": "no attempts recorded",
        }
    successes = [r for r in ordered if r["ok"]]
    consecutive_failures = 0
    for record in reversed(ordered):
        if record["ok"]:
            break
        consecutive_failures += 1
    last = ordered[-1]
    last_success = successes[-1] if successes else None
    degraded = False
    reason = "recent success"
    if consecutive_failures >= degraded_after:
        degraded = True
        reason = (f"{consecutive_failures} consecutive failures "
                  f"(last: {last.get('error_kind')})")
    elif cadence_hours and last_success:
        stale_after = timedelta(
            hours=cadence_hours * STALE_CADENCE_MULTIPLIER)
        if now - _parse(last_success["at"]) > stale_after:
            degraded = True
            reason = (f"no success for over "
                      f"{STALE_CADENCE_MULTIPLIER:g}x its "
                      f"{cadence_hours:g}h cadence")
    elif not last_success:
        reason = "no success recorded yet"
    return {
        "status": "degraded" if degraded else "healthy",
        "degraded": degraded,
        "attempts": len(ordered),
        "successes": len(successes),
        "success_rate": round(len(successes) / len(ordered), 3),
        "consecutive_failures": consecutive_failures,
        "last_attempt_at": last["at"],
        "last_success_at": last_success["at"] if last_success else None,
        "last_error_kind": last.get("error_kind"),
        "jobs_found_last_success":
            last_success["jobs_found"] if last_success else None,
        "reason": reason,
    }


STALE_AFTER_HOURS = 26


def source_health_rows(scan_runs, now=None):
    """One row per source from scan runs: last run, label, found count.

    Labels: fresh (ran within 26 hours), stale (older), failed (last
    run failed). Sources with no runs produce no row; the tab says so
    plainly instead of implying health.
    """
    now = _parse(now) or datetime.now(timezone.utc)
    latest = {}
    for run in scan_runs or []:
        source = run.get("source") or "unknown"
        moment = _parse(run.get("started_at") or run.get("created_at"))
        if moment is None:
            continue
        if source not in latest or moment > latest[source][0]:
            latest[source] = (moment, run)
    rows = []
    for source in sorted(latest):
        moment, run = latest[source]
        status = str(run.get("status") or "")
        if status in ("failed", "error"):
            label = "failed"
        elif now - moment > timedelta(hours=STALE_AFTER_HOURS):
            label = "stale"
        else:
            label = "fresh"
        rows.append({
            "source": source, "label": label, "status": status,
            "last_run": moment.astimezone(timezone.utc).isoformat(),
            "found_count": run.get("found_count"),
            "summary": run.get("summary") or "",
        })
    return rows
