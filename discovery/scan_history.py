"""Zero-token scan history: what each board sweep saw, in plain rows.

A sweep already knows what it fetched. This records that knowledge
without any model call: per board instance, the run time, success or
error kind, how many roles were found, which posting ids are new
since the last successful run of the same board, which ids are gone,
and how many duplicates the save step turned away. Gone ids are a
signal for the missed-sweep closure rule, never proof on their own:
a failed run records no diff, so a board outage cannot close roles.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


def _iso(moment):
    if moment is None:
        return datetime.now(timezone.utc).isoformat()
    if isinstance(moment, str):
        return moment
    return moment.astimezone(timezone.utc).isoformat()


class ScanHistory:
    """Append-only scan rows, optionally backed by a JSONL file."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.records = []
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line:
                    self.records.append(json.loads(line))

    def _last_success_ids(self, instance_id):
        for record in reversed(self.records):
            if record.get("instance_id") == instance_id \
                    and record.get("ok"):
                return list(record.get("job_ids") or [])
        return None

    def record(self, instance_id, *, source_id="", ok, job_ids=None,
               duplicates=0, saved=0, error_kind=None, at=None):
        ids = [str(item) for item in (job_ids or []) if item is not None]
        previous = self._last_success_ids(instance_id) if ok else None
        if ok and previous is not None:
            new_ids = [item for item in ids if item not in set(previous)]
            gone_ids = [item for item in previous if item not in set(ids)]
        elif ok:
            new_ids, gone_ids = list(ids), []
        else:
            new_ids, gone_ids = [], []
        entry = {
            "instance_id": instance_id,
            "source_id": source_id or None,
            "at": _iso(at),
            "ok": bool(ok),
            "found_count": len(ids) if ok else 0,
            "job_ids": ids if ok else [],
            "new_ids": new_ids,
            "new_count": len(new_ids),
            "gone_ids": gone_ids,
            "gone_count": len(gone_ids),
            "duplicates": int(duplicates or 0),
            "saved": int(saved or 0),
            "error_kind": None if ok else (error_kind or "unknown"),
            "degraded": not ok,
        }
        self.records.append(entry)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
        return entry

    def summary(self):
        latest = {}
        for record in self.records:
            latest[record.get("instance_id")] = record
        degraded = [instance for instance, record in latest.items()
                    if record.get("degraded")]
        return {
            "runs": len(self.records),
            "instances": len(latest),
            "degraded_instances": sorted(
                str(item) for item in degraded),
            "new_last_runs": sum(
                int(record.get("new_count") or 0)
                for record in latest.values()),
            "latest": latest,
        }
