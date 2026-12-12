"""Test stub for the sibling jaw_state package.

Mirrors the real interface and vocabulary (job statuses
pending/approved/skipped/filtered/applied/discarded, rings ring1/ring2/ring3/
unknown/stale, packet statuses ready/approved/submitted/rejected) so
server tests can run before ../state/ exists, or with
JAW_TEST_USE_STUB=1. In-memory only; the path argument is accepted and
ignored. The real store is preferred whenever it is present.
"""
import copy
import hashlib
import itertools
import json
from datetime import datetime, timezone

JOB_STATUSES = ("pending", "approved", "skipped", "filtered", "applied",
                "discarded")
PACKET_STATUSES = ("ready", "approved", "submitted", "rejected")


class Store:
    def __init__(self, path=None):
        self.path = path
        self.settings = {}
        self.jobs = {}
        self.packets = {}
        self.events = []
        self.cursors = {}
        self.referrals = []
        self.checklists = {}
        self.screening = []
        self.scan_runs = []
        self.master_files = {}
        self.packet_files = {}
        self._job_ids = itertools.count(1)
        self._packet_ids = itertools.count(1)

    def init_db(self):
        return 1

    def seed_defaults(self):
        self.settings.setdefault("keyword_whitelist",
                                 ["Associate Product Manager"])
        self.settings.setdefault("keyword_blacklist", [])
        self.settings.setdefault("submit_mode", "packet_review")
        self.settings.setdefault("automatic_applications",
                                 {"enabled": False})

    def get_setting(self, key, default=None):
        return copy.deepcopy(self.settings.get(key, default))

    def set_setting(self, key, value):
        self.settings[key] = copy.deepcopy(value)

    # jobs ---------------------------------------------------------------
    def save_job(self, job):
        data = dict(job)
        if data.get("status") is not None \
                and data["status"] not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {data['status']!r}")
        if data.get("status") == "approved" \
                and data.get("decided_by") != "user" \
                and data.get("id") is None:
            self.add_event("approval_refused",
                           "Automation approval refused.")
            raise PermissionError("only the user can approve a role")
        existing = None
        if data.get("id") is not None:
            existing = self.jobs.get(data["id"])
        if existing is None and data.get("canonical_url"):
            for row in self.jobs.values():
                if row.get("canonical_url") == data["canonical_url"]:
                    existing = row
                    break
        if existing is None and data.get("company") and data.get("title"):
            for row in self.jobs.values():
                if (row.get("company", "").lower()
                        == data["company"].lower()
                        and row.get("title", "").lower()
                        == data["title"].lower()):
                    existing = row
                    break
        if existing is None:
            job_id = next(self._job_ids)
            row = {"id": job_id, "status": "pending", "ring": "unknown",
                   "promoted_from_manual": False,
                   "submission_retry_count": 0}
            row.update(data)
            row["id"] = job_id
            self.jobs[job_id] = row
            return job_id
        for key, value in data.items():
            if value in (None, "") or key == "id":
                continue
            if key in ("status", "decided_by", "workflow_stage") \
                    and existing["status"] in (
                        "approved", "skipped", "applied", "discarded"):
                continue
            existing[key] = value
        return existing["id"]

    def get_job(self, job_id):
        row = self.jobs.get(job_id)
        if row is None:
            try:
                row = self.jobs.get(int(job_id))
            except (TypeError, ValueError):
                row = None
        return copy.deepcopy(row) if row else None

    def list_jobs(self, status=None, ring=None, **filters):
        rows = [copy.deepcopy(r) for r in self.jobs.values()]
        if status is not None:
            rows = [r for r in rows if r.get("status") == status]
        if ring is not None:
            rows = [r for r in rows if r.get("ring") == ring]
        return rows

    def update_job(self, job_id, **fields):
        row = self.jobs.get(job_id) or self.jobs.get(int(job_id))
        if row is None:
            raise KeyError(f"no job with id {job_id}")
        if fields.get("status") == "approved" and fields.get(
                "decided_by", row.get("decided_by")) != "user":
            raise PermissionError("only the user can approve a role")
        if fields.get("status") is not None \
                and fields["status"] not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {fields['status']!r}")
        if row.get("status") == "discarded" and (
                fields.get("status") not in (None, "discarded")
                or fields.get("workflow_stage") not in (None, "discarded")):
            raise PermissionError("discarded roles never return")
        row.update({k: v for k, v in fields.items() if k != "id"})
        return copy.deepcopy(row)

    def set_job_status(self, job_id, status, decided_by=None):
        if status not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {status!r}")
        row = self.jobs.get(job_id) or self.jobs.get(int(job_id))
        if row is None:
            raise KeyError(f"no job with id {job_id}")
        if row.get("status") == "discarded" and status != "discarded":
            raise PermissionError("discarded roles never return")
        if status == "approved" and decided_by != "user":
            self.add_event("approval_refused",
                           "Automation approval refused.", job_id=job_id)
            raise PermissionError("only the user can approve a role")
        row["status"] = status
        row["decided_by"] = decided_by
        self.add_event("job_status", f"Job {job_id} set to {status}.",
                       job_id=job_id)
        return copy.deepcopy(row)

    def get_automatic_applications(self):
        stored = self.get_setting("automatic_applications", {}) or {}
        return {"enabled": stored.get("enabled") is True, **stored}

    def set_automatic_applications(self, settings):
        self.set_setting("automatic_applications", dict(settings))
        return dict(settings)

    def discard_job(self, job_id, reason="", source="handoff"):
        row = self.jobs.get(job_id) or self.jobs.get(int(job_id))
        if row is None:
            raise KeyError(f"no job with id {job_id}")
        if row.get("status") == "discarded":
            return copy.deepcopy(row)
        reason = str(reason or "needs handoff")
        row.update(status="discarded", workflow_stage="discarded",
                   discard_reason=reason, discard_source=source,
                   discarded_at=datetime.now(timezone.utc).isoformat(),
                   submission_outcome="discarded_handoff",
                   blocked_reason=reason,
                   latest_word=f"Discarded, needs handoff: {reason}")
        self.add_event(
            "handoff_discarded",
            f"Discarded (needs handoff): {row.get('title')} at "
            f"{row.get('company')}. Reason: {reason}",
            job_id=job_id, metadata={"reason": reason})
        return copy.deepcopy(row)

    def approve_job_automatic(self, job_id, audit):
        row = self.jobs.get(job_id) or self.jobs.get(int(job_id))
        if row is None:
            raise KeyError(f"no job with id {job_id}")
        if row.get("status") == "discarded":
            raise PermissionError("discarded roles never approve")
        if not self.get_automatic_applications().get("enabled"):
            raise PermissionError("automatic applications are OFF")
        proof = (audit or {}).get("parameter_match") or []
        if not proof or not all(p.get("passed") is True for p in proof):
            raise PermissionError("parameter-match proof required")
        row.update(status="approved", workflow_stage="approved",
                   decided_by="automation")
        self.add_event("automatic_application_approved",
                       (audit or {}).get("message", "auto-approved"),
                       job_id=job_id,
                       metadata={"parameter_match": proof})
        return copy.deepcopy(row)


    # master CV file twins and packet CV files -------------------------
    def get_allow_text_fallback(self):
        return self.get_setting("allow_text_fallback", False) is True

    def set_allow_text_fallback(self, allowed):
        self.set_setting("allow_text_fallback", bool(allowed))
        return bool(allowed)

    def set_master_file(self, meta, content):
        fmt = str(meta.get("format") or "").lower()
        row = dict(meta)
        row.pop("text", None)
        row["data"] = bytes(content)
        row["sha256"] = hashlib.sha256(content).hexdigest()
        row["size_bytes"] = len(content)
        row["sha256_short"] = row["sha256"][:12]
        self.master_files[fmt] = row
        return self.get_master_file(fmt)

    def get_master_file(self, fmt, include_content=False):
        row = self.master_files.get(str(fmt or "").lower())
        if not row:
            return None
        out = copy.deepcopy(row)
        if not include_content:
            out.pop("data", None)
        return out

    def list_master_files(self, include_content=False):
        return {fmt: self.get_master_file(fmt, include_content)
                for fmt in ("pdf", "docx")}

    def master_file_status(self):
        files = self.list_master_files()
        held = [f for f, m in files.items() if m]
        return {"files": files, "held_formats": held,
                "twin_status": "stub master file status",
                "allow_text_fallback":
                    self.get_allow_text_fallback()}

    def save_packet_file(self, packet_id, job_id, meta, content=None):
        row = dict(meta or {})
        row["packet_id"] = packet_id
        row["job_id"] = job_id
        row["data"] = bytes(content) if content is not None else None
        if content is not None:
            row["sha256"] = hashlib.sha256(content).hexdigest()
            row["size_bytes"] = len(content)
        self.packet_files[packet_id] = row
        return self.get_packet_file(packet_id)

    def get_packet_file(self, packet_id, include_content=False):
        row = self.packet_files.get(packet_id)
        if row is None:
            try:
                row = self.packet_files.get(int(packet_id))
            except (TypeError, ValueError):
                row = None
        if not row:
            return None
        out = copy.deepcopy(row)
        if not include_content:
            out.pop("data", None)
        return out

    # packets --------------------------------------------------------------
    def save_packet(self, packet):
        data = dict(packet)
        diff = data.pop("diff_proof", None) or {}
        if isinstance(diff, dict):
            data.setdefault("diff_additions", diff.get("additions"))
            data.setdefault("diff_rewordings", diff.get("rewordings"))
            data.setdefault("diff_removed", diff.get("removed"))
        if data.get("status") is not None \
                and data["status"] not in PACKET_STATUSES:
            raise ValueError(f"unknown packet status: {data['status']!r}")
        if data.get("status") == "approved" \
                and data.get("decided_by") == "automation" \
                and self.get_setting("submit_mode") != "auto" \
                and not self.get_automatic_applications().get("enabled"):
            raise PermissionError(
                "automation cannot approve a packet outside Auto mode")
        if data.get("id") is not None:
            row = self.packets.get(data["id"])
            if row is None:
                raise KeyError(f"no packet with id {data['id']}")
            row.update({k: v for k, v in data.items()
                        if k != "id" and v is not None})
            return int(data["id"])
        packet_id = next(self._packet_ids)
        row = {"id": packet_id, "status": "ready"}
        row.update(data)
        row["id"] = packet_id
        self.packets[packet_id] = row
        return packet_id

    def _packet_out(self, row):
        out = copy.deepcopy(row)
        out["diff_proof"] = {
            "additions": out.get("diff_additions") or [],
            "rewordings": out.get("diff_rewordings") or [],
            "removed": out.get("diff_removed") or [],
        }
        out["packet_file"] = self.get_packet_file(out.get("id"))
        return out

    def get_packet(self, packet_id):
        row = self.packets.get(packet_id)
        if row is None:
            try:
                row = self.packets.get(int(packet_id))
            except (TypeError, ValueError):
                row = None
        return self._packet_out(row) if row else None

    def list_packets(self, job_id=None, status=None):
        rows = [self._packet_out(r) for r in self.packets.values()]
        if job_id is not None:
            rows = [r for r in rows if str(r.get("job_id")) == str(job_id)]
        if status is not None:
            rows = [r for r in rows if r.get("status") == status]
        return rows

    def set_packet_status(self, packet_id, status, decided_by=None):
        row = self.packets[int(packet_id)]
        row["status"] = status
        row["decided_by"] = decided_by
        return self._packet_out(row)

    # checklist / events / cursor -----------------------------------------
    def save_checklist_result(self, packet_id, items):
        normalised = [{"item": str(i.get("item") or i.get("name") or ""),
                       "passed": bool(i.get("passed")),
                       "detail": i.get("detail") or ""}
                      for i in items]
        self.checklists[packet_id] = {
            "packet_id": packet_id, "items": normalised,
            "all_passed": all(i["passed"] for i in normalised)}
        return len(self.checklists)

    def latest_checklist(self, packet_id):
        return copy.deepcopy(self.checklists.get(packet_id))

    def add_event(self, type, message, job_id=None, metadata=None):
        self.events.append({
            "type": type, "message": message, "job_id": job_id,
            "metadata": metadata or {},
            "created_at": datetime.now(timezone.utc).isoformat()})
        return len(self.events)

    def list_events(self, limit=50, job_id=None):
        rows = self.events
        if job_id is not None:
            rows = [e for e in rows if e.get("job_id") == job_id]
        return copy.deepcopy(rows[-limit:])

    def get_cursor(self, name, default=None):
        return self.cursors.get(name, default)

    def set_cursor(self, name, value):
        self.cursors[name] = value

    def add_referral(self, referral):
        self.referrals.append(dict(referral))
        return len(self.referrals)

    def list_referrals(self, job_id=None, status=None):
        return copy.deepcopy(self.referrals)

    def add_scan_run(self, run=None, **fields):
        self.scan_runs.append({**(run or {}), **fields})
        return len(self.scan_runs)

    def save_screening_answer(self, answer):
        self.screening.append(dict(answer))
        return len(self.screening)

    def list_screening_answers(self, job_id=None, **kw):
        rows = self.screening
        if job_id is not None:
            rows = [r for r in rows if str(r.get("job_id")) == str(job_id)]
        return copy.deepcopy(rows)

    def export_json(self, path):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"settings": self.settings}, fh)
        return path

    def import_json(self, path, replace=False):
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        self.settings.update(data.get("settings") or {})
        return {"imported": True}
