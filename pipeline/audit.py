"""Submission attempt audit trail.

Every attempt — submitted, blocked, refused, handed off, failed — is
one append-only record. Records form a SHA-256 hash chain so edits to
history are detectable. Secrets (tokens, passwords, credentials) are
stripped before anything is written. There is deliberately no update
or delete API.

Storage is JSON Lines (stdlib only). ``ATTEMPTS_TABLE_SQL`` documents
the equivalent relational shape for integrators who keep state in
SQLite; this module does not edit any existing schema.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

ATTEMPT_OUTCOMES = (
    "submitted", "submitted_unconfirmed", "blocked_linkedin",
    "blocked_captcha", "blocked_login", "blocked_duplicate",
    "blocked_rate_cap", "blocked_preflight", "refused_checklist",
    "refused_consent", "needs_user", "handoff", "email_sent",
    "email_drafted", "failed",
)

ATTEMPTS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS submission_attempts (
    attempt_id TEXT PRIMARY KEY,
    job_id TEXT,
    user_id TEXT NOT NULL,
    channel TEXT NOT NULL,          -- browser | email | handoff
    tier TEXT,                      -- clean | conditional | handoff
    outcome TEXT NOT NULL,
    approval_basis TEXT NOT NULL,   -- user | user_approved_role |
                                    -- user_opt_in | none
    consent_level TEXT,             -- L1 | L2 | L3
    checklist_passed INTEGER NOT NULL DEFAULT 0,
    confirmation_text TEXT,
    evidence_url TEXT,
    screenshot_path TEXT,
    blocked_reason TEXT,
    retry_of TEXT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
""".strip()

_SECRET_KEYS = ("token", "password", "secret", "credential", "api_key",
                "apikey", "authorization", "cookie")


def strip_secrets(value):
    """Recursively drop secret-looking keys before persisting."""
    if isinstance(value, dict):
        return {k: strip_secrets(v) for k, v in value.items()
                if not any(s in str(k).casefold() for s in _SECRET_KEYS)}
    if isinstance(value, (list, tuple)):
        return [strip_secrets(v) for v in value]
    return value


def _now_iso(now=None) -> str:
    if now is None:
        return datetime.now(timezone.utc).isoformat()
    if isinstance(now, datetime):
        return now.isoformat()
    return str(now)


@dataclass
class Attempt:
    job_id: object = None
    user_id: str = "default"
    channel: str = "browser"
    tier: str | None = None
    outcome: str = "failed"
    approval_basis: str = "none"
    consent_level: str | None = None
    checklist_passed: bool = False
    confirmation_text: str = ""
    evidence_url: str = ""
    screenshot_path: str | None = None
    blocked_reason: str = ""
    retry_of: str | None = None
    started_at: str = field(default_factory=lambda: _now_iso())
    finished_at: str | None = None
    metadata: dict = field(default_factory=dict)
    attempt_id: str = field(default_factory=lambda: secrets.token_hex(16))

    def __post_init__(self):
        if self.outcome not in ATTEMPT_OUTCOMES:
            raise ValueError(f"unknown attempt outcome: {self.outcome!r}")
        if self.approval_basis == "automation":
            raise ValueError(
                "automation is never the approval basis; use user, "
                "user_approved_role, user_opt_in, or none")
        if self.outcome == "submitted" and not self.confirmation_text:
            raise ValueError(
                "a submitted attempt needs verbatim confirmation text; "
                "otherwise record submitted_unconfirmed")
        self.metadata = strip_secrets(self.metadata or {})

    def to_dict(self) -> dict:
        return {
            "attempt_id": self.attempt_id, "job_id": self.job_id,
            "user_id": self.user_id, "channel": self.channel,
            "tier": self.tier, "outcome": self.outcome,
            "approval_basis": self.approval_basis,
            "consent_level": self.consent_level,
            "checklist_passed": bool(self.checklist_passed),
            "confirmation_text": self.confirmation_text,
            "evidence_url": self.evidence_url,
            "screenshot_path": self.screenshot_path,
            "blocked_reason": self.blocked_reason,
            "retry_of": self.retry_of,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "metadata": self.metadata,
        }


def _entry_hash(prev_hash: str, record: dict) -> str:
    payload = prev_hash + json.dumps(record, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class AuditTrail:
    """Append-only, hash-chained attempt log (memory + optional JSONL)."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self._records: list[dict] = []
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._records.append(json.loads(line))

    def append(self, attempt: Attempt) -> dict:
        record = attempt.to_dict()
        prev = self._records[-1]["entry_hash"] if self._records else "GENESIS"
        record["prev_hash"] = prev
        record["entry_hash"] = _entry_hash(prev, record)
        self._records.append(record)
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, default=str) + "\n")
        return dict(record)

    def records(self, *, user_id=None, job_id=None) -> list[dict]:
        rows = self._records
        if user_id is not None:
            rows = [r for r in rows if r.get("user_id") == user_id]
        if job_id is not None:
            rows = [r for r in rows if str(r.get("job_id")) == str(job_id)]
        return [dict(r) for r in rows]

    def verify_chain(self) -> bool:
        prev = "GENESIS"
        for record in self._records:
            body = {k: v for k, v in record.items() if k != "entry_hash"}
            if record.get("prev_hash") != prev:
                return False
            if _entry_hash(prev, body) != record.get("entry_hash"):
                return False
            prev = record["entry_hash"]
        return True

    def submissions_on(self, day, user_id="default") -> int:
        """Confirmed/unconfirmed submissions on a date (daily-limit input)."""
        day_str = day.isoformat() if hasattr(day, "isoformat") else str(day)
        day_str = day_str[:10]
        return sum(
            1 for r in self._records
            if r.get("user_id") == user_id
            and r.get("outcome") in ("submitted", "submitted_unconfirmed",
                                     "email_sent")
            and str(r.get("started_at", ""))[:10] == day_str)
