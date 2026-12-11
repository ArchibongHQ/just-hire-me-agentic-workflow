"""Pipeline throughput: parallel passes, claims, cursors, queue metrics.

Standing shape (11 Dec 2026): a pass takes at least 15 items, runs at
most 5 workers at once, and repeats every 10 minutes in working hours.
A pass that runs out of time leaves unfinished items queued. Timeout is
a scheduling retry, never a failure stamped on an item. A per-item claim
stops two passes, or two workers, processing the same item twice.

Safety caps live elsewhere and do not move: at most 5 applications per
hour per site, no duplicate apply, CAPTCHA stop, LinkedIn hunt-only,
approval by the user only, the 16-item checklist, add-only resume.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

BATCH_SIZE = 15
MAX_WORKERS = 5
CADENCE_MINUTES = 10
PASS_TIMEOUT_SECONDS = 480

SCHEDULER_DEFAULTS = {
    "tailoring": {
        "cron": "*/10 8-20 * * *",
        "batch_size": BATCH_SIZE,
        "max_workers": MAX_WORKERS,
        "cadence_minutes": CADENCE_MINUTES,
    },
    "submission": {
        "cron": "5,15,25,35,45,55 8-20 * * *",
        "batch_size": BATCH_SIZE,
        "max_workers": MAX_WORKERS,
        "cadence_minutes": CADENCE_MINUTES,
        "offset_minutes": 5,
    },
}


def _item_id(item, id_key="id"):
    if isinstance(item, dict):
        return item.get(id_key, item.get("job_id"))
    return getattr(item, id_key, item)


class ClaimRegistry:
    """Per-item claim. One holder at a time, token-checked release."""

    def __init__(self):
        self._lock = threading.Lock()
        self._claims = {}

    def claim(self, item_id, owner="worker"):
        token = object()
        with self._lock:
            if item_id in self._claims:
                return None
            self._claims[item_id] = (owner, token, time.monotonic())
        return token

    def release(self, item_id, token):
        with self._lock:
            held = self._claims.get(item_id)
            if held is not None and held[1] is token:
                del self._claims[item_id]
                return True
        return False

    def is_claimed(self, item_id):
        with self._lock:
            return item_id in self._claims

    def claimed_ids(self):
        with self._lock:
            return sorted(self._claims, key=str)


# One registry per process, shared by every pass in that process.
SHARED_CLAIMS = ClaimRegistry()


@dataclass
class PassCursor:
    """Resumable cursor. Persist ``to_dict`` between passes."""

    last_item_id: object = None
    processed_total: int = 0
    updated_at: str = ""

    def advance(self, item_id):
        self.last_item_id = item_id
        self.processed_total += 1
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def to_dict(self):
        return {"last_item_id": self.last_item_id,
                "processed_total": self.processed_total,
                "updated_at": self.updated_at}

    @classmethod
    def from_dict(cls, data):
        data = dict(data or {})
        return cls(last_item_id=data.get("last_item_id"),
                   processed_total=int(data.get("processed_total") or 0),
                   updated_at=str(data.get("updated_at") or ""))

    def rotate(self, items, id_key="id"):
        """Items after the cursor first, then the rest. Nothing drops."""
        items = list(items)
        if self.last_item_id in (None, ""):
            return items
        after = [i for i in items
                 if str(_item_id(i, id_key)) > str(self.last_item_id)]
        if not after:
            return items
        rest = [i for i in items if i not in after]
        return after + rest


def run_pass(items, worker_fn, *, batch_size=BATCH_SIZE,
             max_workers=MAX_WORKERS, timeout_seconds=None,
             cursor=None, claims=None, id_key="id"):
    """Run one pass over ``items`` with parallel workers.

    Returns processed results, failed items (worker raised), queued
    items (not started, claimed elsewhere, or timed out), and the
    cursor. Timed-out items stay queued, never failed. Their claim is
    released only when the worker actually finishes, so a later pass
    cannot process the same item twice while it is still running.
    """
    claims = claims if claims is not None else SHARED_CLAIMS
    cursor = cursor if cursor is not None else PassCursor()
    batch_size = max(1, int(batch_size))
    max_workers = max(1, min(int(max_workers), MAX_WORKERS))
    ordered = cursor.rotate(list(items), id_key=id_key)
    batch, overflow = ordered[:batch_size], ordered[batch_size:]

    queued = list(overflow)
    claimed = []
    for item in batch:
        token = claims.claim(_item_id(item, id_key))
        if token is None:
            queued.append(item)
        else:
            claimed.append((item, token))

    processed, failed = [], []
    if claimed:
        pool = ThreadPoolExecutor(max_workers=max_workers)
        futures = {}
        for item, token in claimed:
            future = pool.submit(worker_fn, item)
            futures[future] = (item, token)
        done, not_done = wait(futures, timeout=timeout_seconds)
        for future in done:
            item, token = futures[future]
            claims.release(_item_id(item, id_key), token)
            try:
                processed.append({"item": item, "result": future.result()})
                cursor.advance(_item_id(item, id_key))
            except Exception as exc:  # worker error, recorded plainly
                failed.append({"item": item, "error": str(exc)})
        for future in not_done:
            item, token = futures[future]
            queued.append(item)  # timeout: queued, not failed

            def _release(_f, _id=_item_id(item, id_key), _t=token):
                claims.release(_id, _t)

            future.add_done_callback(_release)
        pool.shutdown(wait=False, cancel_futures=True)
    return {"processed": processed, "failed": failed, "queued": queued,
            "cursor": cursor, "batch_size": batch_size,
            "max_workers": max_workers}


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


def format_age(seconds):
    seconds = max(0, int(seconds or 0))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    hours, minutes = divmod(seconds // 60, 60)
    return f"{hours}h {minutes}m" if minutes else f"{hours}h"


def queue_metrics(queued_items, completed_at=(), *, now=None,
                  queued_keys=("queued_at", "created_at", "updated_at")):
    """Queue ages, items per hour, oldest age, and ETA to drain."""
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    ages = []
    for item in queued_items or []:
        stamp = None
        if isinstance(item, dict):
            for key in queued_keys:
                stamp = _parse_dt(item.get(key))
                if stamp is not None:
                    break
        elif isinstance(item, (str, int, float, datetime)):
            stamp = _parse_dt(item)
        if stamp is not None:
            ages.append(max(0.0, (now_dt - stamp).total_seconds()))
    ages.sort(reverse=True)
    done = [d for d in (_parse_dt(c) for c in completed_at or [])
            if d is not None]
    last_hour = [d for d in done if now_dt - timedelta(hours=1) <= d <= now_dt]
    items_per_hour = float(len(last_hour))
    count = len(list(queued_items or []))
    eta_hours = (count / items_per_hour) if items_per_hour else None
    return {
        "queued_count": count,
        "ages_seconds": ages,
        "oldest_age_seconds": ages[0] if ages else 0,
        "oldest_age": format_age(ages[0]) if ages else "0s",
        "median_age_seconds": ages[len(ages) // 2] if ages else 0,
        "items_per_hour": items_per_hour,
        "eta_hours": eta_hours,
        "eta": (format_age(eta_hours * 3600) if eta_hours is not None
                else "unknown, no completions in the last hour"),
        "eta_at": ((now_dt + timedelta(hours=eta_hours)).isoformat()
                   if eta_hours is not None else None),
    }
