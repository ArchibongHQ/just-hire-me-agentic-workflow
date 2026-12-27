"""Portable SQLite state store for Just Hire Me (Agentic Workflow).

Standard library only. One SQLite file holds settings, jobs, packets,
referrals, events, scan runs, checklist results, screening answers,
the salary benchmark table, and batch cursors.

Safety rules enforced here, not only in prompts: automation never
approves a role on its own. ``set_job_status(..., "approved",
decided_by=...)`` raises :class:`PermissionError` unless
``decided_by == "user"``; the same guard applies when a job is saved
already approved. The one other approval path is
``approve_job_automatic``, which needs the user's automatic-
applications preset ON in Settings plus parameter-match proof, and
writes the audit event itself. The toggle ships OFF and seeding
never turns it on.

Needs-handoff roles are discarded, not parked: ``discard_job``
moves a role to the terminal ``discarded`` status with its reason
in the tracker fields and history. A discarded role cannot be
approved, applied, or resurrected by a later hunt merge.

Every successful submission notifies the user. Recording evidence
with a confirmation receipt enqueues one row in the notification
outbox (migration v6), unique on evidence id so retries never
double-notify. The agent drains the outbox after every submission
batch and sends each alert promptly in chat, one message per
submission, hyperlinked to that submission on the tracker. Failed
and discarded roles never notify as success. Backfilled and other
historical evidence is suppressed, never alerted. The master CV
file the user uploads (PDF and/or DOCX twins, migration v7) is
stored as bytes with its hash; packets carry the exact tailored
file built from it, and evidence records that file hash lineage.
Alerts ship ON;
turning them off enqueues suppressed rows with the reason kept for
audit, and quiet hours defer delivery instead of dropping it.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

class _MaterialisedCursor:
    """Rows fetched under the store lock, safe to read in any thread."""

    def __init__(self, rows, lastrowid, rowcount):
        self._rows = list(rows)
        self.lastrowid = lastrowid
        self.rowcount = rowcount

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def __iter__(self):
        return iter(self.fetchall())


class _LockedConnection:
    """Serialise every SQLite call. Parallel pipeline workers share
    one store; an unlocked read racing a write raises sqlite misuse
    errors and drops items. Materialising rows under the lock keeps
    reads and writes atomic without serialising the workers."""

    def __init__(self, conn, lock):
        self._conn = conn
        self._lock = lock

    @property
    def row_factory(self):
        return self._conn.row_factory

    @row_factory.setter
    def row_factory(self, value):
        self._conn.row_factory = value

    def execute(self, sql, parameters=()):
        with self._lock:
            cursor = self._conn.execute(sql, parameters)
            return _MaterialisedCursor(cursor.fetchall(),
                                       cursor.lastrowid, cursor.rowcount)

    def executemany(self, sql, parameters):
        with self._lock:
            cursor = self._conn.executemany(sql, parameters)
            return _MaterialisedCursor([], cursor.lastrowid,
                                       cursor.rowcount)

    def executescript(self, sql):
        with self._lock:
            return self._conn.executescript(sql)

    def commit(self):
        with self._lock:
            self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()


__all__ = [
    "Store",
    "SaveResult",
    "assign_ring",
    "canonicalize_url",
    "strip_secrets",
    "RINGS",
    "JOB_STATUSES",
    "PACKET_STATUSES",
    "ELIGIBILITY_TAGS",
    "SALARY_BENCHMARK_SEED",
    "SCHEMA_VERSION",
    "TRACKER_DETAIL_COLUMNS",
    "DISCARD_COLUMNS",
    "COVER_LETTER_MODES",
    "RESUME_UPLOAD_VALUES",
    "RESUME_FORM_VALUES",
    "PRIORITY_VALUES",
    "EVIDENCE_REQUIRED_FIELDS",
    "DISPATCH_STATUSES",
    "NOTIFICATION_CHANNELS",
    "NOTIFICATION_STATUSES",
    "NOTIFICATION_DEFAULTS",
    "MASTER_FILE_FORMATS",
    "PACKET_FILE_SOURCES",
    "PROFILE_SOURCE_KINDS",
    "CLAIM_KINDS",
    "ARTIFACT_KINDS",
    "ARTIFACT_STATUSES",
]

RINGS = ("ring1", "ring2", "ring3", "unknown", "stale")
JOB_STATUSES = ("pending", "approved", "skipped", "filtered", "applied",
                "discarded")
PACKET_STATUSES = ("ready", "approved", "submitted", "rejected")
ELIGIBILITY_TAGS = (
    "home_country",
    "region",
    # Legacy aliases from the first shipped defaults; still accepted
    # so existing databases keep working. New code writes the two
    # generic tags above.
    "nigeria",
    "emea_africa",
    "worldwide",
    "relocation_sponsorship",
    "country_restricted",
    "unclear",
)
DECIDERS = ("user", "automation")

_SECRET_RE = re.compile(
    r"password|passwd|token|secret|credential|api[_-]?key|private[_-]?key",
    re.IGNORECASE,
)

# Salary benchmark EXAMPLE template: floor-target-stretch, base
# salary. These rows are a starting example for one role family in a
# few regions, not a universal table. During setup the agent asks
# the user's role and region and helps them replace the rows with
# their own. Levels are generic: Associate, Mid, Senior,
# Lead/Principal, Director/VP. Every cell is editable through
# set_salary_benchmark() / the salary_benchmark table, and new
# regions can be added the same way.
# (region, currency, period, level, floor, target, stretch)
SALARY_BENCHMARK_SEED = [
    ("Nigeria", "NGN", "month", "Associate", 350_000, 500_000, 700_000),
    ("Nigeria", "NGN", "month", "Mid", 600_000, 900_000, 1_200_000),
    ("Nigeria", "NGN", "month", "Senior", 1_000_000, 1_500_000, 2_000_000),
    ("Nigeria", "NGN", "month", "Lead/Principal", 1_500_000, 2_000_000, 2_500_000),
    ("Nigeria", "NGN", "month", "Director/VP", 2_000_000, 2_800_000, 4_000_000),
    ("US", "USD", "year", "Associate", 90_000, 110_000, 130_000),
    ("US", "USD", "year", "Mid", 135_000, 165_000, 195_000),
    ("US", "USD", "year", "Senior", 165_000, 190_000, 220_000),
    ("US", "USD", "year", "Lead/Principal", 195_000, 230_000, 270_000),
    ("US", "USD", "year", "Director/VP", 220_000, 270_000, 340_000),
    ("UK", "GBP", "year", "Associate", 45_000, 55_000, 65_000),
    ("UK", "GBP", "year", "Mid", 65_000, 80_000, 95_000),
    ("UK", "GBP", "year", "Senior", 90_000, 105_000, 125_000),
    ("UK", "GBP", "year", "Lead/Principal", 110_000, 130_000, 150_000),
    ("UK", "GBP", "year", "Director/VP", 140_000, 170_000, 220_000),
    ("EU", "EUR", "year", "Associate", 50_000, 58_000, 68_000),
    ("EU", "EUR", "year", "Mid", 65_000, 78_000, 92_000),
    ("EU", "EUR", "year", "Senior", 85_000, 100_000, 120_000),
    ("EU", "EUR", "year", "Lead/Principal", 100_000, 120_000, 140_000),
    ("EU", "EUR", "year", "Director/VP", 125_000, 150_000, 185_000),
    ("UAE", "AED", "month", "Associate", 13_000, 16_000, 20_000),
    ("UAE", "AED", "month", "Mid", 19_000, 24_000, 30_000),
    ("UAE", "AED", "month", "Senior", 27_000, 32_000, 38_000),
    ("UAE", "AED", "month", "Lead/Principal", 32_000, 38_000, 45_000),
    ("UAE", "AED", "month", "Director/VP", 45_000, 55_000, 70_000),
    ("Saudi", "SAR", "month", "Associate", 12_000, 15_000, 18_000),
    ("Saudi", "SAR", "month", "Mid", 18_000, 23_000, 28_000),
    ("Saudi", "SAR", "month", "Senior", 28_000, 35_000, 42_000),
    ("Saudi", "SAR", "month", "Lead/Principal", 35_000, 42_000, 52_000),
    ("Saudi", "SAR", "month", "Director/VP", 45_000, 55_000, 68_000),
    ("Remote-global", "USD", "year", "Associate", 45_000, 60_000, 80_000),
    ("Remote-global", "USD", "year", "Mid", 70_000, 90_000, 120_000),
    ("Remote-global", "USD", "year", "Senior", 95_000, 125_000, 160_000),
    ("Remote-global", "USD", "year", "Lead/Principal", 125_000, 155_000, 190_000),
    ("Remote-global", "USD", "year", "Director/VP", 150_000, 190_000, 240_000),
]

_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company TEXT,
    title TEXT,
    location TEXT,
    work_mode TEXT,
    industry TEXT,
    role_family TEXT,
    source TEXT,
    job_url TEXT,
    apply_url TEXT,
    canonical_url TEXT UNIQUE,
    date_posted TEXT,
    ring TEXT NOT NULL DEFAULT 'unknown'
        CHECK (ring IN ('ring1','ring2','ring3','unknown','stale')),
    fit_score REAL,
    fit TEXT,
    fit_reason TEXT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','approved','skipped','filtered','applied',
                           'discarded')),
    workflow_stage TEXT,
    eligibility TEXT
        CHECK (eligibility IS NULL OR eligibility IN
            ('home_country','region','nigeria','emea_africa','worldwide',
             'relocation_sponsorship',
             'country_restricted','unclear')),
    eligibility_note TEXT,
    whitelist_match TEXT,
    blacklist_match TEXT,
    yc_badge INTEGER NOT NULL DEFAULT 0,
    funded_badge INTEGER NOT NULL DEFAULT 0,
    funding_evidence TEXT,
    decided_at TEXT,
    decided_by TEXT CHECK (decided_by IS NULL OR decided_by IN ('user','automation')),
    promoted_from_manual INTEGER NOT NULL DEFAULT 0,
    promoted_at TEXT,
    submission_outcome TEXT,
    confirmation_text TEXT,
    blocked_reason TEXT,
    submitting_since TEXT,
    submission_retry_count INTEGER NOT NULL DEFAULT 0,
    tailoring_error TEXT,
    job_description TEXT,
    notes TEXT,
    follow_up_date TEXT,
    salary_min REAL,
    salary_max REAL,
    salary_currency TEXT,
    salary_period TEXT,
    salary_text TEXT,
    salary_answer REAL,
    salary_answer_currency TEXT,
    salary_answer_source TEXT,
    applied_at TEXT,
    application_method TEXT,
    proof_url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS packets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    tailored_resume TEXT,
    cover_letter TEXT,
    ats_score REAL,
    keywords_matched TEXT NOT NULL DEFAULT '[]',
    keywords_missing TEXT NOT NULL DEFAULT '[]',
    diff_additions TEXT NOT NULL DEFAULT '[]',
    diff_rewordings TEXT NOT NULL DEFAULT '[]',
    diff_removed TEXT NOT NULL DEFAULT '[]',
    requirement_evidence_map TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'ready'
        CHECK (status IN ('ready','approved','submitted','rejected')),
    reviewer_notes TEXT,
    decided_at TEXT,
    decided_by TEXT CHECK (decided_by IS NULL OR decided_by IN ('user','automation')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS referrals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    person_name TEXT,
    company TEXT,
    role TEXT,
    contact_url TEXT,
    asked_date TEXT,
    status TEXT,
    outcome TEXT,
    notes TEXT,
    draft_message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    message TEXT NOT NULL,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scan_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT,
    status TEXT,
    started_at TEXT,
    finished_at TEXT,
    found_count INTEGER,
    saved_count INTEGER,
    summary TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS checklist_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    packet_id INTEGER NOT NULL REFERENCES packets(id) ON DELETE CASCADE,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    items TEXT NOT NULL DEFAULT '[]',
    item_count INTEGER NOT NULL DEFAULT 0,
    passed_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    all_passed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS screening_answers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
    packet_id INTEGER REFERENCES packets(id) ON DELETE SET NULL,
    question TEXT,
    answer TEXT,
    category TEXT,
    country TEXT,
    is_knockout INTEGER NOT NULL DEFAULT 0,
    flagged INTEGER NOT NULL DEFAULT 0,
    note TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS salary_benchmark (
    region TEXT NOT NULL,
    level TEXT NOT NULL,
    currency TEXT NOT NULL,
    period TEXT NOT NULL,
    floor REAL NOT NULL,
    target REAL NOT NULL,
    stretch REAL NOT NULL,
    PRIMARY KEY (region, level)
);
CREATE TABLE IF NOT EXISTS cursors (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

_SCHEMA_V2 = """
CREATE INDEX IF NOT EXISTS idx_jobs_status_ring ON jobs(status, ring);
CREATE INDEX IF NOT EXISTS idx_jobs_company_title ON jobs(lower(company), lower(title));
CREATE INDEX IF NOT EXISTS idx_packets_job ON packets(job_id, status);
CREATE INDEX IF NOT EXISTS idx_events_job ON events(job_id, id);
CREATE INDEX IF NOT EXISTS idx_checklist_packet ON checklist_results(packet_id, id);
CREATE INDEX IF NOT EXISTS idx_referrals_job ON referrals(job_id);
"""

# Tracker human-detail columns (migration v3). These are the columns a
# person keeps by hand on a detailed tracker: who they know there,
# whether a cover letter and resume went in and how, the latest word,
# contact 1, SHADE (the real story behind the outcome), priority, flag.
TRACKER_DETAIL_COLUMNS = [
    "connections", "cover_letter_mode", "resume_variant",
    "resume_upload", "resume_form_filled", "latest_word",
    "latest_word_date", "contact_name", "contact_email", "shade",
    "priority", "flag",
]
COVER_LETTER_MODES = ("yes", "no", "website", "no option", "unknown")
RESUME_UPLOAD_VALUES = ("yes", "no", "unknown")
RESUME_FORM_VALUES = ("yes", "no", "Indeed", "unknown")
PRIORITY_VALUES = ("high", "normal", "low")

_SCHEMA_V3 = "\n".join(
    f"ALTER TABLE jobs ADD COLUMN {column} TEXT;"
    for column in TRACKER_DETAIL_COLUMNS
) + "\n"

# Discard columns (migration v4). A needs-handoff role is discarded
# with its reason on the row; the status CHECK gains 'discarded' by
# rebuilding the jobs table in init_db (SQLite cannot widen a CHECK
# in place).
DISCARD_COLUMNS = ["discard_reason", "discard_source", "discarded_at"]
_SCHEMA_V4 = "\n".join(
    f"ALTER TABLE jobs ADD COLUMN {column} TEXT;"
    for column in DISCARD_COLUMNS
) + "\n"

# Submission evidence and per-application dispatch (migration v5).
# Evidence is immutable: triggers refuse UPDATE and DELETE, one row per
# submitted application, content hash over the canonical record.
# Dispatch is one task record per approved application. Batch claiming
# is retired: each application carries its own agent task, queue state,
# wait reason and attempt chain.
EVIDENCE_REQUIRED_FIELDS = (
    "cv_as_sent", "cover_letter_as_sent", "screening_qa",
    "salary_answer", "apply_route", "apply_url", "submitted_at",
    "confirmation_receipt", "attempt_chain",
)
DISPATCH_STATUSES = ("queued", "dispatched", "running", "completed",
                     "blocked", "failed", "discarded", "waiting")
_SCHEMA_V5 = """
CREATE TABLE IF NOT EXISTS submission_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE RESTRICT,
    packet_id INTEGER REFERENCES packets(id) ON DELETE SET NULL,
    dispatch_id INTEGER,
    cv_as_sent TEXT,
    cover_letter_as_sent TEXT,
    cover_letter_mode TEXT,
    screening_qa TEXT NOT NULL DEFAULT '[]',
    salary_answer TEXT NOT NULL DEFAULT '{}',
    apply_route TEXT,
    apply_url TEXT,
    submitted_at TEXT,
    confirmation_receipt TEXT,
    attempt_chain TEXT NOT NULL DEFAULT '[]',
    completeness TEXT NOT NULL DEFAULT 'incomplete'
        CHECK (completeness IN ('complete','incomplete')),
    missing_fields TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'live',
    content_hash TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS submission_evidence_no_update
BEFORE UPDATE ON submission_evidence
BEGIN SELECT RAISE(ABORT, 'submission evidence is immutable'); END;
CREATE TRIGGER IF NOT EXISTS submission_evidence_no_delete
BEFORE DELETE ON submission_evidence
BEGIN SELECT RAISE(ABORT, 'submission evidence is immutable'); END;
CREATE TABLE IF NOT EXISTS dispatch_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
    packet_id INTEGER REFERENCES packets(id) ON DELETE SET NULL,
    kind TEXT NOT NULL DEFAULT 'application',
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued','dispatched','running','completed',
                          'blocked','failed','discarded')),
    site TEXT,
    agent_id TEXT,
    wait_reason TEXT,
    eta_at TEXT,
    attempts TEXT NOT NULL DEFAULT '[]',
    result TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    dispatched_at TEXT,
    started_at TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_dispatch_status_site
    ON dispatch_tasks(status, site);
CREATE INDEX IF NOT EXISTS idx_evidence_job ON submission_evidence(job_id);
"""

# Submission-success notification outbox (migration v6). One row per
# successful submission, unique on evidence id: recording the same
# evidence again, or retrying a drain, can never notify twice. The
# payload holds the formatted message and its tracker deep link.
# Status flow: pending to sent (agent chat or webhook delivered),
# pending stays pending on a failed webhook attempt with attempts
# counted, suppressed for historical evidence and for alerts the
# user switched off, failed only when a caller gives up for good.
# Quiet hours defer a pending row through deferred_until; nothing
# is dropped for being quiet.
NOTIFICATION_CHANNELS = ("agent_chat", "webhook", "telegram")
NOTIFICATION_STATUSES = ("pending", "sent", "suppressed", "failed")
NOTIFICATION_DEFAULTS = {
    "enabled": True,
    "channel": "agent_chat",
    "webhook_url": "",
    "quiet_hours_start": None,
    "quiet_hours_end": None,
    "timezone": "Africa/Lagos",
    "tracker_base_url": "http://localhost:8766",
}
_SCHEMA_V6 = """
CREATE TABLE IF NOT EXISTS notification_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id INTEGER NOT NULL UNIQUE
        REFERENCES submission_evidence(id) ON DELETE RESTRICT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','sent','suppressed','failed')),
    channel TEXT NOT NULL DEFAULT 'agent_chat'
        CHECK (channel IN ('agent_chat','webhook','telegram')),
    payload TEXT NOT NULL DEFAULT '{}',
    suppressed_reason TEXT,
    deferred_until TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);
CREATE INDEX IF NOT EXISTS idx_notifications_status
    ON notification_outbox(status, id);
CREATE INDEX IF NOT EXISTS idx_notifications_job
    ON notification_outbox(job_id);
"""

# Master CV file preservation (migration v7). The file the user
# uploads is the design: original PDF and/or DOCX bytes are stored
# with hash, size, page count and headings, twins kept apart. Each
# packet carries the exact tailored file built from the master
# (words edited inside the DOCX, or the PDF master bytes unchanged),
# never a plain re-render. Evidence gains the uploaded file hash,
# size, pages, format, filename, master hash and design proof.
MASTER_FILE_FORMATS = ("pdf", "docx")
PACKET_FILE_SOURCES = (
    "docx_master_tailored", "docx_master_tailored_converted",
    "pdf_master_unchanged", "text_fallback_labelled",
    "agent_supplied_file", "no_master_file",
    "blocked_no_accepted_format",
)
_SCHEMA_V7 = """
CREATE TABLE IF NOT EXISTS master_files (
    format TEXT PRIMARY KEY CHECK (format IN ('pdf','docx')),
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    page_count INTEGER,
    headings TEXT NOT NULL DEFAULT '[]',
    content BLOB NOT NULL,
    uploaded_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS packet_files (
    packet_id INTEGER PRIMARY KEY
        REFERENCES packets(id) ON DELETE CASCADE,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    filename TEXT,
    format TEXT,
    source TEXT,
    sha256 TEXT,
    master_format TEXT,
    master_sha256 TEXT,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    page_count INTEGER,
    headings TEXT NOT NULL DEFAULT '[]',
    proof TEXT NOT NULL DEFAULT '{}',
    flags TEXT NOT NULL DEFAULT '[]',
    content BLOB,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_packet_files_job ON packet_files(job_id);
ALTER TABLE submission_evidence ADD COLUMN cv_file_sha256 TEXT;
ALTER TABLE submission_evidence ADD COLUMN cv_file_size_bytes INTEGER;
ALTER TABLE submission_evidence ADD COLUMN cv_file_page_count INTEGER;
ALTER TABLE submission_evidence ADD COLUMN cv_file_format TEXT;
ALTER TABLE submission_evidence ADD COLUMN cv_filename TEXT;
ALTER TABLE submission_evidence ADD COLUMN cv_master_sha256 TEXT;
ALTER TABLE submission_evidence ADD COLUMN cv_design_proof TEXT;
"""
# Self-improvement and filter evidence (migration v8, v0.6.0).
# Jobs carry the explainable fit reasons list and the eligibility
# evidence that produced the tag. The outcomes log is the audit
# trail for every self-improvement action: what changed, from what,
# to what, why, and how to reverse it.
_SCHEMA_V8 = """
ALTER TABLE jobs ADD COLUMN fit_reasons TEXT NOT NULL DEFAULT '[]';
ALTER TABLE jobs ADD COLUMN eligibility_evidence TEXT NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS self_improve_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}',
    reversible INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_self_improve_outcomes_id
    ON self_improve_outcomes(id);
"""
# Waiting dispatch status (migration v9, v0.6.8). An unhealable
# block (user knockout review, duplicate, eligibility) marks its
# dispatch record waiting instead of requeueing every pass. SQLite
# cannot widen a CHECK in place, so the table is rebuilt and every
# row copied across.
_SCHEMA_V9 = """
CREATE TABLE dispatch_tasks_v9 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
    packet_id INTEGER REFERENCES packets(id) ON DELETE SET NULL,
    kind TEXT NOT NULL DEFAULT 'application',
    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued','dispatched','running','completed',
                          'blocked','failed','discarded','waiting')),
    site TEXT,
    agent_id TEXT,
    wait_reason TEXT,
    eta_at TEXT,
    attempts TEXT NOT NULL DEFAULT '[]',
    result TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    dispatched_at TEXT,
    started_at TEXT,
    finished_at TEXT
);
INSERT INTO dispatch_tasks_v9 SELECT * FROM dispatch_tasks;
DROP TABLE dispatch_tasks;
ALTER TABLE dispatch_tasks_v9 RENAME TO dispatch_tasks;
CREATE INDEX IF NOT EXISTS idx_dispatch_status_site
    ON dispatch_tasks(status, site);
"""
# Gate reason codes (migration v10, v0.7.0 Phase 0 honesty).
# Record-only: why a role was shown, filtered, parked or discarded,
# with evidence. Recording never changes a decision.
_SCHEMA_V10 = """
CREATE TABLE IF NOT EXISTS gate_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    verdict TEXT NOT NULL,
    rule_codes TEXT NOT NULL DEFAULT '[]',
    evidence TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'classify',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gate_events_job
    ON gate_events(job_id, id);
"""

# Proof spine (migration v11, v0.8.0 Phase 1). Every claim about the
# user traces to a profile source (file, JSON Resume, manual text or
# master CV twin) and starts unreviewed: unreviewed claims never
# explain a role or feed fit until the user reviews them. claim_fts
# is an FTS5 external-content index over claim text, kept in sync by
# triggers; delete_profile_source clears FTS rows explicitly because
# foreign-key cascades do not fire triggers. Requirements are what a
# role asks for; requirement_evidence links them to claims. Fit v2
# surfacing columns are additive and record-only: the stored
# fit_score and the fit bar never change here.
PROFILE_SOURCE_KINDS = ("file", "json_resume", "manual", "master_cv",
                        "github", "portfolio", "linkedin_zip")
CLAIM_KINDS = ("experience", "skill", "education", "certification",
               "project", "achievement", "language", "summary",
               "responsibility", "qualification", "other")
_SCHEMA_V11_TABLES = """
CREATE TABLE IF NOT EXISTS profile_source (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL
        CHECK (kind IN ('file','json_resume','manual','master_cv',
                        'github','portfolio','linkedin_zip')),
    label TEXT NOT NULL,
    filename TEXT,
    content_hash TEXT NOT NULL,
    location TEXT,
    location_status TEXT NOT NULL DEFAULT 'not_stated'
        CHECK (location_status IN ('detected','not_stated')),
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (kind, content_hash)
);
CREATE TABLE IF NOT EXISTS claim (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_id INTEGER NOT NULL
        REFERENCES profile_source(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'other',
    text TEXT NOT NULL,
    normalized_hash TEXT NOT NULL,
    section TEXT,
    detail TEXT NOT NULL DEFAULT '{}',
    confidence REAL,
    reviewed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (source_id, kind, normalized_hash)
);
CREATE INDEX IF NOT EXISTS idx_claim_source ON claim(source_id, id);
CREATE INDEX IF NOT EXISTS idx_claim_reviewed ON claim(reviewed, id);
CREATE TABLE IF NOT EXISTS claim_edge (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_claim_id INTEGER NOT NULL
        REFERENCES claim(id) ON DELETE CASCADE,
    to_claim_id INTEGER NOT NULL
        REFERENCES claim(id) ON DELETE CASCADE,
    relation TEXT NOT NULL DEFAULT 'supports',
    created_at TEXT NOT NULL,
    UNIQUE (from_claim_id, to_claim_id, relation),
    CHECK (from_claim_id <> to_claim_id)
);
CREATE INDEX IF NOT EXISTS idx_claim_edge_from
    ON claim_edge(from_claim_id);
CREATE INDEX IF NOT EXISTS idx_claim_edge_to
    ON claim_edge(to_claim_id);
CREATE VIRTUAL TABLE IF NOT EXISTS claim_fts USING fts5(
    text, kind, section, content='claim', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS claim_fts_insert
AFTER INSERT ON claim BEGIN
    INSERT INTO claim_fts(rowid, text, kind, section)
    VALUES (new.id, new.text, new.kind, COALESCE(new.section, ''));
END;
CREATE TRIGGER IF NOT EXISTS claim_fts_delete
AFTER DELETE ON claim BEGIN
    INSERT INTO claim_fts(claim_fts, rowid, text, kind, section)
    VALUES ('delete', old.id, old.text, old.kind, COALESCE(old.section, ''));
END;
CREATE TRIGGER IF NOT EXISTS claim_fts_update
AFTER UPDATE OF text, kind, section ON claim BEGIN
    INSERT INTO claim_fts(claim_fts, rowid, text, kind, section)
    VALUES ('delete', old.id, old.text, old.kind, COALESCE(old.section, ''));
    INSERT INTO claim_fts(rowid, text, kind, section)
    VALUES (new.id, new.text, new.kind, COALESCE(new.section, ''));
END;
CREATE TABLE IF NOT EXISTS requirement (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'requirement',
    normalized_hash TEXT NOT NULL,
    source_text TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (job_id, normalized_hash)
);
CREATE INDEX IF NOT EXISTS idx_requirement_job
    ON requirement(job_id, id);
CREATE TABLE IF NOT EXISTS requirement_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    requirement_id INTEGER NOT NULL
        REFERENCES requirement(id) ON DELETE CASCADE,
    claim_id INTEGER NOT NULL REFERENCES claim(id) ON DELETE CASCADE,
    strength REAL,
    note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (requirement_id, claim_id)
);
CREATE INDEX IF NOT EXISTS idx_req_evidence_req
    ON requirement_evidence(requirement_id);
CREATE INDEX IF NOT EXISTS idx_req_evidence_claim
    ON requirement_evidence(claim_id);
"""
_SCHEMA_V11_JOB_COLUMNS = (
    ("fit_breakdown", "TEXT NOT NULL DEFAULT '{}'"),
    ("fit_model_version", "TEXT"),
)
# Phase 3 reach (migration v13): closed-role detection and cities.
_SCHEMA_V13_JOB_COLUMNS = (
    ("closed_at", "TEXT"),
    ("missed_sweeps", "INTEGER NOT NULL DEFAULT 0"),
    ("cities", "TEXT NOT NULL DEFAULT '[]'"),
    ("closed_evidence", "TEXT"),
)

# Artifact suite (migration v12, v0.9.0 Phase 2). Six kinds, no
# X DM, enforced by CHECK. Every generation is a new version;
# failures are rows too, status failed with a transient or
# permanent class, and a failed row never counts as ready. PDF
# artifacts reference packet_files or master_files through
# source_ref and keep sha256 plus master_sha256 lineage; the
# bytes stay where they already live. Packet files and cover
# letters migrate by reference when v12 lands.
ARTIFACT_KINDS = ("tailored_resume_pdf", "full_cv_pdf",
                  "cover_letter", "cold_email", "linkedin_note",
                  "founder_three_liner")
ARTIFACT_STATUSES = ("ready", "failed")
_SCHEMA_V12 = """
CREATE TABLE IF NOT EXISTS artifact (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    packet_id INTEGER NOT NULL
        REFERENCES packets(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN
        ('tailored_resume_pdf','full_cv_pdf','cover_letter',
         'cold_email','linkedin_note','founder_three_liner')),
    version INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'ready'
        CHECK (status IN ('ready','failed')),
    content_text TEXT NOT NULL DEFAULT '',
    filename TEXT,
    format TEXT,
    sha256 TEXT,
    master_sha256 TEXT,
    source_ref TEXT,
    model_or_rules TEXT NOT NULL DEFAULT 'rules_only_no_model_v1',
    input_claim_ids TEXT NOT NULL DEFAULT '[]',
    coverage_json TEXT NOT NULL DEFAULT '{}',
    writing_json TEXT NOT NULL DEFAULT '{}',
    draft_only INTEGER NOT NULL DEFAULT 0,
    failure_class TEXT
        CHECK (failure_class IS NULL OR failure_class IN
            ('transient','permanent')),
    failure_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (packet_id, kind, version)
);
CREATE INDEX IF NOT EXISTS idx_artifact_packet
    ON artifact(packet_id, kind, version);
CREATE INDEX IF NOT EXISTS idx_artifact_job
    ON artifact(job_id, id);
"""

# Instrument transition log (migration v14, Phase 4). Every status
# change for a job, packet or dispatch lands here exactly once and
# can never be edited or deleted: triggers refuse UPDATE and DELETE,
# the same immutability rule as submission evidence. The log is the
# audit spine behind the activity stream and the delta digest.
_SCHEMA_V14 = """
CREATE TABLE IF NOT EXISTS transition_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity TEXT NOT NULL
        CHECK (entity IN ('job','packet','dispatch')),
    entity_id INTEGER NOT NULL,
    job_id INTEGER,
    from_status TEXT,
    to_status TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system',
    reason TEXT NOT NULL DEFAULT '',
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_transition_entity
    ON transition_log(entity, entity_id, id);
CREATE INDEX IF NOT EXISTS idx_transition_job
    ON transition_log(job_id, id);
CREATE TRIGGER IF NOT EXISTS transition_log_no_update
BEFORE UPDATE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition log is immutable'); END;
CREATE TRIGGER IF NOT EXISTS transition_log_no_delete
BEFORE DELETE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition log is immutable'); END;
"""

# Telegram alert channel (migration v15). The outbox channel CHECK
# gains 'telegram'; older files get the table rebuilt with every row
# kept. The bot token is never stored here: it comes from secure
# storage at send time (see docs/telegram-alerts.md).
_SCHEMA_V15 = ""

# Cover template bank record on packets (migration v16): the
# selected template ids, bank version and rendered cover page
# count the checklist hard gate reads.
_SCHEMA_V16 = """
ALTER TABLE packets ADD COLUMN cover_template_ids TEXT NOT NULL DEFAULT '[]';
ALTER TABLE packets ADD COLUMN cover_bank_version INTEGER;
ALTER TABLE packets ADD COLUMN cover_rendered_pages INTEGER;
"""

# YC no-date exception evidence (migration v17): the labelled record
# that a Y Combinator role matching the preferred title family was
# not held for its missing posting date. Empty object means the
# exception was never applied to the role.
_SCHEMA_V17 = """
ALTER TABLE jobs ADD COLUMN yc_no_date_exception TEXT NOT NULL DEFAULT '{}';
"""

MIGRATIONS = [(1, _SCHEMA_V1), (2, _SCHEMA_V2), (3, _SCHEMA_V3),
              (4, _SCHEMA_V4), (5, _SCHEMA_V5), (6, _SCHEMA_V6),
              (7, _SCHEMA_V7), (8, _SCHEMA_V8), (9, _SCHEMA_V9),
              (10, _SCHEMA_V10), (11, _SCHEMA_V11_TABLES),
              (12, _SCHEMA_V12), (13, ""), (14, _SCHEMA_V14),
              (15, _SCHEMA_V15), (16, _SCHEMA_V16), (17, _SCHEMA_V17)]
SCHEMA_VERSION = MIGRATIONS[-1][0]

JOB_COLUMNS = [
    "company", "title", "location", "work_mode", "industry", "role_family",
    "source", "job_url", "apply_url", "canonical_url", "date_posted", "ring",
    "fit_score", "fit", "fit_reason", "status", "workflow_stage",
    "eligibility", "eligibility_note", "whitelist_match", "blacklist_match",
    "yc_badge", "funded_badge", "funding_evidence", "decided_at", "decided_by",
    "promoted_from_manual", "promoted_at", "submission_outcome",
    "confirmation_text", "blocked_reason", "submitting_since",
    "submission_retry_count", "tailoring_error", "job_description", "notes",
    "follow_up_date", "salary_min", "salary_max", "salary_currency",
    "salary_period", "salary_text", "salary_answer", "salary_answer_currency",
    "salary_answer_source", "applied_at", "application_method", "proof_url",
    "connections", "cover_letter_mode", "resume_variant", "resume_upload",
    "resume_form_filled", "latest_word", "latest_word_date", "contact_name",
    "contact_email", "shade", "priority", "flag",
    "discard_reason", "discard_source", "discarded_at",
    "fit_reasons", "eligibility_evidence", "yc_no_date_exception",
    "closed_at", "missed_sweeps", "cities", "closed_evidence",
]

# Input aliases accepted by save_job / update_job, mapped to columns.
JOB_ALIASES = {
    "url": "job_url",
    "external_apply_url": "apply_url",
    "posted_at": "date_posted",
    "posting_date": "date_posted",
    "description": "job_description",
    "whitelist_keyword": "whitelist_match",
    "blacklist_keyword": "blacklist_match",
    "yc_backed": "yc_badge",
    "is_yc": "yc_badge",
    "funded": "funded_badge",
    "badge_evidence": "funding_evidence",
    "funding_note": "funding_evidence",
    "confirmation": "confirmation_text",
    "stage": "workflow_stage",
    "cover_letter": "cover_letter_mode",
}

PACKET_COLUMNS = [
    "job_id", "tailored_resume", "cover_letter", "ats_score",
    "keywords_matched", "keywords_missing", "diff_additions",
    "diff_rewordings", "diff_removed", "requirement_evidence_map",
    "status", "reviewer_notes", "decided_at", "decided_by",
    "cover_template_ids", "cover_bank_version", "cover_rendered_pages",
]
_PACKET_JSON = {
    "keywords_matched", "keywords_missing", "diff_additions",
    "diff_rewordings", "diff_removed", "requirement_evidence_map",
    "cover_template_ids",
}

REFERRAL_COLUMNS = [
    "job_id", "person_name", "company", "role", "contact_url",
    "asked_date", "status", "outcome", "notes", "draft_message",
]


class SaveResult(int):
    """An int job id that also carries the dedupe ``merged`` flag.

    Behaves as the plain id (``int(result)``, comparisons, JSON via
    ``int()``) and unpacks as ``job_id, merged = store.save_job(...)``.
    """

    merged: bool

    def __new__(cls, job_id: int, merged: bool):
        obj = super().__new__(cls, job_id)
        obj.merged = merged
        obj.id = int(job_id)
        return obj

    def __iter__(self):
        yield int(self)
        yield self.merged


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_dt(value: Any) -> Optional[datetime]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = datetime.strptime(text[:10], "%Y-%m-%d")
            except ValueError:
                return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def assign_ring(date_posted: Any, now: Optional[datetime] = None) -> str:
    """Freshness ring from the real posting date.

    ring1 < 24h, ring2 1-7 days, ring3 8-30 days, stale over 30 days,
    unknown when there is no usable posting date. Never guess ring1.
    Day buckets are whole days old: 7 days 23 hours is still ring2,
    30 days 23 hours is still ring3.
    """
    posted = _parse_dt(date_posted)
    if posted is None:
        return "unknown"
    reference = _parse_dt(now) if now is not None else datetime.now(timezone.utc)
    age = reference - posted
    if age < timedelta(hours=24):  # includes future-dated postings
        return "ring1"
    if age < timedelta(days=8):
        return "ring2"
    if age < timedelta(days=31):
        return "ring3"
    return "stale"


def _normalise_ring(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    text = re.sub(r"[\s_-]+", "", str(value).strip().lower())
    mapping = {
        "ring1": "ring1", "1": "ring1",
        "ring2": "ring2", "2": "ring2",
        "ring3": "ring3", "3": "ring3",
        "unknown": "unknown", "stale": "stale",
    }
    if text not in mapping:
        raise ValueError(f"unknown ring: {value!r} (expected one of {RINGS})")
    return mapping[text]


_TRACKING_PARAMS = {"ref", "source", "gh_src", "lever-source", "fbclid", "gclid"}


def canonicalize_url(url: Optional[str]) -> Optional[str]:
    """Stable dedupe form of a URL: no tracking params, no fragment."""
    if not url:
        return None
    text = str(url).strip()
    if not text:
        return None
    parts = urlsplit(text if "://" in text else "https://" + text)
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((
        parts.scheme.lower(), parts.netloc.lower(), path,
        urlencode(sorted(query)), "",
    ))


def strip_secrets(value: Any) -> Any:
    """Copy of ``value`` with secret-looking keys removed, recursively."""
    if isinstance(value, dict):
        return {
            k: strip_secrets(v) for k, v in value.items()
            if not _SECRET_RE.search(str(k))
        }
    if isinstance(value, list):
        return [strip_secrets(v) for v in value]
    return value


def _json_text(value: Any, default: Any) -> str:
    if value is None:
        value = default
    if isinstance(value, str):
        try:
            json.loads(value)
            return value
        except (ValueError, TypeError):
            return json.dumps([value] if isinstance(default, list) else value)
    return json.dumps(value)


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value)
    except (ValueError, TypeError):
        return default


_NOTIFICATIONS_MODULE = None
_NOTIFICATIONS_TRIED = False


def _notifications_module():
    """Load pipeline/notifications.py by path, cached.

    The state package stays importable on its own: when the pipeline
    module is not beside it, this returns None and the store falls
    back to its small built-in alert format below.
    """
    global _NOTIFICATIONS_MODULE, _NOTIFICATIONS_TRIED
    if _NOTIFICATIONS_TRIED:
        return _NOTIFICATIONS_MODULE
    _NOTIFICATIONS_TRIED = True
    try:
        import importlib.util
        path = (Path(__file__).resolve().parents[2]
                / "pipeline" / "notifications.py")
        spec = importlib.util.spec_from_file_location(
            "jaw_pipeline_notifications", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _NOTIFICATIONS_MODULE = module
    except Exception:
        _NOTIFICATIONS_MODULE = None
    return _NOTIFICATIONS_MODULE


def _telegram_sender(db_path):
    """send_alert callable from pipeline/telegram_channel.py, or None.

    The token provider inside that module reads secure storage at
    call time; the store never sees or saves the token.
    """
    try:
        import importlib.util
        path = (Path(__file__).resolve().parents[2]
                / "pipeline" / "telegram_channel.py")
        spec = importlib.util.spec_from_file_location(
            "jaw_pipeline_telegram", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.channel_from_env(db_path).send_alert
    except Exception:
        return None


def _fallback_alert_payload(job: dict, evidence: dict, settings: dict) -> dict:
    """Alert payload when pipeline/notifications.py is unavailable."""
    base = str(settings.get("tracker_base_url")
               or NOTIFICATION_DEFAULTS["tracker_base_url"]).rstrip("/")
    link = f"{base}/tracker?job={int(job['id'])}"
    if evidence.get("id") is not None:
        link += f"#evidence-{int(evidence['id'])}"
    title = job.get("title") or "Role not recorded"
    company = job.get("company") or "Company not recorded"
    message = (
        f"**Application submitted: {title} at {company}**\n"
        f"- Location: {job.get('location') or 'not recorded'}\n"
        f"- Submitted: {evidence.get('submitted_at') or 'not recorded'}\n"
        f"- Route: {evidence.get('apply_route') or 'not recorded'}\n"
        f"- Confirmation: \"{evidence.get('confirmation_receipt') or ''}\"\n"
        f"[View submission on tracker]({link})")
    message = message.replace(chr(0x2014), "-").replace(chr(0x2013), "-")
    return {"kind": "submission_success",
            "channel": settings.get("channel", "agent_chat"),
            "job_id": job.get("id"), "evidence_id": evidence.get("id"),
            "company": job.get("company"), "role": job.get("title"),
            "location": job.get("location"),
            "submitted_at": evidence.get("submitted_at"),
            "timezone": settings.get("timezone", "Africa/Lagos"),
            "route": evidence.get("apply_route"),
            "fit": job.get("fit_score"),
            "confirmation_summary": evidence.get("confirmation_receipt"),
            "tracker_url": link, "message": message}


class Store:
    """Single-file SQLite store. ``path`` falls back to ``JAW_DB_PATH``."""

    def __init__(self, path: Optional[str | Path] = None):
        if path is None:
            path = os.environ.get("JAW_DB_PATH") or str(
                Path(__file__).resolve().parents[2] / "jaw.db")
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).expanduser().parent.mkdir(parents=True, exist_ok=True)
            self.path = str(Path(self.path).expanduser())
        self._lock = threading.RLock()
        raw = sqlite3.connect(self.path, check_same_thread=False, timeout=30)
        raw.row_factory = sqlite3.Row
        self._conn = _LockedConnection(raw, self._lock)
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self.init_db()

    def close(self):
        """Release the database file (Windows cannot delete it open)."""
        self._conn.close()

    # -- lifecycle -----------------------------------------------------
    def init_db(self) -> int:
        """Apply pending migrations. Idempotent. Returns schema version."""
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            applied = {
                row[0] for row in self._conn.execute(
                    "SELECT version FROM schema_migrations"
                )
            }
            landed_v3 = False
            landed_v6 = False
            landed_v12 = False
            for version, sql in MIGRATIONS:
                if version in applied:
                    continue
                if version == 4:
                    self._migrate_v4_discard()
                elif version == 7:
                    self._migrate_v7_master_files()
                elif version == 11:
                    self._migrate_v11_proof_spine()
                elif version == 13:
                    self._migrate_v13_reach()
                elif version == 15:
                    self._migrate_v15_telegram_channel()
                elif version == 16:
                    # Add only missing columns, and only when the
                    # packets table exists, so a half-migrated or
                    # jobs-only old file still opens cleanly.
                    existing = {
                        row[1] for row in self._conn.execute(
                            "PRAGMA table_info(packets)")
                    }
                    for column, ddl in (
                            ("cover_template_ids",
                             "TEXT NOT NULL DEFAULT '[]'"),
                            ("cover_bank_version", "INTEGER"),
                            ("cover_rendered_pages", "INTEGER")):
                        if existing and column not in existing:
                            self._conn.execute(
                                f"ALTER TABLE packets ADD COLUMN "
                                f"{column} {ddl}")
                elif version == 17:
                    existing = {
                        row[1] for row in self._conn.execute(
                            "PRAGMA table_info(jobs)")
                    }
                    if existing and "yc_no_date_exception" not in existing:
                        self._conn.execute(
                            "ALTER TABLE jobs ADD COLUMN "
                            "yc_no_date_exception TEXT NOT NULL "
                            "DEFAULT '{}'")
                elif version == 3:
                    # Add only the columns that are missing, so a
                    # half-migrated file still opens cleanly.
                    existing = {
                        row[1] for row in self._conn.execute(
                            "PRAGMA table_info(jobs)")
                    }
                    for column in TRACKER_DETAIL_COLUMNS:
                        if column not in existing:
                            self._conn.execute(
                                f"ALTER TABLE jobs ADD COLUMN "
                                f"{column} TEXT")
                    landed_v3 = True
                else:
                    self._conn.executescript(sql)
                    if version == 6:
                        landed_v6 = True
                    if version == 12:
                        landed_v12 = True
                self._conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations VALUES (?, ?)",
                    (version, _now()),
                )
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            self._conn.commit()
        if landed_v3:
            self.backfill_tracker_details()
        if landed_v6:
            # Evidence that predates the outbox is history. It gets
            # a suppressed row for audit and never alerts.
            self.backfill_notification_outbox()
        if landed_v12:
            # Existing packet files and cover letters become
            # artifacts by reference, hash lineage kept. Bytes
            # are never copied or re-rendered.
            self.migrate_packet_artifacts()
        return SCHEMA_VERSION

    def _migrate_v4_discard(self) -> None:
        """Add discard columns and widen the jobs status CHECK.

        Fresh databases already carry 'discarded' in the v1 CHECK.
        Older files get the columns, then the table is rebuilt from
        its own column definitions so no data or default is lost.
        Foreign keys are off only for the rebuild; the unique
        canonical URL index is recreated.
        """
        existing = {
            row[1] for row in self._conn.execute("PRAGMA table_info(jobs)")
        }
        for column in DISCARD_COLUMNS:
            if column not in existing:
                self._conn.execute(
                    f"ALTER TABLE jobs ADD COLUMN {column} TEXT")
        row = self._conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'jobs'").fetchone()
        if row and "'discarded'" in (row[0] or ""):
            return
        info = list(self._conn.execute("PRAGMA table_info(jobs)"))
        definitions = []
        for _cid, name, ctype, notnull, default, pk in info:
            parts = [f'"{name}"', ctype or "TEXT"]
            if pk:
                parts.append("PRIMARY KEY AUTOINCREMENT"
                             if name == "id" else "PRIMARY KEY")
            if notnull and not pk:
                parts.append("NOT NULL")
            if default is not None:
                parts.append(f"DEFAULT {default}")
            if name == "status":
                parts.append(
                    "CHECK (status IN ('pending','approved','skipped',"
                    "'filtered','applied','discarded'))")
            if name == "ring":
                parts.append(
                    "CHECK (ring IN ('ring1','ring2','ring3',"
                    "'unknown','stale'))")
            if name == "decided_by":
                parts.append(
                    "CHECK (decided_by IS NULL OR decided_by IN "
                    "('user','automation'))")
            definitions.append(" ".join(parts))
        columns = ", ".join(f'"{row[1]}"' for row in info)
        self._conn.execute("PRAGMA foreign_keys = OFF")
        try:
            self._conn.execute("ALTER TABLE jobs RENAME TO jobs_pre_v4")
            self._conn.execute(
                f"CREATE TABLE jobs ({', '.join(definitions)})")
            self._conn.execute(
                f"INSERT INTO jobs ({columns}) "
                f"SELECT {columns} FROM jobs_pre_v4")
            self._conn.execute("DROP TABLE jobs_pre_v4")
            self._conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "idx_jobs_canonical_url ON jobs(canonical_url)")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_status_ring "
                "ON jobs(status, ring)")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_company_title "
                "ON jobs(lower(company), lower(title))")
        finally:
            self._conn.execute("PRAGMA foreign_keys = ON")


    def _migrate_v15_telegram_channel(self) -> None:
        """Widen the outbox channel CHECK to include telegram.

        Fresh databases already carry it in the v6 schema. Older
        files get the table rebuilt from its own columns so no row,
        default or index is lost. A stored legacy whatsapp setting
        is left in place and maps to agent_chat on read.
        """
        row = self._conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' "
            "AND name = 'notification_outbox'").fetchone()
        if row is None or "'telegram'" in (row[0] or ""):
            return
        info = list(self._conn.execute(
            "PRAGMA table_info(notification_outbox)"))
        definitions = []
        for _cid, name, ctype, notnull, default, pk in info:
            parts = [f'"{name}"', ctype or "TEXT"]
            if pk:
                parts.append("PRIMARY KEY AUTOINCREMENT"
                             if name == "id" else "PRIMARY KEY")
            if notnull and not pk:
                parts.append("NOT NULL")
            if default is not None:
                parts.append(f"DEFAULT {default}")
            if name == "status":
                parts.append(
                    "CHECK (status IN ('pending','sent',"
                    "'suppressed','failed'))")
            if name == "channel":
                parts.append(
                    "CHECK (channel IN ('agent_chat','webhook',"
                    "'telegram'))")
            definitions.append(" ".join(parts))
        columns = ", ".join(f'"{row[1]}"' for row in info)
        self._conn.execute("PRAGMA foreign_keys = OFF")
        try:
            self._conn.execute(
                "ALTER TABLE notification_outbox "
                "RENAME TO notification_outbox_pre_v15")
            self._conn.execute(
                "CREATE TABLE notification_outbox "
                f"({', '.join(definitions)})")
            self._conn.execute(
                f"INSERT INTO notification_outbox ({columns}) "
                f"SELECT {columns} FROM notification_outbox_pre_v15")
            self._conn.execute(
                "DROP TABLE notification_outbox_pre_v15")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notifications_status "
                "ON notification_outbox(status, id)")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notifications_job "
                "ON notification_outbox(job_id)")
        finally:
            self._conn.execute("PRAGMA foreign_keys = ON")

    def _migrate_v7_master_files(self) -> None:
        """Master/packet CV file tables plus evidence file columns.

        Column adds are checked first, so a half-migrated file still
        opens cleanly (same pattern as v3)."""
        tables, _, _ = _SCHEMA_V7.partition(
            "ALTER TABLE submission_evidence")
        self._conn.executescript(tables)
        existing = {
            row[1] for row in self._conn.execute(
                "PRAGMA table_info(submission_evidence)")
        }
        for column, kind in (
                ("cv_file_sha256", "TEXT"),
                ("cv_file_size_bytes", "INTEGER"),
                ("cv_file_page_count", "INTEGER"),
                ("cv_file_format", "TEXT"),
                ("cv_filename", "TEXT"),
                ("cv_master_sha256", "TEXT"),
                ("cv_design_proof", "TEXT")):
            if column not in existing:
                self._conn.execute(
                    f"ALTER TABLE submission_evidence ADD COLUMN "
                    f"{column} {kind}")


    def _migrate_v11_proof_spine(self) -> None:
        """Proof ledger tables plus fit v2 surfacing columns.

        Additive and idempotent: tables use IF NOT EXISTS and job
        columns are added only when missing, so a half-migrated
        file still opens cleanly (same pattern as v3 and v7)."""
        self._conn.executescript(_SCHEMA_V11_TABLES)
        existing = {
            row[1] for row in self._conn.execute(
                "PRAGMA table_info(jobs)")
        }
        for column, kind in _SCHEMA_V11_JOB_COLUMNS:
            if column not in existing:
                self._conn.execute(
                    f"ALTER TABLE jobs ADD COLUMN {column} {kind}")

    def _migrate_v13_reach(self) -> None:
        existing = {
            row[1] for row in self._conn.execute(
                "PRAGMA table_info(jobs)")
        }
        for column, kind in _SCHEMA_V13_JOB_COLUMNS:
            if column not in existing:
                self._conn.execute(
                    f"ALTER TABLE jobs ADD COLUMN {column} {kind}")
        # Widen profile_source kind CHECK for Phase 3 ingest kinds.
        row = self._conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' "
            "AND name='profile_source'").fetchone()
        if row and "linkedin_zip" not in (row[0] or ""):
            self._conn.execute("PRAGMA foreign_keys = OFF")
            self._conn.executescript("""
                CREATE TABLE profile_source_v13 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL CHECK (kind IN (
                        'file','json_resume','manual','master_cv',
                        'github','portfolio','linkedin_zip')),
                    label TEXT NOT NULL,
                    filename TEXT,
                    content_hash TEXT NOT NULL,
                    location TEXT,
                    location_status TEXT NOT NULL DEFAULT 'not_stated'
                        CHECK (location_status IN
                               ('detected','not_stated')),
                    metadata TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE (kind, content_hash)
                );
                INSERT INTO profile_source_v13
                    SELECT * FROM profile_source;
                DROP TABLE profile_source;
                ALTER TABLE profile_source_v13
                    RENAME TO profile_source;
            """)
            self._conn.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- settings ------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return default
        return _json_value(row[0], default)

    def set_setting(self, key: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (key, json.dumps(value), _now()),
            )
            self._conn.commit()

    def all_settings(self) -> dict:
        return {
            row["key"]: _json_value(row["value"], None)
            for row in self._conn.execute("SELECT key, value FROM settings")
        }

    # Typed accessors for the settings the workflow reads often.
    def get_whitelist(self) -> list:
        return list(self.get_setting("keyword_whitelist", []) or [])

    def set_whitelist(self, keywords: Iterable[str]) -> None:
        self.set_setting("keyword_whitelist", list(keywords))

    def get_blacklist(self) -> list:
        return list(self.get_setting("keyword_blacklist", []) or [])

    def set_blacklist(self, keywords: Iterable[str]) -> None:
        self.set_setting("keyword_blacklist", list(keywords))

    def get_voice_sample(self) -> str:
        """User writing sample (2 to 3 paragraphs) for voice matching."""
        return str(self.get_setting("voice_sample", "") or "")

    def set_voice_sample(self, sample: str) -> dict:
        text = str(sample or "").strip()
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        self.set_setting("voice_sample", text)
        return {"saved": bool(text), "paragraphs": len(paragraphs),
                "words": len(text.split()),
                "note": "Voice matching only. No detector promise."}

    def get_master_cover_letter(self) -> dict:
        data = self.get_setting("master_cover_letter", {}) or {}
        return data if isinstance(data, dict) else {"text": str(data)}

    def set_master_cover_letter(self, text: str,
                                filename: str = "") -> dict:
        text = str(text or "").strip()
        data = {"text": text,
                "filename": str(filename or
                                "Master-Cover-Letter.docx"),
                "words": len(text.split()),
                "sha256": hashlib.sha256(
                    text.encode()).hexdigest() if text else ""}
        self.set_setting("master_cover_letter", data)
        return {**data, "saved": bool(text),
                "note": "Tailoring preserves tone, style and design; "
                        "slots only, nothing invented."}

    def get_form_filling_guide(self) -> str:
        return str(self.get_setting(
            "application_form_filling_guide", "") or "")

    def set_form_filling_guide(self, text: str) -> dict:
        text = str(text or "").strip()
        self.set_setting("application_form_filling_guide", text)
        return {"saved": bool(text), "words": len(text.split()),
                "version": hashlib.sha256(
                    text.encode()).hexdigest()[:12] if text else "",
                "note": "Effective on the next dispatch; agents log "
                        "the guide version in evidence."}

    def get_submit_mode(self) -> str:
        return self.get_setting("submit_mode", "packet_review")

    def set_submit_mode(self, mode: str) -> None:
        normalised = str(mode).strip().lower().replace("-", "_").replace(" ", "_")
        if normalised not in ("packet_review", "auto"):
            raise ValueError("submit_mode must be 'packet_review' or 'auto'")
        self.set_setting("submit_mode", normalised)

    # Automatic applications preset. Ships OFF; seeding writes the
    # OFF default once and never turns it on. Only the user's own
    # Settings action (or user-only tool) writes enabled=True, and
    # the pipeline validator checks the shape before it is stored
    # through those paths.
    AUTOMATIC_APPLICATIONS_DEFAULT = {
        "enabled": False,
        "fit_threshold": 60,
        "rings": ["ring1", "ring2", "unknown"],
        "allowed_eligibility": [
            "home_country", "region", "nigeria", "emea_africa",
            "worldwide", "relocation_sponsorship", "unclear"],
        "excluded_eligibility": [],
        "require_whitelist_match": False,
        "whitelist": [],
        "blacklist": [],
        "salary_floor_amount": None,
        "salary_floor_currency": "",
        "salary_floor_period": "",
        "allowed_countries": [],
        "blocked_countries": [],
        "enabled_at": None,
        "enabled_by": None,
    }

    def get_automatic_applications(self) -> dict:
        stored = self.get_setting("automatic_applications", None)
        merged = dict(self.AUTOMATIC_APPLICATIONS_DEFAULT)
        if isinstance(stored, dict):
            merged.update(stored)
        # No daily application cap: a legacy stored key is dropped.
        merged.pop("daily_limit", None)
        merged["enabled"] = merged.get("enabled") is True
        return merged

    def set_automatic_applications(self, settings: dict) -> dict:
        if not isinstance(settings, dict):
            raise ValueError("automatic applications settings "
                             "must be an object")
        merged = dict(self.AUTOMATIC_APPLICATIONS_DEFAULT)
        merged.update(settings)
        merged.pop("daily_limit", None)
        merged["enabled"] = merged.get("enabled") is True
        self.set_setting("automatic_applications", merged)
        return merged

    # Submission-success alerts. Ship ON: the user hears about every
    # successful submission, one message each, linked to the tracker.
    # The timezone falls back to the general timezone setting, then
    # Africa/Lagos (WAT). tracker_base_url also lives as its own
    # top-level setting so setup tools can point links at the real
    # UI address without touching the rest of the alert settings.
    def get_notification_settings(self) -> dict:
        stored = self.get_setting("submission_alerts", None)
        merged = dict(NOTIFICATION_DEFAULTS)
        if isinstance(stored, dict):
            merged.update({k: v for k, v in stored.items()
                           if k in NOTIFICATION_DEFAULTS})
        merged["enabled"] = merged.get("enabled") is not False
        timezone_setting = self.get_setting("timezone", None)
        if timezone_setting:
            merged["timezone"] = str(timezone_setting)
        base_url = self.get_setting("tracker_base_url", None)
        if base_url:
            merged["tracker_base_url"] = str(base_url).rstrip("/")
        module = _notifications_module()
        if module is not None:
            try:
                return module.validate_notification_settings(merged)
            except ValueError:
                # A stored value the validator refuses (hand-edited
                # setting) must not break recording a submission.
                # Fall back to defaults, keeping the on/off choice.
                fallback = dict(NOTIFICATION_DEFAULTS)
                fallback["enabled"] = merged["enabled"]
                return fallback
        return merged

    def set_notification_settings(self, settings: dict) -> dict:
        if not isinstance(settings, dict):
            raise ValueError("notification settings must be an object")
        module = _notifications_module()
        current = self.get_notification_settings()
        if module is not None:
            merged = module.validate_notification_settings(
                settings, current=current)
        else:
            merged = dict(current)
            merged.update({k: v for k, v in settings.items()
                           if k in NOTIFICATION_DEFAULTS})
            merged["enabled"] = merged.get("enabled") is True
            if merged.get("channel") not in NOTIFICATION_CHANNELS:
                raise ValueError(
                    "notification channel must be one of "
                    f"{NOTIFICATION_CHANNELS}")
        self.set_setting("submission_alerts", merged)
        self.set_setting("tracker_base_url", merged["tracker_base_url"])
        self.set_setting("timezone", merged["timezone"])
        return merged


    # -- master CV file and packet CV files ----------------------------
    # The uploaded master file is the design. Original bytes are
    # stored per format twin (PDF and DOCX apart) with hash, size,
    # page count and headings. Packets carry the exact tailored file
    # built from the master. A text render is a labelled fallback
    # only under the user consent setting allow_text_fallback, which
    # ships false and seeding never turns on.
    def get_allow_text_fallback(self) -> bool:
        return self.get_setting("allow_text_fallback", False) is True

    def set_allow_text_fallback(self, allowed: bool) -> bool:
        self.set_setting("allow_text_fallback", bool(allowed))
        return bool(allowed)

    @staticmethod
    def _master_file_dict(row, include_content=False) -> dict:
        entry = dict(row)
        entry["headings"] = _json_value(entry.get("headings"), [])
        entry["sha256_short"] = str(entry.get("sha256") or "")[:12]
        if include_content:
            entry["data"] = bytes(entry.pop("content") or b"")
        else:
            entry.pop("content", None)
        return entry

    def set_master_file(self, meta: dict, content: bytes) -> dict:
        """Store one master twin. ``meta`` carries format, filename,
        sha256, size_bytes, page_count, headings (inspect first)."""
        fmt = str((meta or {}).get("format") or "").lower()
        if fmt not in MASTER_FILE_FORMATS:
            raise ValueError("master file format must be pdf or docx")
        content = bytes(content or b"")
        if not content:
            raise ValueError("master file bytes are empty")
        digest = hashlib.sha256(content).hexdigest()
        if meta.get("sha256") and meta["sha256"] != digest:
            raise ValueError("master file hash does not match bytes")
        now = _now()
        with self._lock:
            self._conn.execute(
                "INSERT INTO master_files(format, filename, sha256, "
                "size_bytes, page_count, headings, content, "
                "uploaded_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, "
                "?, ?, ?) ON CONFLICT(format) DO UPDATE SET "
                "filename = excluded.filename, "
                "sha256 = excluded.sha256, "
                "size_bytes = excluded.size_bytes, "
                "page_count = excluded.page_count, "
                "headings = excluded.headings, "
                "content = excluded.content, "
                "uploaded_at = excluded.uploaded_at, "
                "updated_at = excluded.updated_at",
                (fmt, str(meta.get("filename") or f"master.{fmt}"),
                 digest, len(content), meta.get("page_count"),
                 json.dumps(list(meta.get("headings") or [])),
                 content, now, now))
            self._conn.commit()
        return self.get_master_file(fmt)

    def get_master_file(self, fmt: str,
                        include_content: bool = False):
        row = self._conn.execute(
            "SELECT * FROM master_files WHERE format = ?",
            (str(fmt or "").lower(),)).fetchone()
        return self._master_file_dict(row, include_content) \
            if row else None

    def list_master_files(self, include_content: bool = False) -> dict:
        """Master twins keyed by format: {"pdf": meta|None, ...}."""
        return {fmt: self.get_master_file(fmt, include_content)
                for fmt in MASTER_FILE_FORMATS}

    def master_file_status(self) -> dict:
        files = self.list_master_files()
        held = [fmt for fmt, meta in files.items() if meta]
        if len(held) == 2:
            twin = "both PDF and DOCX twins held"
        elif held == ["docx"]:
            twin = "DOCX only: in-file word tailoring available"
        elif held == ["pdf"]:
            twin = ("PDF only: master uploaded unchanged, upload a "
                    "DOCX twin for in-file tailoring")
        else:
            twin = "no master CV file held"
        return {"files": files, "held_formats": held,
                "twin_status": twin,
                "allow_text_fallback":
                    self.get_allow_text_fallback()}

    def clear_master_file(self, fmt: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM master_files WHERE format = ?",
                (str(fmt or "").lower(),))
            self._conn.commit()
        return bool(cur.rowcount)

    @staticmethod
    def _packet_file_dict(row, include_content=False) -> dict:
        entry = dict(row)
        entry["headings"] = _json_value(entry.get("headings"), [])
        entry["proof"] = _json_value(entry.get("proof"), {})
        entry["flags"] = _json_value(entry.get("flags"), [])
        if include_content:
            entry["data"] = bytes(entry.pop("content") or b"") \
                if entry.get("content") is not None else None
        else:
            entry.pop("content", None)
        return entry

    def save_packet_file(self, packet_id: int, job_id, meta: dict,
                         content: bytes = None) -> dict:
        """Store the exact CV file this packet uploads, with lineage.

        Content may be None for a blocked or agent-supplied file
        recorded by metadata only; the checklist gate then decides
        from the metadata and source, and no bytes are invented."""
        meta = dict(meta or {})
        if content is not None:
            content = bytes(content)
            digest = hashlib.sha256(content).hexdigest()
            if meta.get("sha256") and meta["sha256"] != digest:
                raise ValueError(
                    "packet file hash does not match bytes")
            meta["sha256"] = digest
            meta["size_bytes"] = len(content)
        now = _now()
        with self._lock:
            self._conn.execute(
                "INSERT INTO packet_files(packet_id, job_id, "
                "filename, format, source, sha256, master_format, "
                "master_sha256, size_bytes, page_count, headings, "
                "proof, flags, content, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?) ON CONFLICT(packet_id) DO UPDATE SET "
                "job_id = excluded.job_id, "
                "filename = excluded.filename, "
                "format = excluded.format, "
                "source = excluded.source, "
                "sha256 = excluded.sha256, "
                "master_format = excluded.master_format, "
                "master_sha256 = excluded.master_sha256, "
                "size_bytes = excluded.size_bytes, "
                "page_count = excluded.page_count, "
                "headings = excluded.headings, "
                "proof = excluded.proof, flags = excluded.flags, "
                "content = excluded.content, "
                "updated_at = excluded.updated_at",
                (packet_id, job_id, meta.get("filename"),
                 meta.get("format"), meta.get("source"),
                 meta.get("sha256"), meta.get("master_format"),
                 meta.get("master_sha256"),
                 int(meta.get("size_bytes") or 0),
                 meta.get("page_count"),
                 json.dumps(list(meta.get("headings") or [])),
                 json.dumps(meta.get("proof") or {}),
                 json.dumps(list(meta.get("flags") or [])),
                 content, now, now))
            self._conn.commit()
        return self.get_packet_file(packet_id)

    def get_packet_file(self, packet_id: int,
                        include_content: bool = False):
        if packet_id is None:
            return None
        row = self._conn.execute(
            "SELECT * FROM packet_files WHERE packet_id = ?",
            (packet_id,)).fetchone()
        return self._packet_file_dict(row, include_content) \
            if row else None

    # -- seeds ---------------------------------------------------------
    def seed_defaults(self) -> None:
        """Insert shipped defaults that are missing. Never overwrites."""
        if self.get_setting("keyword_whitelist") is None:
            # Example seed only. Onboarding asks the user's role
            # family and replaces this with their own titles.
            self.set_setting("keyword_whitelist", ["Associate Product Manager"])
        if self.get_setting("keyword_blacklist") is None:
            self.set_setting("keyword_blacklist",
                             ["intern", "unpaid", "commission-only",
                              "sales representative"])
        if self.get_setting("submit_mode") is None:
            self.set_setting("submit_mode", "packet_review")
        if self.get_setting("automatic_applications") is None:
            # OFF by default, always. Nobody enables it for the user.
            self.set_setting(
                "automatic_applications",
                dict(self.AUTOMATIC_APPLICATIONS_DEFAULT))
        if self.get_setting("employer_application_limits") is None:
            # No per-employer caps until the user records an
            # employer's rule. Empty means the guard never blocks.
            self.set_setting("employer_application_limits", [])
        if self.get_setting("submission_alerts") is None:
            # ON by default: every successful submission notifies
            # the user. The user can switch alerts off in Settings.
            self.set_setting("submission_alerts",
                             dict(NOTIFICATION_DEFAULTS))
        if self.get_setting("tracker_base_url") is None:
            self.set_setting(
                "tracker_base_url",
                NOTIFICATION_DEFAULTS["tracker_base_url"])
        with self._lock:
            self._conn.executemany(
                "INSERT OR IGNORE INTO salary_benchmark"
                "(region, level, currency, period, floor, target, stretch) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (r, lvl, cur, per, fl, tg, st)
                    for (r, cur, per, lvl, fl, tg, st) in SALARY_BENCHMARK_SEED
                ],
            )
            self._conn.commit()

    # -- salary benchmark ----------------------------------------------
    def get_salary_benchmark(self, region: Optional[str] = None) -> list[dict]:
        if region is None:
            rows = self._conn.execute(
                "SELECT * FROM salary_benchmark ORDER BY region, floor"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM salary_benchmark WHERE lower(region) = lower(?) "
                "ORDER BY floor", (region,),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_salary_benchmark(self, region: Optional[str] = None) -> list[dict]:
        return self.get_salary_benchmark(region)

    def set_salary_benchmark(self, region: str, level: str, currency: str,
                             period: str, floor: float, target: float,
                             stretch: float) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO salary_benchmark VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(region, level) DO UPDATE SET currency = excluded.currency, "
                "period = excluded.period, floor = excluded.floor, "
                "target = excluded.target, stretch = excluded.stretch",
                (region, level, currency, period, floor, target, stretch),
            )
            self._conn.commit()

    # -- jobs ----------------------------------------------------------
    def _prepare_job(self, job: dict) -> dict:
        data: dict[str, Any] = {}
        for key, value in dict(job).items():
            column = JOB_ALIASES.get(key, key)
            if column in JOB_COLUMNS:
                data[column] = value
        for flag in ("yc_badge", "funded_badge", "promoted_from_manual"):
            if flag in data and data[flag] is not None:
                data[flag] = 1 if data[flag] else 0
        if data.get("canonical_url"):
            data["canonical_url"] = canonicalize_url(data["canonical_url"])
        elif data.get("job_url") or data.get("apply_url"):
            data["canonical_url"] = canonicalize_url(
                data.get("job_url") or data.get("apply_url")
            )
        ring = _normalise_ring(data.get("ring"))
        if ring is not None:
            data["ring"] = ring
        elif "date_posted" in data:
            data["ring"] = assign_ring(data.get("date_posted"))
        if data.get("status") is not None and data["status"] not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {data['status']!r}")
        if data.get("eligibility") is not None:
            tag = str(data["eligibility"]).strip().lower().replace("-", "_").replace(" ", "_")
            if tag not in ELIGIBILITY_TAGS:
                raise ValueError(f"unknown eligibility tag: {data['eligibility']!r}")
            data["eligibility"] = tag
        if data.get("decided_by") is not None and data["decided_by"] not in DECIDERS:
            raise ValueError("decided_by must be 'user' or 'automation'")
        # Tracker human-detail fields: normalise and validate the
        # select columns, join a connections list, and refuse a
        # contact email that does not look like one. An email is only
        # ever stored as given (verified or user-entered); nothing
        # here guesses one.
        if isinstance(data.get("connections"), (list, tuple)):
            data["connections"] = "; ".join(
                str(name).strip() for name in data["connections"]
                if str(name).strip())
        for field, values in (
                ("cover_letter_mode", COVER_LETTER_MODES),
                ("resume_upload", RESUME_UPLOAD_VALUES),
                ("priority", PRIORITY_VALUES)):
            if field in data:
                value = str(data[field]).strip().casefold() \
                    if data[field] is not None else ""
                if not value:
                    data[field] = None
                elif value not in values:
                    raise ValueError(
                        f"unknown {field}: {data[field]!r} "
                        f"(expected one of {values})")
                else:
                    data[field] = value
        if "resume_form_filled" in data:
            value = str(data["resume_form_filled"]).strip() \
                if data["resume_form_filled"] is not None else ""
            match = [v for v in RESUME_FORM_VALUES
                     if v.casefold() == value.casefold()]
            if not value:
                data["resume_form_filled"] = None
            elif not match:
                raise ValueError(
                    f"unknown resume_form_filled: "
                    f"{data['resume_form_filled']!r} "
                    f"(expected one of {RESUME_FORM_VALUES})")
            else:
                data["resume_form_filled"] = match[0]
        for field, default in (("fit_reasons", []),
                               ("cities", []),
                               ("eligibility_evidence", {}),
                               ("yc_no_date_exception", {})):
            if field in data:
                data[field] = _json_text(data[field], default)
        email = data.get("contact_email")
        if email:
            email = str(email).strip()
            if "@" not in email or " " in email \
                    or "." not in email.split("@")[-1]:
                raise ValueError(
                    f"contact_email does not look like an email: "
                    f"{email!r}")
            data["contact_email"] = email
        return data

    def _guard_approval(self, job_id: Optional[int], status: Optional[str],
                        decided_by: Optional[str],
                        closed_at: Any = None) -> None:
        if status == "approved" and closed_at:
            self.add_event(
                "approval_refused",
                "Approval refused: the role is closed "
                f"(closed_at {closed_at}). Closed roles cannot be "
                "approved.",
                job_id=job_id,
            )
            raise PermissionError(
                "closed roles cannot be approved; reopen the role "
                "first if the posting is live again")
        if status == "approved" and decided_by != "user":
            self.add_event(
                "approval_refused",
                "Automation approval refused: only the user can approve a role.",
                job_id=job_id,
            )
            raise PermissionError(
                "only the user can approve a role (decided_by must be 'user')"
            )

    def save_job(self, job: dict) -> SaveResult:
        """Insert a job, or merge into the existing row on dedupe.

        Dedupe is by canonical URL first, then company plus title.
        Merging never overwrites a decision already made: an
        approved, skipped, applied, or discarded role keeps its
        status. A discarded needs-handoff role found again by a
        later hunt merges into its record; it never resurrects.
        Returns a SaveResult: the id as an int, with ``.merged`` set.
        """
        data = self._prepare_job(job)
        self._guard_approval(job.get("id"), data.get("status"),
                             data.get("decided_by"),
                             data.get("closed_at"))
        with self._lock:
            existing = None
            if job.get("id") is not None:
                existing = self._conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job["id"],)
                ).fetchone()
            if existing is None and data.get("canonical_url"):
                existing = self._conn.execute(
                    "SELECT * FROM jobs WHERE canonical_url = ?",
                    (data["canonical_url"],),
                ).fetchone()
            if existing is None and data.get("company") and data.get("title"):
                # Company+title merges only when nothing tells the
                # roles apart: same or missing canonical URL and
                # same or missing location. Two openings with the
                # same title at one company in different places, or
                # with different posting URLs, are distinct roles.
                candidates = self._conn.execute(
                    "SELECT * FROM jobs WHERE lower(company) = lower(?) "
                    "AND lower(title) = lower(?) ORDER BY id",
                    (data["company"], data["title"]),
                ).fetchall()
                for candidate in candidates:
                    same_url = (not data.get("canonical_url")
                                or not candidate["canonical_url"]
                                or candidate["canonical_url"]
                                == data["canonical_url"])
                    same_place = (
                        not data.get("location")
                        or not candidate["location"]
                        or str(candidate["location"]).strip().lower()
                        == str(data["location"]).strip().lower())
                    if same_url and same_place:
                        existing = candidate
                        break
            now = _now()
            if existing is None:
                data.setdefault("status", "pending")
                data.setdefault("ring", assign_ring(data.get("date_posted")))
                columns = [c for c in JOB_COLUMNS if c in data]
                sql = (
                    f"INSERT INTO jobs({', '.join(columns)}, created_at, updated_at) "
                    f"VALUES ({', '.join('?' * len(columns))}, ?, ?)"
                )
                cur = self._conn.execute(sql, [data[c] for c in columns] + [now, now])
                self._conn.commit()
                self.record_transition(
                    "job", cur.lastrowid, None,
                    data.get("status") or "pending",
                    actor=data.get("decided_by") or "system",
                    reason="role saved", job_id=cur.lastrowid)
                return SaveResult(cur.lastrowid, merged=False)
            if data.get("status") == "approved" \
                    and existing["closed_at"] \
                    and not data.get("closed_at"):
                self._guard_approval(existing["id"], "approved",
                                     data.get("decided_by"),
                                     existing["closed_at"])
            # Merge: new non-empty values win, except a settled decision.
            updates = {}
            for column, value in data.items():
                if value is None or value == "":
                    continue
                if column in ("status", "decided_at", "decided_by",
                              "workflow_stage", "discard_reason",
                              "discarded_at") and \
                        existing["status"] in ("approved", "skipped",
                                               "applied", "discarded"):
                    continue
                if existing[column] != value:
                    updates[column] = value
            if updates:
                assignments = ", ".join(f"{c} = ?" for c in updates)
                self._conn.execute(
                    f"UPDATE jobs SET {assignments}, updated_at = ? WHERE id = ?",
                    list(updates.values()) + [now, existing["id"]],
                )
                self._conn.commit()
                if updates.get("status") and \
                        updates["status"] != existing["status"]:
                    self.record_transition(
                        "job", existing["id"], existing["status"],
                        updates["status"],
                        actor=updates.get("decided_by") or "system",
                        reason="role merge", job_id=existing["id"])
            return SaveResult(existing["id"], merged=True)

    def _job_dict(self, row: sqlite3.Row) -> dict:
        job = dict(row)
        job["fit_reasons"] = _json_value(job.get("fit_reasons"), [])
        job["eligibility_evidence"] = _json_value(
            job.get("eligibility_evidence"), {})
        job["yc_no_date_exception"] = _json_value(
            job.get("yc_no_date_exception"), {})
        job["cities"] = _json_value(job.get("cities"), [])
        for flag in ("yc_badge", "funded_badge", "promoted_from_manual"):
            job[flag] = bool(job[flag])
        job["whitelist_keyword"] = job["whitelist_match"]
        job["blacklist_keyword"] = job["blacklist_match"]
        job["badge_evidence"] = job["funding_evidence"]
        return job

    def get_job(self, job_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        return self._job_dict(row) if row else None

    def list_jobs(self, status: Optional[str] = None,
                  ring: Optional[str] = None, **filters: Any) -> list[dict]:
        clauses, params = [], []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if ring is not None:
            clauses.append("ring = ?")
            params.append(_normalise_ring(ring))
        for key in ("eligibility", "workflow_stage", "source", "company"):
            if filters.get(key) is not None:
                clauses.append(f"{key} = ?")
                params.append(filters[key])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM jobs {where} ORDER BY id", params
        ).fetchall()
        return [self._job_dict(row) for row in rows]

    def update_job(self, job_id: int, **fields: Any) -> dict:
        """Update job fields. The approval guard still applies."""
        data = self._prepare_job(fields)
        current = self.get_job(job_id)
        if current is None:
            raise KeyError(f"no job with id {job_id}")
        self._guard_approval(
            job_id, data.get("status"),
            data.get("decided_by", current.get("decided_by")),
            data["closed_at"] if "closed_at" in data
            else current.get("closed_at"),
        )
        if current.get("status") == "discarded" and (
                data.get("status") not in (None, "discarded")
                or data.get("workflow_stage") not in (None, "discarded")):
            self.add_event(
                "discarded_resurrection_refused",
                f"Job {job_id} is discarded (needs handoff) and "
                "cannot return to an active queue.",
                job_id=job_id)
            raise PermissionError(
                "discarded needs-handoff roles never return to an "
                "active queue and are never resubmitted")
        if not data:
            return current
        with self._lock:
            assignments = ", ".join(f"{c} = ?" for c in data)
            self._conn.execute(
                f"UPDATE jobs SET {assignments}, updated_at = ? WHERE id = ?",
                list(data.values()) + [_now(), job_id],
            )
            self._conn.commit()
        if data.get("status") and data["status"] != current.get("status"):
            self.record_transition(
                "job", job_id, current.get("status"), data["status"],
                actor=data.get("decided_by") or "system",
                job_id=job_id)
        return self.get_job(job_id)

    def backfill_tracker_details(self) -> dict:
        """Fill empty tracker detail columns from packets and referrals.

        Runs once when migration v3 lands, and is safe to call again:
        only empty fields are filled, user edits are never overwritten,
        and no contact email is invented (referrals carry none).
        Returns counts: jobs seen, jobs updated, fields filled.
        """
        filled = 0
        updated = 0
        jobs = self.list_jobs()
        for job in jobs:
            packets = self.list_packets(job_id=job["id"])
            packet = packets[-1] if packets else None
            referrals = self.list_referrals(job_id=job["id"])
            method = str(job.get("application_method") or "").casefold()
            sent = bool(job.get("applied_at")) \
                or job.get("status") == "applied"
            derived = {}
            names = [r["person_name"] for r in referrals
                     if r.get("person_name")]
            if names:
                derived["connections"] = "; ".join(names)
                derived["contact_name"] = names[0]
            if packet is not None:
                if packet.get("cover_letter"):
                    derived["cover_letter_mode"] = "website" if any(
                        word in method for word in
                        ("website", "form", "ats", "indeed", "portal")) \
                        else "yes"
                else:
                    derived["cover_letter_mode"] = "no"
                if packet.get("tailored_resume"):
                    label = f"tailored packet v{packet['id']}"
                    if packet.get("ats_score") is not None:
                        label += f" (ATS {float(packet['ats_score']):g})"
                    derived["resume_variant"] = label
            if sent and method:
                if any(word in method for word in
                       ("email", "upload", "external", "ats",
                        "website", "portal")):
                    derived["resume_upload"] = "yes"
                elif "indeed" in method or method == "form":
                    derived["resume_upload"] = "no"
                if "indeed" in method:
                    derived["resume_form_filled"] = "Indeed"
                elif any(word in method for word in
                         ("form", "external", "ats", "website",
                          "portal")):
                    derived["resume_form_filled"] = "yes"
                elif "email" in method:
                    derived["resume_form_filled"] = "no"
            if job.get("confirmation_text"):
                derived["latest_word"] = "Application confirmed"
                if job.get("applied_at"):
                    derived["latest_word_date"] = job["applied_at"]
            derived.setdefault("priority", "normal")
            changes = {key: value for key, value in derived.items()
                       if value and not job.get(key)}
            if changes:
                self.update_job(job["id"], **changes)
                updated += 1
                filled += len(changes)
        return {"jobs": len(jobs), "updated": updated,
                "fields_filled": filled}

    def set_job_status(self, job_id: int, status: str,
                       decided_by: Optional[str] = None) -> dict:
        """Record a decision on one role.

        Approving requires ``decided_by == "user"``; anything else
        raises PermissionError and the refusal is logged as an event.
        """
        if status not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {status!r}")
        if decided_by is not None and decided_by not in DECIDERS:
            raise ValueError("decided_by must be 'user' or 'automation'")
        current = self.get_job(job_id)
        if current is None:
            raise KeyError(f"no job with id {job_id}")
        if current.get("status") == "discarded" and status != "discarded":
            self.add_event(
                "discarded_resurrection_refused",
                f"Job {job_id} is discarded (needs handoff); "
                f"status change to {status} refused.",
                job_id=job_id)
            raise PermissionError(
                "discarded needs-handoff roles never return to an "
                "active queue and are never resubmitted")
        self._guard_approval(job_id, status, decided_by,
                             current.get("closed_at"))
        now = _now()
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status = ?, decided_by = ?, decided_at = ?, "
                "updated_at = ? WHERE id = ?",
                (status, decided_by, now, now, job_id),
            )
            self._conn.commit()
        self.record_transition(
            "job", job_id, current.get("status"), status,
            actor=decided_by or "system", job_id=job_id)
        self.add_event("job_status", f"Job {job_id} set to {status}.", job_id=job_id)
        return self.get_job(job_id)

    def discard_job(self, job_id: int, reason: str = "",
                    source: str = "handoff") -> dict:
        """Discard a needs-handoff role. Record and reason stay.

        Out of every active queue, never resubmitted, never counted
        in sitting totals. Idempotent: the first reason stands. The
        event carries the digest line so the next digest names it.
        """
        current = self.get_job(job_id)
        if current is None:
            raise KeyError(f"no job with id {job_id}")
        if current.get("status") == "discarded":
            return current
        reason_text = str(reason or "").strip() or "needs handoff"
        now = _now()
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status = 'discarded', "
                "workflow_stage = 'discarded', discard_reason = ?, "
                "discard_source = ?, discarded_at = ?, "
                "submission_outcome = 'discarded_handoff', "
                "blocked_reason = ?, latest_word = ?, "
                "latest_word_date = ?, updated_at = ? WHERE id = ?",
                (reason_text, source, now, reason_text,
                 f"Discarded, needs handoff: {reason_text}",
                 now[:10], now, job_id),
            )
            # A discarded role never notifies as success. Any alert
            # still pending for it is suppressed with the reason.
            self._conn.execute(
                "UPDATE notification_outbox SET status = 'suppressed', "
                "suppressed_reason = ? WHERE job_id = ? "
                "AND status = 'pending'",
                ("job discarded; never notify as success", job_id))
            self._conn.commit()
        self.record_transition(
            "job", job_id, current.get("status"), "discarded",
            actor=source or "system", reason=reason_text,
            job_id=job_id)
        title = current.get("title") or "role"
        company = current.get("company") or ""
        where = f"{title} at {company}" if company else title
        self.add_event(
            "handoff_discarded",
            f"Discarded (needs handoff): {where}. "
            f"Reason: {reason_text}",
            job_id=job_id,
            metadata={"reason": reason_text, "source": source,
                      "discarded_at": now})
        return self.get_job(job_id)

    def approve_job_automatic(self, job_id: int, audit: dict) -> dict:
        """Approve one role under the user's automatic preset.

        The only approval path besides the user's own click. Needs
        the toggle ON in Settings and an audit record whose
        parameter-match proof passed every parameter; the audit
        event is written here so no auto-approval exists without
        its proof in the log.
        """
        current = self.get_job(job_id)
        if current is None:
            raise KeyError(f"no job with id {job_id}")
        if current.get("status") == "discarded":
            raise PermissionError(
                "discarded needs-handoff roles are never approved "
                "or resubmitted")
        self._guard_approval(job_id, "approved", "user",
                             current.get("closed_at"))
        if not self.get_automatic_applications().get("enabled"):
            self.add_event(
                "approval_refused",
                "Automatic approval refused: the automatic-"
                "applications toggle is OFF.",
                job_id=job_id)
            raise PermissionError(
                "automatic applications are OFF; only the user "
                "can approve a role")
        proof = (audit or {}).get("parameter_match") or []
        if not proof or not all(
                isinstance(p, dict) and p.get("passed") is True
                for p in proof):
            raise PermissionError(
                "automatic approval needs parameter-match proof "
                "with every parameter passed")
        now = _now()
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status = 'approved', "
                "workflow_stage = 'approved', decided_by = "
                "'automation', decided_at = ?, updated_at = ? "
                "WHERE id = ?",
                (now, now, job_id),
            )
            self._conn.commit()
        self.record_transition(
            "job", job_id, current.get("status"), "approved",
            actor="automation",
            reason="automatic-applications preset", job_id=job_id)
        self.add_event(
            "automatic_application_approved",
            str((audit or {}).get("message")
                or f"Auto-approved job {job_id} under the user's "
                   "automatic-applications preset."),
            job_id=job_id,
            metadata={"approval_basis": (audit or {}).get(
                          "approval_basis",
                          "user_preset_automatic_applications"),
                      "parameter_match": proof,
                      "preset": (audit or {}).get("preset")})
        return self.get_job(job_id)

    # -- packets -------------------------------------------------------
    def _prepare_packet(self, packet: dict) -> dict:
        data: dict[str, Any] = {}
        source = dict(packet)
        diff = source.pop("diff_proof", None) or source.pop("diff", None) or {}
        if isinstance(diff, dict):
            source.setdefault("diff_additions", diff.get("additions"))
            source.setdefault("diff_rewordings", diff.get("rewordings"))
            source.setdefault("diff_removed", diff.get("removed"))
        aliases = {
            "additions": "diff_additions",
            "rewordings": "diff_rewordings",
            "removed": "diff_removed",
            "removed_from_master": "diff_removed",
            "requirement_map": "requirement_evidence_map",
            "evidence_map": "requirement_evidence_map",
            "notes": "reviewer_notes",
        }
        for key, value in source.items():
            column = aliases.get(key, key)
            if column in PACKET_COLUMNS and value is not None:
                data[column] = value
        for column in _PACKET_JSON:
            if column in data:
                default = {} if column == "requirement_evidence_map" else []
                data[column] = _json_text(data[column], default)
        if data.get("status") is not None and data["status"] not in PACKET_STATUSES:
            raise ValueError(f"unknown packet status: {data['status']!r}")
        if data.get("decided_by") is not None and data["decided_by"] not in DECIDERS:
            raise ValueError("decided_by must be 'user' or 'automation'")
        return data

    def _guard_packet_approval(self, data: dict) -> None:
        # Materials approval is the user's, except Auto mode where the
        # workflow auto-approves materials after role approval.
        if data.get("status") == "approved" and data.get("decided_by") == "automation" \
                and self.get_submit_mode() != "auto" \
                and not self.get_automatic_applications().get("enabled"):
            raise PermissionError(
                "automation cannot approve a packet outside Auto "
                "mode or the user's automatic-applications preset"
            )

    def save_packet(self, packet: dict) -> int:
        data = self._prepare_packet(packet)
        self._guard_packet_approval(data)
        if packet.get("id") is None and data.get("job_id") is None:
            raise ValueError("packet needs a job_id")
        now = _now()
        with self._lock:
            if packet.get("id") is not None:
                existing = self._conn.execute(
                    "SELECT id FROM packets WHERE id = ?", (packet["id"],)
                ).fetchone()
                if existing is None:
                    raise KeyError(f"no packet with id {packet['id']}")
                if data:
                    assignments = ", ".join(f"{c} = ?" for c in data)
                    self._conn.execute(
                        f"UPDATE packets SET {assignments}, updated_at = ? WHERE id = ?",
                        list(data.values()) + [now, packet["id"]],
                    )
                    self._conn.commit()
                return int(packet["id"])
            data.setdefault("status", "ready")
            columns = [c for c in PACKET_COLUMNS if c in data]
            sql = (
                f"INSERT INTO packets({', '.join(columns)}, created_at, updated_at) "
                f"VALUES ({', '.join('?' * len(columns))}, ?, ?)"
            )
            cur = self._conn.execute(sql, [data[c] for c in columns] + [now, now])
            self._conn.commit()
            return int(cur.lastrowid)

    def _packet_dict(self, row: sqlite3.Row) -> dict:
        packet = dict(row)
        for column in _PACKET_JSON:
            default = {} if column == "requirement_evidence_map" else []
            packet[column] = _json_value(packet[column], default)
        packet["diff_proof"] = {
            "additions": packet["diff_additions"],
            "rewordings": packet["diff_rewordings"],
            "removed": packet["diff_removed"],
        }
        try:
            packet["packet_file"] = self.get_packet_file(packet["id"])
        except Exception:
            packet["packet_file"] = None
        return packet

    def get_packet(self, packet_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM packets WHERE id = ?", (packet_id,)
        ).fetchone()
        return self._packet_dict(row) if row else None

    def list_packets(self, job_id: Optional[int] = None,
                     status: Optional[str] = None) -> list[dict]:
        clauses, params = [], []
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM packets {where} ORDER BY id", params
        ).fetchall()
        return [self._packet_dict(row) for row in rows]

    def set_packet_status(self, packet_id: int, status: str,
                          decided_by: Optional[str] = None) -> dict:
        if status not in PACKET_STATUSES:
            raise ValueError(f"unknown packet status: {status!r}")
        current_packet = self.get_packet(packet_id)
        if current_packet is None:
            raise KeyError(f"no packet with id {packet_id}")
        self._guard_packet_approval({"status": status, "decided_by": decided_by})
        now = _now()
        with self._lock:
            self._conn.execute(
                "UPDATE packets SET status = ?, decided_by = ?, decided_at = ?, "
                "updated_at = ? WHERE id = ?",
                (status, decided_by, now, now, packet_id),
            )
            self._conn.commit()
        self.record_transition(
            "packet", packet_id, current_packet.get("status"), status,
            actor=decided_by or "system",
            job_id=current_packet.get("job_id"))
        return self.get_packet(packet_id)

    # -- checklist -----------------------------------------------------
    def save_checklist_result(self, packet_id: int, items: list) -> int:
        """Store one 16-item pre-submission checklist run for a packet.

        Items may be dicts (``item``/``name``/``key``, ``passed``/``pass``/
        ``status``, ``detail``/``note``), ``(name, passed)`` pairs, or
        plain strings (counted as not passed until marked otherwise).
        """
        packet = self.get_packet(packet_id)
        if packet is None:
            raise KeyError(f"no packet with id {packet_id}")
        normalised = []
        for entry in items or []:
            if isinstance(entry, dict):
                name = entry.get("item") or entry.get("name") or entry.get("key") or ""
                passed = entry.get("passed", entry.get("pass"))
                if passed is None and entry.get("status") is not None:
                    passed = str(entry["status"]).lower() in ("pass", "passed", "ok", "true")
                normalised.append({
                    "item": str(name),
                    "passed": bool(passed),
                    "detail": entry.get("detail") or entry.get("note") or "",
                })
            elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
                normalised.append(
                    {"item": str(entry[0]), "passed": bool(entry[1]), "detail": ""}
                )
            else:
                normalised.append({"item": str(entry), "passed": False, "detail": ""})
        passed_count = sum(1 for i in normalised if i["passed"])
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO checklist_results(packet_id, job_id, items, item_count, "
                "passed_count, failed_count, all_passed, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    packet_id, packet["job_id"], json.dumps(normalised),
                    len(normalised), passed_count,
                    len(normalised) - passed_count,
                    1 if normalised and passed_count == len(normalised) else 0,
                    _now(),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def latest_checklist(self, packet_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM checklist_results WHERE packet_id = ? "
            "ORDER BY id DESC LIMIT 1", (packet_id,),
        ).fetchone()
        if row is None:
            return None
        result = dict(row)
        result["items"] = _json_value(result["items"], [])
        result["all_passed"] = bool(result["all_passed"])
        return result

    def list_checklist_results(self, packet_id: Optional[int] = None) -> list[dict]:
        if packet_id is None:
            rows = self._conn.execute(
                "SELECT * FROM checklist_results ORDER BY id"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM checklist_results WHERE packet_id = ? ORDER BY id",
                (packet_id,),
            ).fetchall()
        out = []
        for row in rows:
            result = dict(row)
            result["items"] = _json_value(result["items"], [])
            result["all_passed"] = bool(result["all_passed"])
            out.append(result)
        return out

    # -- events --------------------------------------------------------
    def add_event(self, type: str, message: str, job_id: Optional[int] = None,
                  metadata: Optional[dict] = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO events(type, message, job_id, metadata, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (type, message, job_id, json.dumps(metadata or {}), _now()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_events(self, limit: int = 50, job_id: Optional[int] = None,
                    type: Optional[str] = None) -> list[dict]:
        clauses, params = [], []
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if type is not None:
            clauses.append("type = ?")
            params.append(type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM events {where} ORDER BY id DESC LIMIT ?",
            params + [int(limit)],
        ).fetchall()
        events = []
        for row in rows:
            event = dict(row)
            event["metadata"] = _json_value(event["metadata"], {})
            events.append(event)
        return events

    # -- transition log (Phase 4 instrument, immutable) ---------------
    def record_transition(self, entity, entity_id, from_status,
                          to_status, actor="system", reason="",
                          job_id=None, metadata=None) -> int:
        """Append one immutable status transition. Never edits."""
        if entity not in ("job", "packet", "dispatch"):
            raise ValueError(f"unknown transition entity: {entity!r}")
        if from_status is not None and from_status == to_status:
            return 0  # not a transition; keep the log signal clean
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO transition_log(entity, entity_id, job_id, "
                "from_status, to_status, actor, reason, metadata, "
                "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (entity, int(entity_id),
                 int(job_id) if job_id is not None else None,
                 from_status, str(to_status),
                 str(actor or "system"), str(reason or ""),
                 json.dumps(strip_secrets(metadata or {})), _now()))
            self._conn.commit()
            return int(cur.lastrowid)

    def list_transitions(self, entity=None, entity_id=None,
                         job_id=None, limit=200) -> list[dict]:
        clauses, params = [], []
        if entity is not None:
            clauses.append("entity = ?")
            params.append(entity)
        if entity_id is not None:
            clauses.append("entity_id = ?")
            params.append(int(entity_id))
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(int(job_id))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM transition_log {where} "
            "ORDER BY id DESC LIMIT ?",
            params + [int(limit)]).fetchall()
        out = []
        for row in rows:
            entry = dict(row)
            entry["metadata"] = _json_value(entry["metadata"], {})
            out.append(entry)
        return out

    # -- gate events (Phase 0 honesty, record-only) -------------------
    def record_gate_event(self, job_id, verdict, rule_codes,
                          evidence=None, source="classify") -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO gate_events(job_id, verdict, rule_codes, "
                "evidence, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (int(job_id), str(verdict),
                 json.dumps(list(rule_codes or [])),
                 json.dumps(list(evidence or [])),
                 str(source or "classify"), _now()))
            self._conn.commit()
            return int(cur.lastrowid)

    def list_gate_events(self, job_id=None, limit=100) -> list[dict]:
        if job_id is None:
            rows = self._conn.execute(
                "SELECT * FROM gate_events ORDER BY id DESC LIMIT ?",
                (int(limit),)).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM gate_events WHERE job_id = ? "
                "ORDER BY id DESC LIMIT ?",
                (int(job_id), int(limit))).fetchall()
        out = []
        for row in rows:
            entry = dict(row)
            entry["rule_codes"] = _json_value(entry["rule_codes"], [])
            entry["evidence"] = _json_value(entry["evidence"], [])
            out.append(entry)
        return list(reversed(out))

    # -- self-improvement outcomes ------------------------------------
    def record_self_improve_outcome(self, kind: str, detail: dict,
                                    reversible: bool = False) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO self_improve_outcomes"
                "(kind, detail, reversible, created_at) "
                "VALUES (?, ?, ?, ?)",
                (str(kind), json.dumps(detail or {}),
                 1 if reversible else 0, _now()),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_self_improve_outcomes(self, limit: int = 100) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM self_improve_outcomes ORDER BY id DESC "
            "LIMIT ?", (int(limit),)).fetchall()
        out = []
        for row in rows:
            entry = dict(row)
            entry["detail"] = _json_value(entry["detail"], {})
            entry["reversible"] = bool(entry["reversible"])
            out.append(entry)
        return list(reversed(out))

    # -- referrals -----------------------------------------------------
    def add_referral(self, referral: dict) -> int:
        source = dict(referral)
        aliases = {"name": "person_name", "title": "role", "url": "contact_url",
                   "message": "draft_message"}
        data = {}
        for key, value in source.items():
            column = aliases.get(key, key)
            if column in REFERRAL_COLUMNS and value is not None:
                data[column] = value
        now = _now()
        with self._lock:
            if source.get("id") is not None:
                if data:
                    assignments = ", ".join(f"{c} = ?" for c in data)
                    self._conn.execute(
                        f"UPDATE referrals SET {assignments}, updated_at = ? WHERE id = ?",
                        list(data.values()) + [now, source["id"]],
                    )
                    self._conn.commit()
                return int(source["id"])
            columns = [c for c in REFERRAL_COLUMNS if c in data]
            if columns:
                sql = (
                    f"INSERT INTO referrals({', '.join(columns)}, created_at, updated_at) "
                    f"VALUES ({', '.join('?' * len(columns))}, ?, ?)"
                )
                cur = self._conn.execute(sql, [data[c] for c in columns] + [now, now])
            else:
                cur = self._conn.execute(
                    "INSERT INTO referrals(created_at, updated_at) VALUES (?, ?)",
                    (now, now),
                )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_referrals(self, job_id: Optional[int] = None,
                       status: Optional[str] = None) -> list[dict]:
        clauses, params = [], []
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM referrals {where} ORDER BY id", params
        ).fetchall()
        return [dict(row) for row in rows]

    # -- scan runs -----------------------------------------------------
    def add_scan_run(self, run: Optional[dict] = None, **fields: Any) -> int:
        data = {**(run or {}), **fields}
        columns = [c for c in ("source", "status", "started_at", "finished_at",
                               "found_count", "saved_count", "summary")
                   if data.get(c) is not None]
        values = [data[c] for c in columns]
        columns.append("metadata")
        values.append(json.dumps(data.get("metadata") or {}))
        with self._lock:
            cur = self._conn.execute(
                f"INSERT INTO scan_runs({', '.join(columns)}, created_at) "
                f"VALUES ({', '.join('?' * len(columns))}, ?)",
                values + [_now()],
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def list_scan_runs(self, limit: int = 50) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (int(limit),)
        ).fetchall()
        runs = []
        for row in rows:
            run = dict(row)
            run["metadata"] = _json_value(run["metadata"], {})
            runs.append(run)
        return runs

    # -- screening answers ---------------------------------------------
    def save_screening_answer(self, answer: dict) -> int:
        source = dict(answer)
        columns = [c for c in ("job_id", "packet_id", "question", "answer",
                               "category", "country", "note")
                   if source.get(c) is not None]
        values = [source[c] for c in columns]
        for flag in ("is_knockout", "flagged"):
            columns.append(flag)
            values.append(1 if source.get(flag) else 0)
        now = _now()
        with self._lock:
            cur = self._conn.execute(
                f"INSERT INTO screening_answers({', '.join(columns)}, "
                f"created_at, updated_at) VALUES ({', '.join('?' * len(columns))}, ?, ?)",
                values + [now, now],
            )
            self._conn.commit()
            return int(cur.lastrowid)

    # Alias matching the add_* naming used elsewhere.
    add_screening_answer = save_screening_answer

    def list_screening_answers(self, job_id: Optional[int] = None,
                               packet_id: Optional[int] = None) -> list[dict]:
        clauses, params = [], []
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        if packet_id is not None:
            clauses.append("packet_id = ?")
            params.append(packet_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM screening_answers {where} ORDER BY id", params
        ).fetchall()
        out = []
        for row in rows:
            entry = dict(row)
            entry["is_knockout"] = bool(entry["is_knockout"])
            entry["flagged"] = bool(entry["flagged"])
            out.append(entry)
        return out

    # -- cursors -------------------------------------------------------
    def get_cursor(self, name: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value FROM cursors WHERE name = ?", (name,)
        ).fetchone()
        if row is None:
            return default
        return _json_value(row[0], default)

    def set_cursor(self, name: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO cursors(name, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET value = excluded.value, "
                "updated_at = excluded.updated_at",
                (name, json.dumps(value), _now()),
            )
            self._conn.commit()

    def all_cursors(self) -> dict:
        return {
            row["name"]: _json_value(row["value"], None)
            for row in self._conn.execute("SELECT name, value FROM cursors")
        }

    # -- submission evidence (immutable) --------------------------------
    @staticmethod
    def _evidence_missing(data: dict) -> list:
        missing = []
        for field in EVIDENCE_REQUIRED_FIELDS:
            value = data.get(field)
            if field == "cover_letter_as_sent":
                # No cover letter is complete only when the mode says
                # the form offered no option, or none was sent by rule.
                if not value and str(data.get("cover_letter_mode")
                                     or "") not in ("no", "no option"):
                    missing.append(field)
            elif field in ("screening_qa", "attempt_chain"):
                if not isinstance(value, list) or not value:
                    missing.append(field)
            elif field == "salary_answer":
                if not isinstance(value, dict) or not (
                        value.get("value") is not None
                        or value.get("answer")):
                    missing.append(field)
            elif value in (None, "", []):
                missing.append(field)
        return missing

    def _evidence_dict(self, row) -> dict:
        entry = dict(row)
        for key in ("screening_qa", "attempt_chain", "missing_fields"):
            entry[key] = _json_value(entry.get(key), [])
        entry["salary_answer"] = _json_value(entry.get("salary_answer"), {})
        entry["cv_design_proof"] = _json_value(
            entry.get("cv_design_proof"), {})
        return entry

    def get_submission_evidence(self, job_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM submission_evidence WHERE job_id = ?",
            (job_id,)).fetchone()
        return self._evidence_dict(row) if row else None

    def list_submission_evidence(self) -> list[dict]:
        return [self._evidence_dict(row) for row in self._conn.execute(
            "SELECT * FROM submission_evidence ORDER BY id")]

    def evidence_manifest(self) -> dict:
        rows = self.list_submission_evidence()
        return {
            "count": len(rows),
            "complete": sum(1 for r in rows
                            if r["completeness"] == "complete"),
            "incomplete": sum(1 for r in rows
                              if r["completeness"] != "complete"),
            "entries": [
                {"job_id": r["job_id"], "packet_id": r.get("packet_id"),
                 "dispatch_id": r.get("dispatch_id"),
                 "submitted_at": r.get("submitted_at"),
                 "apply_route": r.get("apply_route"),
                 "apply_url": r.get("apply_url"),
                 "completeness": r["completeness"],
                 "missing_fields": r["missing_fields"],
                 "cv_filename": r.get("cv_filename"),
                 "cv_file_format": r.get("cv_file_format"),
                 "cv_file_sha256": r.get("cv_file_sha256"),
                 "cv_file_size_bytes": r.get("cv_file_size_bytes"),
                 "cv_file_page_count": r.get("cv_file_page_count"),
                 "cv_master_sha256": r.get("cv_master_sha256"),
                 "source": r.get("source"),
                 "content_hash": r["content_hash"],
                 "recorded_at": r["recorded_at"]}
                for r in rows],
        }

    def record_submission_evidence(
            self, job_id: int, evidence: dict,
            allow_incomplete: bool = False,
            notification_suppressed_reason: Optional[str] = None) -> dict:
        """Record immutable evidence for one submitted application.

        Missing required fields refuse the record unless the caller
        explicitly allows an incomplete record, which is then labelled
        incomplete with every missing field named. One row per job:
        a second record is a duplicate and refuses.

        A confirmation receipt also enqueues the one success alert
        for this submission. Evidence with source backfill (or any
        historical source) enqueues suppressed and never alerts;
        no confirmation receipt means no alert at all.
        """
        job = self.get_job(job_id)
        if job is None:
            raise KeyError(f"no job with id {job_id}")
        if self.get_submission_evidence(job_id) is not None:
            raise ValueError(
                f"job {job_id} already has submission evidence; "
                "evidence is immutable and duplicates are refused")
        data = dict(evidence or {})
        # Aliases from runner and packet shapes.
        data.setdefault("cv_as_sent", data.get("cv") or data.get(
            "tailored_resume") or data.get("resume"))
        data.setdefault("cover_letter_as_sent",
                        data.get("cover_letter"))
        data.setdefault("confirmation_receipt",
                        data.get("confirmation")
                        or data.get("confirmation_text"))
        data.setdefault("apply_url", data.get("url")
                        or job.get("apply_url") or job.get("job_url"))
        data.setdefault("apply_route", data.get("route")
                        or job.get("application_method"))
        data.setdefault("submitted_at", data.get("timestamp")
                        or job.get("applied_at"))
        data.setdefault("cover_letter_mode",
                        job.get("cover_letter_mode"))
        if not isinstance(data.get("salary_answer"), dict):
            raw = data.get("salary_answer")
            if raw is not None:
                data["salary_answer"] = {"value": raw}
            elif job.get("salary_answer") is not None:
                data["salary_answer"] = {
                    "value": job.get("salary_answer"),
                    "currency": job.get("salary_answer_currency"),
                    "source": job.get("salary_answer_source")}
        # CV file lineage: explicit evidence wins, else the packet
        # file row is the record of the exact file uploaded.
        packet_file = None
        if data.get("packet_id"):
            try:
                packet_file = self.get_packet_file(data["packet_id"])
            except Exception:
                packet_file = None
        if packet_file:
            data.setdefault("cv_file_sha256", packet_file.get("sha256"))
            data.setdefault("cv_file_size_bytes",
                            packet_file.get("size_bytes"))
            data.setdefault("cv_file_page_count",
                            packet_file.get("page_count"))
            data.setdefault("cv_file_format", packet_file.get("format"))
            data.setdefault("cv_filename", packet_file.get("filename"))
            data.setdefault("cv_master_sha256",
                            packet_file.get("master_sha256"))
            data.setdefault("cv_design_proof", {
                "source": packet_file.get("source"),
                "master_format": packet_file.get("master_format"),
                "flags": packet_file.get("flags") or [],
                **(packet_file.get("proof") or {})})
        missing = self._evidence_missing(data)
        if missing and not allow_incomplete:
            raise ValueError(
                "submission evidence incomplete, refused. Missing: "
                + ", ".join(missing)
                + ". Pass allow_incomplete=True only to label it "
                  "incomplete on the record.")
        canonical = {
            "job_id": job_id,
            "packet_id": data.get("packet_id"),
            "dispatch_id": data.get("dispatch_id"),
            "cv_as_sent": data.get("cv_as_sent"),
            "cover_letter_as_sent": data.get("cover_letter_as_sent"),
            "cover_letter_mode": data.get("cover_letter_mode"),
            "screening_qa": data.get("screening_qa") or [],
            "salary_answer": data.get("salary_answer") or {},
            "apply_route": data.get("apply_route"),
            "apply_url": data.get("apply_url"),
            "submitted_at": data.get("submitted_at"),
            "confirmation_receipt": data.get("confirmation_receipt"),
            "attempt_chain": data.get("attempt_chain") or [],
            "cv_file_sha256": data.get("cv_file_sha256"),
            "cv_file_size_bytes": data.get("cv_file_size_bytes"),
            "cv_file_page_count": data.get("cv_file_page_count"),
            "cv_file_format": data.get("cv_file_format"),
            "cv_filename": data.get("cv_filename"),
            "cv_master_sha256": data.get("cv_master_sha256"),
            "cv_design_proof": data.get("cv_design_proof") or {},
            "completeness": "incomplete" if missing else "complete",
            "missing_fields": missing,
            "source": str(data.get("source") or "live"),
        }
        digest = hashlib.sha256(json.dumps(
            canonical, sort_keys=True, ensure_ascii=False,
            default=str).encode("utf-8")).hexdigest()
        with self._lock:
            self._conn.execute(
                "INSERT INTO submission_evidence(job_id, packet_id, "
                "dispatch_id, cv_as_sent, cover_letter_as_sent, "
                "cover_letter_mode, screening_qa, salary_answer, "
                "apply_route, apply_url, submitted_at, "
                "confirmation_receipt, attempt_chain, completeness, "
                "missing_fields, source, content_hash, recorded_at, "
                "cv_file_sha256, cv_file_size_bytes, "
                "cv_file_page_count, cv_file_format, cv_filename, "
                "cv_master_sha256, cv_design_proof) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job_id, canonical["packet_id"],
                 canonical["dispatch_id"], canonical["cv_as_sent"],
                 canonical["cover_letter_as_sent"],
                 canonical["cover_letter_mode"],
                 json.dumps(canonical["screening_qa"]),
                 json.dumps(canonical["salary_answer"]),
                 canonical["apply_route"], canonical["apply_url"],
                 canonical["submitted_at"],
                 canonical["confirmation_receipt"],
                 json.dumps(canonical["attempt_chain"]),
                 canonical["completeness"], json.dumps(missing),
                 canonical["source"], digest, _now(),
                 canonical["cv_file_sha256"],
                 canonical["cv_file_size_bytes"],
                 canonical["cv_file_page_count"],
                 canonical["cv_file_format"],
                 canonical["cv_filename"],
                 canonical["cv_master_sha256"],
                 json.dumps(canonical["cv_design_proof"])))
            self._conn.commit()
        self.add_event(
            "submission_evidence_recorded",
            f"Submission evidence for job {job_id}: "
            f"{canonical['completeness']}"
            + (f", missing {', '.join(missing)}" if missing else "")
            + f". Hash {digest[:12]}.",
            job_id=job_id,
            metadata={"completeness": canonical["completeness"],
                      "missing_fields": missing,
                      "content_hash": digest})
        record = self.get_submission_evidence(job_id)
        self.enqueue_submission_notification(
            job, record,
            suppressed_reason=notification_suppressed_reason)
        return record

    def record_submission(self, job_id: int, evidence: Optional[dict] = None,
                          allow_incomplete: bool = False) -> dict:
        """Mark applied only with evidence, or labelled incomplete.

        Without evidence this refuses, so no submitted application can
        sit on the tracker with nothing behind it. With
        allow_incomplete=True the job is marked applied and the
        evidence row is labelled incomplete with missing fields named.

        When a confirmation receipt is present, exactly one success
        notification is queued for the agent to send (dedupe by
        evidence id). The queued or suppressed row comes back under
        "notification" so the caller can drain it at once.
        """
        record = self.record_submission_evidence(
            job_id, evidence or {}, allow_incomplete=allow_incomplete)
        now = record.get("submitted_at") or _now()
        self.update_job(
            job_id, status="applied", workflow_stage="applied",
            applied_at=now, submission_outcome="submitted",
            confirmation_text=record.get("confirmation_receipt"),
            application_method=record.get("apply_route"),
            apply_url=record.get("apply_url"))
        if record.get("packet_id"):
            try:
                self.set_packet_status(record["packet_id"], "submitted")
            except Exception:
                pass
        job = self.get_job(job_id)
        notification = self.enqueue_submission_notification(job, record)
        return {"job": job, "evidence": record,
                "notification": notification}

    def backfill_submission_evidence(self) -> dict:
        """Build evidence from packets, answers and events where held.

        Applied jobs and submitted packets only. Anything not held is
        labelled missing, never invented. Idempotent: jobs that
        already have evidence are skipped. Backfilled evidence is
        historical: its notification row is suppressed, never sent.
        """
        created, skipped, incomplete = 0, 0, 0
        for job in self.list_jobs():
            packets = self.list_packets(job_id=job["id"])
            submitted = [p for p in packets
                         if p.get("status") == "submitted"]
            if job.get("status") != "applied" and not submitted:
                continue
            if self.get_submission_evidence(job["id"]) is not None:
                skipped += 1
                continue
            packet = (submitted or packets or [None])[-1]
            answers = self.list_screening_answers(job_id=job["id"])
            events = list(reversed(self.list_events(
                limit=1000, job_id=job["id"])))
            chain = [{"type": e.get("type"),
                      "message": e.get("message"),
                      "at": e.get("created_at")} for e in events
                     if "submission" in str(e.get("type") or "")
                     or "attempt" in str(e.get("type") or "")]
            evidence = {
                "packet_id": packet.get("id") if packet else None,
                "cv_as_sent": (packet or {}).get("tailored_resume"),
                "cover_letter_as_sent": (packet or {}).get(
                    "cover_letter"),
                "cover_letter_mode": job.get("cover_letter_mode"),
                "screening_qa": [
                    {"question": a.get("question"),
                     "answer": a.get("answer"),
                     "category": a.get("category")}
                    for a in answers],
                "apply_route": job.get("application_method"),
                "apply_url": job.get("apply_url") or job.get("job_url"),
                "submitted_at": job.get("applied_at"),
                "confirmation_receipt": job.get("confirmation_text"),
                "attempt_chain": chain,
                "source": "backfill",
            }
            record = self.record_submission_evidence(
                job["id"], evidence, allow_incomplete=True)
            created += 1
            if record["completeness"] != "complete":
                incomplete += 1
        return {"created": created, "skipped_existing": skipped,
                "incomplete": incomplete,
                "complete": created - incomplete,
                "notifications_suppressed": sum(
                    1 for row in self.list_notifications(
                        status="suppressed")
                    if "backfill" in str(row.get("suppressed_reason")
                                         or ""))}

    # -- submission-success notification outbox -------------------------
    def _notification_dict(self, row) -> dict:
        entry = dict(row)
        entry["payload"] = _json_value(entry.get("payload"), {})
        return entry

    def get_notification(self, notification_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM notification_outbox WHERE id = ?",
            (notification_id,)).fetchone()
        return self._notification_dict(row) if row else None

    def get_notification_for_evidence(
            self, evidence_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM notification_outbox WHERE evidence_id = ?",
            (evidence_id,)).fetchone()
        return self._notification_dict(row) if row else None

    def enqueue_submission_notification(
            self, job: dict, evidence: dict,
            suppressed_reason: Optional[str] = None,
            now: Optional[datetime] = None) -> Optional[dict]:
        """Queue one success alert for one evidence record.

        Only a confirmation receipt counts as success: without one
        this returns None and nothing is queued, so failed and
        unconfirmed sends never notify as success. Dedupe is the
        unique evidence id: a retry returns the existing row and
        never queues a second alert. Historical evidence (backfill,
        import, demo seed), a discarded job, and alerts switched off
        in Settings all land as suppressed with the reason kept.
        Quiet hours keep the row pending with deferred_until set.
        """
        receipt = str((evidence or {}).get("confirmation_receipt")
                      or "").strip()
        if not receipt:
            return None
        existing = self.get_notification_for_evidence(evidence["id"])
        if existing is not None:
            return existing
        settings = self.get_notification_settings()
        module = _notifications_module()
        historical = getattr(module, "HISTORICAL_SOURCES",
                             ("backfill", "historical", "import",
                              "demo", "demo seed", "seed"))
        source = str(evidence.get("source") or "live").strip().lower()
        reason = suppressed_reason
        if reason is None and job.get("status") == "discarded":
            reason = "job discarded; never notify as success"
        if reason is None and source in historical:
            reason = (f"historical evidence (source: {source}); "
                      "never alerted")
        if reason is None and not settings.get("enabled"):
            reason = "submission alerts switched off in Settings"
        if module is not None:
            payload = module.build_notification_payload(
                job, evidence,
                base_url=settings.get("tracker_base_url"),
                tz=settings.get("timezone"),
                channel=settings.get("channel", "agent_chat"))
        else:
            payload = _fallback_alert_payload(job, evidence, settings)
        deferred_until = None
        if reason is None and module is not None:
            moment = now or datetime.now(timezone.utc)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            defer = module.quiet_hours_defer_until(
                moment, settings.get("quiet_hours_start"),
                settings.get("quiet_hours_end"),
                settings.get("timezone"))
            if defer is not None:
                deferred_until = defer.astimezone(
                    timezone.utc).isoformat().replace("+00:00", "Z")
        status = "suppressed" if reason else "pending"
        payload["suppressed_reason"] = reason
        payload["deferred_until"] = deferred_until
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO notification_outbox"
                "(evidence_id, job_id, status, channel, payload, "
                "suppressed_reason, deferred_until, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (evidence["id"], job["id"], status,
                 settings.get("channel", "agent_chat"),
                 json.dumps(payload, ensure_ascii=False), reason,
                 deferred_until, _now()))
            self._conn.commit()
        row = self.get_notification_for_evidence(evidence["id"])
        self.add_event(
            "submission_notification_" + status,
            f"Submission notification for job {job['id']}: {status}"
            + (f" ({reason})" if reason else "")
            + (f", deferred until {deferred_until}"
               if deferred_until else "") + ".",
            job_id=job["id"],
            metadata={"notification_id": row["id"] if row else None,
                      "evidence_id": evidence["id"],
                      "status": status, "reason": reason,
                      "deferred_until": deferred_until,
                      "tracker_url": payload.get("tracker_url")})
        return row

    def list_notifications(self, status: Optional[str] = None,
                           limit: Optional[int] = None) -> list[dict]:
        if status is not None and status not in NOTIFICATION_STATUSES:
            raise ValueError(f"unknown notification status: {status!r}")
        where = "WHERE status = ?" if status else ""
        params = [status] if status else []
        rows = self._conn.execute(
            f"SELECT * FROM notification_outbox {where} ORDER BY id",
            params).fetchall()
        out = [self._notification_dict(row) for row in rows]
        return out[:limit] if limit else out

    def list_pending_notifications(
            self, now: Optional[datetime] = None,
            include_deferred: bool = False,
            limit: Optional[int] = None) -> list[dict]:
        """Pending alerts due for delivery, oldest first.

        Quiet hours defer, never drop: a row inside the quiet
        window (or before its deferred_until) stays pending and is
        left out here until the window ends. Pass
        include_deferred=True to see the deferred rows too.
        """
        moment = now or datetime.now(timezone.utc)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        settings = self.get_notification_settings()
        module = _notifications_module()
        quiet_until = None
        if module is not None and not include_deferred:
            quiet_until = module.quiet_hours_defer_until(
                moment, settings.get("quiet_hours_start"),
                settings.get("quiet_hours_end"),
                settings.get("timezone"))
        due = []
        for row in self.list_notifications(status="pending"):
            deferred = _parse_dt(row.get("deferred_until"))
            if not include_deferred and (
                    quiet_until is not None
                    or (deferred is not None and deferred > moment)):
                if quiet_until is not None and deferred is None:
                    stamp = quiet_until.astimezone(
                        timezone.utc).isoformat().replace("+00:00", "Z")
                    with self._lock:
                        self._conn.execute(
                            "UPDATE notification_outbox "
                            "SET deferred_until = ? WHERE id = ?",
                            (stamp, row["id"]))
                        self._conn.commit()
                continue
            due.append(row)
        return due[:limit] if limit else due

    def mark_notification_sent(
            self, notification_id: Optional[int] = None,
            evidence_id: Optional[int] = None,
            channel: Optional[str] = None) -> dict:
        """Mark one alert delivered. Idempotent for a sent row."""
        row = self.get_notification(notification_id) \
            if notification_id is not None else \
            self.get_notification_for_evidence(evidence_id)
        if row is None:
            raise KeyError("no such notification")
        if row["status"] == "sent":
            return row
        if row["status"] != "pending":
            raise ValueError(
                f"notification {row['id']} is {row['status']}; "
                "only a pending alert can be marked sent")
        with self._lock:
            self._conn.execute(
                "UPDATE notification_outbox SET status = 'sent', "
                "sent_at = ?, attempts = attempts + 1, "
                "last_error = NULL, channel = ? WHERE id = ?",
                (_now(), channel or row["channel"], row["id"]))
            self._conn.commit()
        self.add_event(
            "submission_notification_sent",
            f"Submission notification {row['id']} sent for job "
            f"{row['job_id']} via {channel or row['channel']}.",
            job_id=row["job_id"],
            metadata={"notification_id": row["id"],
                      "evidence_id": row["evidence_id"]})
        return self.get_notification(row["id"])

    def mark_notification_failed(
            self, notification_id: int, error: str,
            give_up: bool = False) -> dict:
        """Record a failed delivery attempt.

        The row stays pending for the next drain unless give_up is
        set, which parks it as failed with the error kept.
        """
        row = self.get_notification(notification_id)
        if row is None:
            raise KeyError(f"no notification with id {notification_id}")
        if row["status"] != "pending":
            raise ValueError(
                f"notification {notification_id} is {row['status']}; "
                "only a pending alert can record a failed attempt")
        with self._lock:
            self._conn.execute(
                "UPDATE notification_outbox SET attempts = attempts + 1, "
                "last_error = ?, status = ? WHERE id = ?",
                (str(error)[:500],
                 "failed" if give_up else "pending", notification_id))
            self._conn.commit()
        return self.get_notification(notification_id)

    def attempt_webhook_delivery(
            self, notification_id: int, timeout: float = 10,
            sender=None) -> dict:
        """Post one pending alert to the configured webhook.

        Success marks the row sent. Failure keeps it pending with
        attempts counted and the error kept, ready for the next
        drain. ``sender`` is a test seam taking (url, payload).
        """
        row = self.get_notification(notification_id)
        if row is None:
            raise KeyError(f"no notification with id {notification_id}")
        if row["status"] != "pending":
            return {"ok": False, "notification": row,
                    "error": f"notification is {row['status']}, "
                             "not pending"}
        settings = self.get_notification_settings()
        url = str(settings.get("webhook_url") or "").strip()
        if not url:
            updated = self.mark_notification_failed(
                notification_id,
                "no webhook_url set in notification settings")
            return {"ok": False, "notification": updated,
                    "error": updated["last_error"]}
        if sender is None:
            module = _notifications_module()
            if module is None:
                updated = self.mark_notification_failed(
                    notification_id,
                    "pipeline/notifications.py unavailable")
                return {"ok": False, "notification": updated,
                        "error": updated["last_error"]}
            sender = lambda target, payload: module.send_webhook(  # noqa: E731
                target, payload, timeout=timeout)
        result = sender(url, row["payload"])
        if isinstance(result, dict) and result.get("ok"):
            updated = self.mark_notification_sent(
                notification_id, channel="webhook")
            return {"ok": True, "status": result.get("status"),
                    "notification": updated}
        error = (result or {}).get("error") \
            if isinstance(result, dict) else str(result)
        updated = self.mark_notification_failed(
            notification_id, error or "webhook send failed")
        return {"ok": False, "notification": updated,
                "error": updated["last_error"]}

    def attempt_telegram_delivery(
            self, notification_id: int, sender=None) -> dict:
        """Send one pending alert through the linked Telegram bot.

        Success marks the row sent on the telegram channel. Any
        failure, including Telegram chosen but not linked, keeps the
        row pending with attempts counted and the redacted error
        kept. Nothing falls back to another channel silently.
        ``sender`` is a test seam taking the exact message text and
        returning a dict, or raising with a redacted message.
        """
        row = self.get_notification(notification_id)
        if row is None:
            raise KeyError(f"no notification with id {notification_id}")
        if row["status"] != "pending":
            return {"ok": False, "notification": row,
                    "error": f"notification is {row['status']}, "
                             "not pending"}
        message = str((row.get("payload") or {}).get("message") or "")
        if sender is None:
            sender = _telegram_sender(self.path)
            if sender is None:
                updated = self.mark_notification_failed(
                    notification_id,
                    "pipeline/telegram_channel.py unavailable")
                return {"ok": False, "notification": updated,
                        "error": updated["last_error"]}
        try:
            result = sender(message)
        except Exception as exc:  # redacted by the channel module
            updated = self.mark_notification_failed(
                notification_id, str(exc)[:500])
            return {"ok": False, "notification": updated,
                    "error": updated["last_error"]}
        if isinstance(result, dict) and result.get("ok") is False:
            updated = self.mark_notification_failed(
                notification_id,
                str(result.get("error") or "telegram send failed"))
            return {"ok": False, "notification": updated,
                    "error": updated["last_error"]}
        updated = self.mark_notification_sent(
            notification_id, channel="telegram")
        return {"ok": True, "notification": updated,
                "message_ids": (result or {}).get("message_ids")
                if isinstance(result, dict) else None}

    def backfill_notification_outbox(self) -> dict:
        """Suppress historical evidence that predates the outbox.

        Every evidence row with no outbox row gets a suppressed one
        marked historical, so old submissions never alert. Safe to
        call again: rows that already exist are left alone.
        """
        created = 0
        evidence_rows = self.list_submission_evidence()
        if not evidence_rows:
            return {"created_suppressed": 0,
                    "total": len(self.list_notifications())}
        try:
            settings = self.get_notification_settings()
        except Exception:
            # A partial old database may lack the settings table.
            # Historical suppression still runs on defaults.
            settings = dict(NOTIFICATION_DEFAULTS)
        module = _notifications_module()
        for evidence in evidence_rows:
            if self.get_notification_for_evidence(
                    evidence["id"]) is not None:
                continue
            job = self.get_job(evidence["job_id"]) or {
                "id": evidence["job_id"]}
            if module is not None:
                payload = module.build_notification_payload(
                    job, evidence,
                    base_url=settings.get("tracker_base_url"),
                    tz=settings.get("timezone"),
                    channel=settings.get("channel", "agent_chat"))
            else:
                payload = _fallback_alert_payload(job, evidence, settings)
            reason = ("historical evidence from before submission "
                      "alerts; never alerted")
            payload["suppressed_reason"] = reason
            payload["deferred_until"] = None
            with self._lock:
                cur = self._conn.execute(
                    "INSERT OR IGNORE INTO notification_outbox"
                    "(evidence_id, job_id, status, channel, payload, "
                    "suppressed_reason, created_at) "
                    "VALUES (?, ?, 'suppressed', ?, ?, ?, ?)",
                    (evidence["id"], evidence["job_id"],
                     settings.get("channel", "agent_chat"),
                     json.dumps(payload, ensure_ascii=False), reason,
                     _now()))
                self._conn.commit()
            created += 1 if cur.rowcount else 0
        return {"created_suppressed": created,
                "total": len(self.list_notifications())}

    def notification_report(self) -> dict:
        rows = self.list_notifications()
        counts = {status: 0 for status in NOTIFICATION_STATUSES}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        return {"total": len(rows), "counts": counts,
                "pending_due": len(self.list_pending_notifications()),
                "settings": self.get_notification_settings()}

    # -- per-application dispatch ---------------------------------------
    def _dispatch_dict(self, row) -> dict:
        entry = dict(row)
        entry["attempts"] = _json_value(entry.get("attempts"), [])
        entry["result"] = _json_value(entry.get("result"), {})
        return entry

    def create_dispatch(self, job_id: int, packet_id=None, site=None,
                        kind: str = "application") -> dict:
        """One dispatch task per approved application. Idempotent.

        A second call for the same job returns the existing record, so
        two agents can never own the same application.
        """
        job = self.get_job(job_id)
        if job is None:
            raise KeyError(f"no job with id {job_id}")
        if job.get("status") == "discarded" or \
                job.get("workflow_stage") == "discarded" or \
                job.get("discarded_at"):
            raise PermissionError(
                "discarded needs-handoff roles are never dispatched")
        existing = self.get_dispatch(job_id)
        if existing is not None:
            return existing
        if site is None:
            url = job.get("apply_url") or job.get("job_url") or ""
            site = (urlsplit(str(url)).hostname or "").lower()
            site = site.removeprefix("www.") or None
        now = _now()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO dispatch_tasks(job_id, packet_id, kind, "
                "status, site, agent_id, wait_reason, attempts, "
                "created_at, updated_at) VALUES (?, ?, ?, 'queued', "
                "?, ?, ?, '[]', ?, ?)",
                (job_id, packet_id, kind, site,
                 f"agent-job-{job_id}", "queued for dispatch", now, now))
            self._conn.commit()
            dispatch_id = int(cur.lastrowid)
        self.record_transition(
            "dispatch", dispatch_id, None, "queued",
            actor="system", reason="dispatch created", job_id=job_id)
        self.add_event(
            "dispatch_created",
            f"Dispatch {dispatch_id} created for job {job_id} "
            f"(one agent per application).",
            job_id=job_id, metadata={"dispatch_id": dispatch_id,
                                     "site": site})
        return self.get_dispatch(job_id)

    def get_dispatch(self, job_id: int) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT * FROM dispatch_tasks WHERE job_id = ?",
            (job_id,)).fetchone()
        return self._dispatch_dict(row) if row else None

    def list_dispatch(self, status: Optional[str] = None) -> list[dict]:
        if status is None:
            rows = self._conn.execute(
                "SELECT * FROM dispatch_tasks ORDER BY id").fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM dispatch_tasks WHERE status = ? "
                "ORDER BY id", (status,)).fetchall()
        return [self._dispatch_dict(row) for row in rows]

    def update_dispatch(self, job_id: int, status: str,
                        wait_reason=None, eta_at=None, result=None,
                        attempt=None) -> dict:
        if status not in DISPATCH_STATUSES:
            raise ValueError(f"unknown dispatch status: {status!r}")
        current = self.get_dispatch(job_id)
        if current is None:
            raise KeyError(f"no dispatch for job {job_id}")
        now = _now()
        attempts = list(current.get("attempts") or [])
        if attempt is not None:
            attempts.append(attempt)
        stamps = {"dispatched": "dispatched_at", "running": "started_at",
                  "completed": "finished_at", "blocked": "finished_at",
                  "failed": "finished_at", "discarded": "finished_at"}
        assignments = ["status = ?", "updated_at = ?", "attempts = ?"]
        values = [status, now, json.dumps(attempts)]
        if wait_reason is not None:
            assignments.append("wait_reason = ?")
            values.append(wait_reason)
        if eta_at is not None:
            assignments.append("eta_at = ?")
            values.append(eta_at)
        if result is not None:
            assignments.append("result = ?")
            values.append(json.dumps(result))
        stamp = stamps.get(status)
        if stamp:
            assignments.append(f"{stamp} = ?")
            values.append(now)
        with self._lock:
            self._conn.execute(
                f"UPDATE dispatch_tasks SET {', '.join(assignments)} "
                "WHERE job_id = ?", values + [job_id])
            self._conn.commit()
        self.record_transition(
            "dispatch", current.get("id") or job_id,
            current.get("status"), status, actor="system",
            reason=wait_reason or "", job_id=job_id)
        return self.get_dispatch(job_id)

    def dispatch_report(self) -> dict:
        rows = self.list_dispatch()
        counts = {status: 0 for status in DISPATCH_STATUSES}
        wait_reasons: dict[str, int] = {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
            if row["status"] in ("queued", "dispatched", "waiting") and \
                    row.get("wait_reason"):
                wait_reasons[row["wait_reason"]] = \
                    wait_reasons.get(row["wait_reason"], 0) + 1
        return {"total": len(rows), "counts": counts,
                "dispatched": counts.get("dispatched", 0),
                "running": counts.get("running", 0),
                "queued": counts.get("queued", 0),
                "waiting": counts.get("waiting", 0),
                "wait_reasons": wait_reasons,
                "records": rows}

    # -- proof ledger (Phase 1, schema v11) ---------------------------
    @staticmethod
    def _claim_hash(text: str) -> str:
        normalised = re.sub(r"\s+", " ", str(text or "")).strip().lower()
        return hashlib.sha256(normalised.encode("utf-8")).hexdigest()

    @staticmethod
    def _source_dict(row) -> dict:
        entry = dict(row)
        entry["metadata"] = _json_value(entry.get("metadata"), {})
        return entry

    @staticmethod
    def _claim_dict(row) -> dict:
        entry = dict(row)
        entry["detail"] = _json_value(entry.get("detail"), {})
        entry["reviewed"] = bool(entry.get("reviewed"))
        return entry

    def upsert_profile_source(self, kind, label, filename=None,
                              content_hash=None, location=None,
                              location_status="not_stated",
                              metadata=None):
        """One source per kind plus content hash. Returns (row, created)."""
        if kind not in PROFILE_SOURCE_KINDS:
            raise ValueError(f"unknown profile source kind: {kind!r}")
        if not content_hash:
            raise ValueError("profile source needs a content_hash")
        if location_status not in ("detected", "not_stated"):
            location_status = "detected" if location else "not_stated"
        if location_status == "not_stated":
            location = None
        now = _now()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM profile_source WHERE kind = ? "
                "AND content_hash = ?", (kind, content_hash)).fetchone()
            if existing is not None:
                return self._source_dict(existing), False
            cur = self._conn.execute(
                "INSERT INTO profile_source(kind, label, filename, "
                "content_hash, location, location_status, metadata, "
                "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (kind, str(label or kind), filename, content_hash,
                 location, location_status,
                 json.dumps(metadata or {}), now, now))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM profile_source WHERE id = ?",
                (cur.lastrowid,)).fetchone()
            return self._source_dict(row), True

    def get_profile_source(self, source_id):
        row = self._conn.execute(
            "SELECT * FROM profile_source WHERE id = ?",
            (int(source_id),)).fetchone()
        return self._source_dict(row) if row else None

    def list_profile_sources(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT s.*, COUNT(c.id) AS claim_count, "
            "COALESCE(SUM(c.reviewed), 0) AS reviewed_count "
            "FROM profile_source s LEFT JOIN claim c "
            "ON c.source_id = s.id GROUP BY s.id ORDER BY s.id"
        ).fetchall()
        return [self._source_dict(row) for row in rows]

    def delete_profile_source(self, source_id) -> dict:
        """Delete one source and everything that traces to it.

        Claims, edges and requirement evidence cascade by foreign
        key; the claim delete trigger clears each FTS row as its
        claim cascades away (verified by the cascade test)."""
        source = self.get_profile_source(source_id)
        if source is None:
            raise KeyError(f"no profile source with id {source_id}")
        with self._lock:
            claims = self._conn.execute(
                "SELECT id, text, kind, section FROM claim "
                "WHERE source_id = ?", (int(source_id),)).fetchall()
            edges = self._conn.execute(
                "SELECT COUNT(*) FROM claim_edge WHERE "
                "from_claim_id IN (SELECT id FROM claim WHERE "
                "source_id = ?) OR to_claim_id IN (SELECT id FROM "
                "claim WHERE source_id = ?)",
                (int(source_id), int(source_id))).fetchone()[0]
            evidence = self._conn.execute(
                "SELECT COUNT(*) FROM requirement_evidence WHERE "
                "claim_id IN (SELECT id FROM claim WHERE "
                "source_id = ?)", (int(source_id),)).fetchone()[0]
            self._conn.execute(
                "DELETE FROM profile_source WHERE id = ?",
                (int(source_id),))
            self._conn.commit()
        return {"source_id": int(source_id),
                "claims_deleted": len(claims),
                "edges_deleted": int(edges),
                "requirement_evidence_deleted": int(evidence)}

    def upsert_claim(self, source_id, kind="other", text="",
                     section=None, detail=None, confidence=None,
                     reviewed=False):
        """Insert or return the existing claim. Returns (row, created).

        Re-upserting with reviewed=True marks the claim reviewed;
        reviewed never flips back to unreviewed through an upsert."""
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not text:
            raise ValueError("claim text is empty")
        if kind not in CLAIM_KINDS:
            kind = "other"
        if self.get_profile_source(source_id) is None:
            raise KeyError(f"no profile source with id {source_id}")
        digest = self._claim_hash(text)
        now = _now()
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM claim WHERE source_id = ? AND kind = ? "
                "AND normalized_hash = ?",
                (int(source_id), kind, digest)).fetchone()
            if existing is not None:
                if reviewed and not existing["reviewed"]:
                    self._conn.execute(
                        "UPDATE claim SET reviewed = 1, "
                        "updated_at = ? WHERE id = ?",
                        (now, existing["id"]))
                    self._conn.commit()
                    existing = self._conn.execute(
                        "SELECT * FROM claim WHERE id = ?",
                        (existing["id"],)).fetchone()
                return self._claim_dict(existing), False
            cur = self._conn.execute(
                "INSERT INTO claim(source_id, kind, text, "
                "normalized_hash, section, detail, confidence, "
                "reviewed, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (int(source_id), kind, text, digest, section,
                 json.dumps(detail or {}), confidence,
                 1 if reviewed else 0, now, now))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM claim WHERE id = ?",
                (cur.lastrowid,)).fetchone()
            return self._claim_dict(row), True

    def bulk_upsert_claims(self, rows, reviewed=False) -> int:
        """Fast path for large fixtures and bulk imports.

        ``rows`` are (source_id, kind, text, section) tuples.
        Duplicates are ignored. Returns rows inserted."""
        now = _now()
        values = []
        for source_id, kind, text, section in rows:
            clean = re.sub(r"\s+", " ", str(text or "")).strip()
            if not clean:
                continue
            values.append((
                int(source_id),
                kind if kind in CLAIM_KINDS else "other", clean,
                self._claim_hash(clean), section, "{}",
                1 if reviewed else 0, now, now))
        with self._lock:
            before = self._conn.execute(
                "SELECT COUNT(*) FROM claim").fetchone()[0]
            rebuild = len(values) > 500
            if rebuild:
                # Per-row FTS triggers make bulk loads crawl. Drop
                # them under the store lock, load, rebuild the
                # index once, then restore the triggers.
                for trigger in ("claim_fts_insert", "claim_fts_delete",
                                "claim_fts_update"):
                    self._conn.execute(
                        f"DROP TRIGGER IF EXISTS {trigger}")
            self._conn.executemany(
                "INSERT OR IGNORE INTO claim(source_id, kind, text, "
                "normalized_hash, section, detail, reviewed, "
                "created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
            if rebuild:
                self._conn.execute(
                    "INSERT INTO claim_fts(claim_fts) "
                    "VALUES ('rebuild')")
                tables = _SCHEMA_V11_TABLES
                start = tables.index("CREATE TRIGGER")
                end = tables.index("CREATE TABLE IF NOT EXISTS "
                                   "requirement (")
                self._conn.executescript(tables[start:end])
            self._conn.commit()
            after = self._conn.execute(
                "SELECT COUNT(*) FROM claim").fetchone()[0]
        return int(after - before)

    def get_claim(self, claim_id):
        row = self._conn.execute(
            "SELECT * FROM claim WHERE id = ?",
            (int(claim_id),)).fetchone()
        return self._claim_dict(row) if row else None

    def list_claims(self, source_id=None, reviewed=None,
                    limit=1000) -> list[dict]:
        clauses, params = [], []
        if source_id is not None:
            clauses.append("source_id = ?")
            params.append(int(source_id))
        if reviewed is not None:
            clauses.append("reviewed = ?")
            params.append(1 if reviewed else 0)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM claim {where} ORDER BY id LIMIT ?",
            params + [int(limit)]).fetchall()
        return [self._claim_dict(row) for row in rows]

    def set_claim_reviewed(self, claim_id, reviewed=True) -> dict:
        if self.get_claim(claim_id) is None:
            raise KeyError(f"no claim with id {claim_id}")
        with self._lock:
            self._conn.execute(
                "UPDATE claim SET reviewed = ?, updated_at = ? "
                "WHERE id = ?",
                (1 if reviewed else 0, _now(), int(claim_id)))
            self._conn.commit()
        return self.get_claim(claim_id)

    def link_claims(self, from_claim_id, to_claim_id,
                    relation="supports") -> dict:
        if int(from_claim_id) == int(to_claim_id):
            raise ValueError("a claim cannot link to itself")
        for claim_id in (from_claim_id, to_claim_id):
            if self.get_claim(claim_id) is None:
                raise KeyError(f"no claim with id {claim_id}")
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO claim_edge(from_claim_id, "
                "to_claim_id, relation, created_at) "
                "VALUES (?, ?, ?, ?)",
                (int(from_claim_id), int(to_claim_id),
                 str(relation or "supports"), _now()))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM claim_edge WHERE from_claim_id = ? "
                "AND to_claim_id = ? AND relation = ?",
                (int(from_claim_id), int(to_claim_id),
                 str(relation or "supports"))).fetchone()
        return dict(row)

    def list_claim_edges(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM claim_edge ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def query_claims(self, query, limit=20, reviewed_only=False) -> dict:
        """FTS5 search plus one-hop edge neighbours.

        Tokens are quoted and OR-joined for recall; bm25 ranks.
        Neighbours carry via_claim_id and relation so callers can
        show why each neighbour surfaced."""
        tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9+#.-]*",
                            str(query or ""))
        tokens = [t for t in tokens if len(t) >= 2][:12]
        if not tokens:
            return {"query": query, "claims": [], "neighbours": []}
        match = " OR ".join(f'"{token}"' for token in tokens)
        # Ranking every match with bm25 costs more than the 50ms
        # budget once thousands of claims match. Fetch a bounded
        # candidate set from FTS, then score token overlap locally.
        candidate_limit = min(max(int(limit) * 20, 200), 500)
        id_rows = self._conn.execute(
            "SELECT rowid FROM claim_fts WHERE claim_fts MATCH ? "
            "LIMIT ?", (match, candidate_limit)).fetchall()
        lowered = [token.lower() for token in tokens]
        scored = []
        candidate_ids = [row[0] for row in id_rows]
        by_id = {}
        if candidate_ids:
            marks = ", ".join("?" * len(candidate_ids))
            for row in self._conn.execute(
                    f"SELECT * FROM claim WHERE id IN ({marks})",
                    candidate_ids).fetchall():
                by_id[row["id"]] = self._claim_dict(row)
        for claim_id in candidate_ids:
            entry = by_id.get(claim_id)
            if entry is None:
                continue
            if reviewed_only and not entry["reviewed"]:
                continue
            haystack = (entry["text"] + " " + entry["kind"] + " "
                        + str(entry.get("section") or "")).lower()
            hits = sum(1 for token in lowered if token in haystack)
            entry["rank"] = -hits
            scored.append((hits, entry))
        scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
        claims = [entry for _hits, entry in scored[:int(limit)]]
        found_ids = {entry["id"] for entry in claims}
        neighbours = []
        seen = set(found_ids)
        for entry in claims:
            edges = self._conn.execute(
                "SELECT * FROM claim_edge WHERE from_claim_id = ? "
                "OR to_claim_id = ?", (entry["id"], entry["id"])
            ).fetchall()
            for edge in edges:
                other_id = (edge["to_claim_id"]
                            if edge["from_claim_id"] == entry["id"]
                            else edge["from_claim_id"])
                if other_id in seen:
                    continue
                other = self.get_claim(other_id)
                if other is None:
                    continue
                if reviewed_only and not other["reviewed"]:
                    continue
                seen.add(other_id)
                other["via_claim_id"] = entry["id"]
                other["relation"] = edge["relation"]
                neighbours.append(other)
        return {"query": query, "claims": claims,
                "neighbours": neighbours}

    def upsert_requirement(self, job_id, text, kind="requirement",
                           source_text=None):
        text = re.sub(r"\s+", " ", str(text or "")).strip()
        if not text:
            raise ValueError("requirement text is empty")
        if self.get_job(job_id) is None:
            raise KeyError(f"no job with id {job_id}")
        digest = self._claim_hash(text)
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM requirement WHERE job_id = ? "
                "AND normalized_hash = ?",
                (int(job_id), digest)).fetchone()
            if existing is not None:
                return dict(existing), False
            cur = self._conn.execute(
                "INSERT INTO requirement(job_id, text, kind, "
                "normalized_hash, source_text, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (int(job_id), text, str(kind or "requirement"),
                 digest, source_text, _now()))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM requirement WHERE id = ?",
                (cur.lastrowid,)).fetchone()
            return dict(row), True

    def link_requirement_evidence(self, requirement_id, claim_id,
                                  strength=None, note=None) -> dict:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO requirement_evidence("
                "requirement_id, claim_id, strength, note, "
                "created_at) VALUES (?, ?, ?, ?, ?)",
                (int(requirement_id), int(claim_id), strength, note,
                 _now()))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM requirement_evidence WHERE "
                "requirement_id = ? AND claim_id = ?",
                (int(requirement_id), int(claim_id))).fetchone()
        return dict(row)

    def list_requirements(self, job_id) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM requirement WHERE job_id = ? ORDER BY id",
            (int(job_id),)).fetchall()
        out = []
        for row in rows:
            entry = dict(row)
            evidence = self._conn.execute(
                "SELECT e.*, c.text AS claim_text, c.kind AS "
                "claim_kind, c.reviewed AS claim_reviewed "
                "FROM requirement_evidence e JOIN claim c "
                "ON c.id = e.claim_id WHERE e.requirement_id = ? "
                "ORDER BY e.id", (entry["id"],)).fetchall()
            entry["evidence"] = [
                {**dict(item),
                 "claim_reviewed": bool(item["claim_reviewed"])}
                for item in evidence]
            out.append(entry)
        return out

    def list_all_requirements(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM requirement ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def list_requirement_evidence(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM requirement_evidence ORDER BY id"
        ).fetchall()
        return [dict(row) for row in rows]

    def ledger_counts(self) -> dict:
        def count(sql):
            return int(self._conn.execute(sql).fetchone()[0])
        return {
            "sources": count("SELECT COUNT(*) FROM profile_source"),
            "claims": count("SELECT COUNT(*) FROM claim"),
            "reviewed_claims": count(
                "SELECT COUNT(*) FROM claim WHERE reviewed = 1"),
            "unreviewed_claims": count(
                "SELECT COUNT(*) FROM claim WHERE reviewed = 0"),
            "claim_edges": count("SELECT COUNT(*) FROM claim_edge"),
            "requirements": count(
                "SELECT COUNT(*) FROM requirement"),
            "requirement_evidence": count(
                "SELECT COUNT(*) FROM requirement_evidence"),
        }

    def save_fit_breakdown(self, job_id, breakdown: dict) -> None:
        """Persist fit v2 surfacing. Record-only: fit_score and the
        fit bar are never touched here."""
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET fit_breakdown = ?, "
                "fit_model_version = ? WHERE id = ?",
                (json.dumps(breakdown or {}),
                 (breakdown or {}).get("fit_model_version"),
                 int(job_id)))
            self._conn.commit()

    # -- artifacts (Phase 2) -------------------------------------------
    @staticmethod
    def _artifact_dict(row) -> dict:
        entry = dict(row)
        entry["input_claim_ids"] = _json_value(
            entry.get("input_claim_ids"), [])
        entry["coverage"] = _json_value(
            entry.pop("coverage_json", None), {})
        entry["writing"] = _json_value(
            entry.pop("writing_json", None), {})
        entry["draft_only"] = bool(entry.get("draft_only"))
        return entry

    def save_artifact(self, artifact: dict) -> dict:
        """Store one artifact version. Version is max plus one
        per packet and kind unless an explicit version rides
        along (import). Six kinds only; anything else, X DM
        included, is refused."""
        data = dict(artifact or {})
        kind = str(data.get("kind") or "")
        if kind not in ARTIFACT_KINDS:
            raise ValueError(
                f"unknown artifact kind: {kind or 'missing'}. "
                "Six kinds only, no X DM.")
        status = str(data.get("status") or "ready")
        if status not in ARTIFACT_STATUSES:
            raise ValueError(f"unknown artifact status: {status!r}")
        if data.get("packet_id") is None \
                or data.get("job_id") is None:
            raise ValueError("artifact needs job_id and packet_id")
        content_text = str(data.get("content_text") or "")
        sha256 = data.get("sha256") or (
            hashlib.sha256(content_text.encode("utf-8")).hexdigest()
            if content_text else None)
        now = _now()
        with self._lock:
            version = data.get("version")
            if version is None:
                row = self._conn.execute(
                    "SELECT COALESCE(MAX(version), 0) FROM artifact "
                    "WHERE packet_id = ? AND kind = ?",
                    (data["packet_id"], kind)).fetchone()
                version = int(row[0]) + 1
            cur = self._conn.execute(
                "INSERT INTO artifact(job_id, packet_id, kind, "
                "version, status, content_text, filename, format, "
                "sha256, master_sha256, source_ref, model_or_rules, "
                "input_claim_ids, coverage_json, writing_json, "
                "draft_only, failure_class, failure_reason, "
                "created_at, updated_at) VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "?, ?, ?, ?)",
                (data["job_id"], data["packet_id"], kind,
                 int(version), status, content_text,
                 data.get("filename"), data.get("format"), sha256,
                 data.get("master_sha256"), data.get("source_ref"),
                 str(data.get("model_or_rules")
                     or "rules_only_no_model_v1"),
                 json.dumps(list(data.get("input_claim_ids")
                                 or [])),
                 json.dumps(data.get("coverage") or {}),
                 json.dumps(data.get("writing") or {}),
                 1 if data.get("draft_only") else 0,
                 data.get("failure_class"),
                 data.get("failure_reason"), now, now))
            self._conn.commit()
            artifact_id = int(cur.lastrowid)
        return self.get_artifact(artifact_id)

    def get_artifact(self, artifact_id: int):
        row = self._conn.execute(
            "SELECT * FROM artifact WHERE id = ?",
            (artifact_id,)).fetchone()
        return self._artifact_dict(row) if row else None

    def list_artifacts(self, packet_id=None, job_id=None,
                       latest_only=False) -> list[dict]:
        clauses, params = [], []
        if packet_id is not None:
            clauses.append("packet_id = ?")
            params.append(packet_id)
        if job_id is not None:
            clauses.append("job_id = ?")
            params.append(job_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._conn.execute(
            f"SELECT * FROM artifact {where} "
            "ORDER BY packet_id, kind, version", params).fetchall()
        out = [self._artifact_dict(row) for row in rows]
        # Kind order, not alphabetical, for display parity.
        order = {kind: index for index, kind
                 in enumerate(ARTIFACT_KINDS)}
        out.sort(key=lambda row: (row["packet_id"],
                                  order.get(row["kind"], 99),
                                  row["version"]))
        if latest_only:
            latest = {}
            for row in out:
                latest[(row["packet_id"], row["kind"])] = row
            out = sorted(
                latest.values(),
                key=lambda row: (row["packet_id"],
                                 order.get(row["kind"], 99)))
        return out

    def record_artifact_failure(self, job_id, packet_id, kind,
                                failure_class="permanent",
                                reason="") -> dict:
        """A generation failure is a row, never a ready artifact.
        A retry takes the next version."""
        if failure_class not in ("transient", "permanent"):
            failure_class = "permanent"
        return self.save_artifact({
            "job_id": job_id, "packet_id": packet_id,
            "kind": kind, "status": "failed", "content_text": "",
            "model_or_rules": "rules_only_no_model_v1",
            "failure_class": failure_class,
            "failure_reason": str(reason or "")})

    def migrate_packet_artifacts(self) -> dict:
        """Packet files and cover letters become artifacts by
        reference, hash lineage kept. Idempotent: a kind that
        already holds any version is left alone. Migrated rows
        do not arm the checklist extension; first explicit
        generation does."""
        created = 0
        skipped = 0
        tables = {row[0] for row in self._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "packets" not in tables or "artifact" not in tables:
            return {"created": 0, "skipped": 0}
        for packet in self.list_packets():
            existing = {row["kind"] for row in self.list_artifacts(
                packet_id=packet["id"])}
            coverage = {
                "matched": list(packet.get("keywords_matched")
                                or []),
                "missing": list(packet.get("keywords_missing")
                                or []),
                "injected": [],
                "note": "coverage carried from the packet record",
            }
            packet_file = packet.get("packet_file") or {}
            if "tailored_resume_pdf" not in existing \
                    and packet_file.get("sha256") \
                    and str(packet_file.get("format")
                            or "").lower() == "pdf":
                self.save_artifact({
                    "job_id": packet["job_id"],
                    "packet_id": packet["id"],
                    "kind": "tailored_resume_pdf",
                    "status": "ready",
                    "content_text":
                        packet.get("tailored_resume") or "",
                    "filename": packet_file.get("filename"),
                    "format": "pdf",
                    "sha256": packet_file["sha256"],
                    "master_sha256":
                        packet_file.get("master_sha256"),
                    "source_ref": f"packet_files:{packet['id']}",
                    "model_or_rules": "migrated_by_reference",
                    "input_claim_ids": [],
                    "coverage": coverage,
                    "writing": {
                        "humanizer_plus_unslop": "ran_on_packet",
                        "migrated_by_reference": True}})
                created += 1
            else:
                skipped += 1
            if "cover_letter" not in existing \
                    and str(packet.get("cover_letter")
                            or "").strip():
                self.save_artifact({
                    "job_id": packet["job_id"],
                    "packet_id": packet["id"],
                    "kind": "cover_letter",
                    "status": "ready",
                    "content_text": packet["cover_letter"],
                    "filename": "cover-letter.txt",
                    "format": "txt",
                    "source_ref": f"packets:{packet['id']}",
                    "model_or_rules": "migrated_by_reference",
                    "input_claim_ids": [],
                    "coverage": coverage,
                    "writing": {
                        "humanizer_plus_unslop": "ran_on_packet",
                        "migrated_by_reference": True}})
                created += 1
            else:
                skipped += 1
        return {"created": created, "skipped": skipped}

    # -- export / import -----------------------------------------------
    def export_bundle(self) -> dict:
        """Full portable bundle as a dict. Secret-looking keys stripped."""
        bundle = {
            "bundle_version": 1,
            "schema_version": SCHEMA_VERSION,
            "exported_at": _now(),
            "settings": self.all_settings(),
            "jobs": self.list_jobs(),
            "packets": self.list_packets(),
            "referrals": self.list_referrals(),
            "events": list(reversed(self.list_events(limit=1_000_000))),
            "scan_runs": list(reversed(self.list_scan_runs(limit=1_000_000))),
            "checklist_results": self.list_checklist_results(),
            "screening_answers": self.list_screening_answers(),
            "salary_benchmark": self.get_salary_benchmark(),
            "cursors": self.all_cursors(),
            "submission_evidence": self.list_submission_evidence(),
            "evidence_manifest": self.evidence_manifest(),
            "notification_outbox": self.list_notifications(),
            "dispatch_tasks": self.list_dispatch(),
            "gate_events": self.list_gate_events(limit=1_000_000),
            "profile_sources": self.list_profile_sources(),
            "claims": self.list_claims(limit=1_000_000),
            "claim_edges": self.list_claim_edges(),
            "requirements": self.list_all_requirements(),
            "requirement_evidence": self.list_requirement_evidence(),
            "artifacts": self.list_artifacts(),
            "master_files": [
                {**{k: v for k, v in meta.items() if k != "data"},
                 "content_base64": base64.b64encode(
                     meta["data"]).decode()}
                for meta in self.list_master_files(
                    include_content=True).values() if meta],
            "packet_files": [
                {**{k: v for k, v in row.items() if k != "data"},
                 "content_base64": base64.b64encode(
                     row["data"]).decode() if row.get("data")
                 else None}
                for row in (self.get_packet_file(
                    packet["id"], include_content=True)
                    for packet in self.list_packets()) if row],
        }
        return strip_secrets(bundle)

    def export_json(self, path: str | Path) -> Path:
        target = Path(path).expanduser()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(self.export_bundle(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return target

    def import_json(self, path: str | Path, replace: bool = False) -> dict:
        """Import a bundle written by export_json. Returns row counts.

        Default is merge/upsert by id (and canonical URL for jobs).
        ``replace=True`` clears the data tables first. Secret-looking
        keys are stripped on the way in too.
        """
        bundle = strip_secrets(
            json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
        )
        counts: dict[str, int] = {}
        with self._lock:
            if replace and self.list_submission_evidence():
                raise ValueError(
                    "replace import refused: submission evidence is "
                    "immutable and cannot be deleted. Import without "
                    "replace to merge.")
            if replace:
                for table in ("artifact", "checklist_results",
                              "screening_answers", "packets",
                              "referrals", "events", "scan_runs",
                              "gate_events", "requirement_evidence",
                              "requirement", "claim_edge", "claim",
                              "profile_source",
                              "dispatch_tasks", "salary_benchmark",
                              "cursors", "settings"):
                    self._conn.execute(f"DELETE FROM {table}")
                # Evidence is immutable, so a replace import cannot
                # delete it. It stays, keyed to its job, and the
                # restore below skips jobs that already hold evidence.
                for table in ("jobs",):
                    self._conn.execute(f"DELETE FROM {table}")
                self._conn.commit()
            for key, value in (bundle.get("settings") or {}).items():
                if key == "allow_text_fallback":
                    # Consent travels as a record, never as ON: the
                    # user turns it on again on the new machine.
                    value = False
                if key == "automatic_applications" and isinstance(
                        value, dict):
                    # The preset travels; the ON state does not.
                    # Nobody enables automatic applications for the
                    # user, not even an import of their own bundle.
                    value = {**value, "enabled": False,
                             "enabled_at": None, "enabled_by": None}
                self.set_setting(key, value)
            counts["settings"] = len(bundle.get("settings") or {})

            job_id_map: dict[Any, int] = {}
            for job in bundle.get("jobs") or []:
                old_id = job.get("id")
                payload = {k: v for k, v in job.items()
                           if k not in ("id", "created_at", "updated_at",
                                        "whitelist_keyword", "blacklist_keyword",
                                        "badge_evidence")}
                # Import is the user's own data coming back, so an
                # approved role keeps its approval; record the decider
                # as stored, defaulting an approved row to the user.
                if payload.get("status") == "approved" and not payload.get("decided_by"):
                    payload["decided_by"] = "user"
                result = self.save_job(payload)
                if old_id is not None:
                    job_id_map[old_id] = int(result)
                    # A merged row may have kept an older settled status;
                    # restore the bundle's status when it was approved.
                    if payload.get("status") == "approved":
                        current = self.get_job(int(result))
                        if current and current["status"] not in (
                                "approved", "discarded"):
                            self.set_job_status(int(result), "approved", decided_by="user")
                    if payload.get("status") == "discarded":
                        current = self.get_job(int(result))
                        if current and current["status"] != "discarded":
                            self.discard_job(
                                int(result),
                                payload.get("discard_reason")
                                or "needs handoff")
            counts["jobs"] = len(bundle.get("jobs") or [])

            packet_id_map: dict[Any, int] = {}
            for packet in bundle.get("packets") or []:
                old_id = packet.get("id")
                payload = {k: v for k, v in packet.items()
                           if k not in ("id", "created_at", "updated_at", "diff_proof")}
                if payload.get("job_id") in job_id_map:
                    payload["job_id"] = job_id_map[payload["job_id"]]
                if payload.get("status") == "approved" and not payload.get("decided_by"):
                    payload["decided_by"] = "user"
                new_id = self.save_packet(payload)
                if old_id is not None:
                    packet_id_map[old_id] = new_id
            counts["packets"] = len(bundle.get("packets") or [])

            restored = 0
            for meta in bundle.get("master_files") or []:
                content = meta.get("content_base64")
                if not content:
                    continue
                self.set_master_file(
                    meta, base64.b64decode(content))
                restored += 1
            counts["master_files"] = restored

            restored = 0
            for row in bundle.get("packet_files") or []:
                packet_id = packet_id_map.get(row.get("packet_id"),
                                              row.get("packet_id"))
                if packet_id is None \
                        or self.get_packet(packet_id) is None:
                    continue
                job_id = job_id_map.get(row.get("job_id"),
                                        row.get("job_id"))
                content = row.get("content_base64")
                self.save_packet_file(
                    packet_id, job_id, row,
                    base64.b64decode(content) if content else None)
                restored += 1
            counts["packet_files"] = restored

            for referral in bundle.get("referrals") or []:
                payload = {k: v for k, v in referral.items()
                           if k not in ("id", "created_at", "updated_at")}
                if payload.get("job_id") in job_id_map:
                    payload["job_id"] = job_id_map[payload["job_id"]]
                self.add_referral(payload)
            counts["referrals"] = len(bundle.get("referrals") or [])

            for event in bundle.get("events") or []:
                job_id = job_id_map.get(event.get("job_id"), event.get("job_id"))
                if job_id is not None and self.get_job(job_id) is None:
                    job_id = None
                self.add_event(event.get("type", "imported"),
                               event.get("message", ""), job_id=job_id,
                               metadata=event.get("metadata") or {})
            counts["events"] = len(bundle.get("events") or [])

            restored = 0
            for entry in bundle.get("gate_events") or []:
                job_id = job_id_map.get(entry.get("job_id"),
                                        entry.get("job_id"))
                if job_id is None or self.get_job(job_id) is None:
                    continue
                self.record_gate_event(
                    job_id, entry.get("verdict") or "shown",
                    entry.get("rule_codes") or [],
                    entry.get("evidence") or [],
                    source=entry.get("source") or "import")
                restored += 1
            counts["gate_events"] = restored

            for run in bundle.get("scan_runs") or []:
                payload = {k: v for k, v in run.items()
                           if k not in ("id", "created_at")}
                self.add_scan_run(payload)
            counts["scan_runs"] = len(bundle.get("scan_runs") or [])

            for result in bundle.get("checklist_results") or []:
                packet_id = packet_id_map.get(result.get("packet_id"),
                                              result.get("packet_id"))
                if packet_id is not None and self.get_packet(packet_id) is not None:
                    self.save_checklist_result(packet_id, result.get("items") or [])
            counts["checklist_results"] = len(bundle.get("checklist_results") or [])

            for answer in bundle.get("screening_answers") or []:
                payload = {k: v for k, v in answer.items()
                           if k not in ("id", "created_at", "updated_at")}
                if payload.get("job_id") in job_id_map:
                    payload["job_id"] = job_id_map[payload["job_id"]]
                if payload.get("packet_id") in packet_id_map:
                    payload["packet_id"] = packet_id_map[payload["packet_id"]]
                self.save_screening_answer(payload)
            counts["screening_answers"] = len(bundle.get("screening_answers") or [])

            for row in bundle.get("salary_benchmark") or []:
                self.set_salary_benchmark(
                    row["region"], row["level"], row["currency"], row["period"],
                    row["floor"], row["target"], row["stretch"],
                )
            counts["salary_benchmark"] = len(bundle.get("salary_benchmark") or [])

            for name, value in (bundle.get("cursors") or {}).items():
                self.set_cursor(name, value)
            counts["cursors"] = len(bundle.get("cursors") or {})

            restored = 0
            for record in bundle.get("submission_evidence") or []:
                job_id = job_id_map.get(record.get("job_id"),
                                        record.get("job_id"))
                if job_id is None or self.get_job(job_id) is None:
                    continue
                if self.get_submission_evidence(job_id) is not None:
                    continue
                payload = {k: v for k, v in record.items()
                           if k not in ("id", "job_id", "recorded_at",
                                        "content_hash", "completeness",
                                        "missing_fields")}
                if payload.get("packet_id") in packet_id_map:
                    payload["packet_id"] = packet_id_map[
                        payload["packet_id"]]
                # Imported evidence is history. It never alerts,
                # whatever source the bundle recorded.
                self.record_submission_evidence(
                    job_id, payload, allow_incomplete=True,
                    notification_suppressed_reason=(
                        "imported evidence; historical, never alerted"))
                restored += 1
            counts["submission_evidence"] = restored

            restored = 0
            for note in bundle.get("notification_outbox") or []:
                job_id = job_id_map.get(note.get("job_id"),
                                        note.get("job_id"))
                if job_id is None or self.get_job(job_id) is None:
                    continue
                evidence = self.get_submission_evidence(job_id)
                if evidence is None:
                    continue
                row = self.get_notification_for_evidence(evidence["id"])
                if row is None:
                    continue
                status = note.get("status")
                if status == "pending":
                    # An alert still pending in the bundle is history
                    # here. Suppress it rather than alerting late.
                    status = "suppressed"
                    note = {**note, "suppressed_reason": (
                        "imported pending alert; historical, "
                        "never alerted")}
                if status in NOTIFICATION_STATUSES:
                    with self._lock:
                        self._conn.execute(
                            "UPDATE notification_outbox SET "
                            "status = ?, sent_at = ?, attempts = ?, "
                            "last_error = ?, suppressed_reason = ? "
                            "WHERE id = ?",
                            (status, note.get("sent_at"),
                             int(note.get("attempts") or 0),
                             note.get("last_error"),
                             note.get("suppressed_reason")
                             or row.get("suppressed_reason"),
                             row["id"]))
                        self._conn.commit()
                    restored += 1
            counts["notification_outbox"] = restored

            restored = 0
            for task in bundle.get("dispatch_tasks") or []:
                job_id = job_id_map.get(task.get("job_id"),
                                        task.get("job_id"))
                if job_id is None or self.get_job(job_id) is None:
                    continue
                if self.get_dispatch(job_id) is not None:
                    continue
                packet_id = packet_id_map.get(task.get("packet_id"),
                                              task.get("packet_id"))
                self.create_dispatch(
                    job_id, packet_id=packet_id,
                    site=task.get("site"),
                    kind=task.get("kind") or "application")
                status = task.get("status") or "queued"
                if status in DISPATCH_STATUSES and status != "queued":
                    self.update_dispatch(
                        job_id, status,
                        wait_reason=task.get("wait_reason"),
                        eta_at=task.get("eta_at"),
                        result=task.get("result") or {})
                restored += 1
            counts["dispatch_tasks"] = restored

            # Proof ledger restore: sources, claims, edges,
            # requirements and evidence, ids remapped. Reviewed
            # flags travel with the claims; nothing becomes
            # reviewed by being imported.
            source_id_map: dict[Any, int] = {}
            restored = 0
            for source in bundle.get("profile_sources") or []:
                if not source.get("content_hash"):
                    continue
                row, _created = self.upsert_profile_source(
                    source.get("kind") or "manual",
                    source.get("label") or "Imported source",
                    filename=source.get("filename"),
                    content_hash=source["content_hash"],
                    location=source.get("location"),
                    location_status=source.get("location_status")
                    or "not_stated",
                    metadata=source.get("metadata") or {})
                if source.get("id") is not None:
                    source_id_map[source["id"]] = row["id"]
                restored += 1
            counts["profile_sources"] = restored

            claim_id_map: dict[Any, int] = {}
            restored = 0
            for claim in bundle.get("claims") or []:
                source_id = source_id_map.get(
                    claim.get("source_id"), claim.get("source_id"))
                if source_id is None or self.get_profile_source(
                        source_id) is None:
                    continue
                row, _created = self.upsert_claim(
                    source_id, kind=claim.get("kind") or "other",
                    text=claim.get("text") or "",
                    section=claim.get("section"),
                    detail=claim.get("detail") or {},
                    confidence=claim.get("confidence"),
                    reviewed=bool(claim.get("reviewed")))
                if claim.get("id") is not None:
                    claim_id_map[claim["id"]] = row["id"]
                restored += 1
            counts["claims"] = restored

            restored = 0
            for edge in bundle.get("claim_edges") or []:
                from_id = claim_id_map.get(edge.get("from_claim_id"))
                to_id = claim_id_map.get(edge.get("to_claim_id"))
                if from_id is None or to_id is None:
                    continue
                self.link_claims(from_id, to_id,
                                 edge.get("relation") or "supports")
                restored += 1
            counts["claim_edges"] = restored

            requirement_id_map: dict[Any, int] = {}
            restored = 0
            for req in bundle.get("requirements") or []:
                job_id = job_id_map.get(req.get("job_id"),
                                        req.get("job_id"))
                if job_id is None or self.get_job(job_id) is None:
                    continue
                row, _created = self.upsert_requirement(
                    job_id, req.get("text") or "",
                    kind=req.get("kind") or "requirement",
                    source_text=req.get("source_text"))
                if req.get("id") is not None:
                    requirement_id_map[req["id"]] = row["id"]
                restored += 1
            counts["requirements"] = restored

            restored = 0
            for item in bundle.get("requirement_evidence") or []:
                req_id = requirement_id_map.get(
                    item.get("requirement_id"))
                claim_id = claim_id_map.get(item.get("claim_id"))
                if req_id is None or claim_id is None:
                    continue
                self.link_requirement_evidence(
                    req_id, claim_id,
                    strength=item.get("strength"),
                    note=item.get("note"))
                restored += 1
            counts["requirement_evidence"] = restored

            # Artifacts restore with versions and hash lineage;
            # claim citations remap to the imported claim ids.
            restored = 0
            for row in bundle.get("artifacts") or []:
                job_id = job_id_map.get(row.get("job_id"),
                                        row.get("job_id"))
                packet_id = packet_id_map.get(
                    row.get("packet_id"), row.get("packet_id"))
                if job_id is None or packet_id is None \
                        or self.get_job(job_id) is None \
                        or self.get_packet(packet_id) is None:
                    continue
                if row.get("kind") not in ARTIFACT_KINDS:
                    continue
                existing = {(item["kind"], item["version"])
                            for item in self.list_artifacts(
                                packet_id=packet_id)}
                if (row.get("kind"), row.get("version")) in existing:
                    continue
                payload = {k: v for k, v in row.items()
                           if k not in ("id", "created_at",
                                        "updated_at", "label")}
                payload["job_id"] = job_id
                payload["packet_id"] = packet_id
                payload["input_claim_ids"] = [
                    claim_id_map.get(claim_id, claim_id)
                    for claim_id in row.get("input_claim_ids")
                    or []]
                self.save_artifact(payload)
                restored += 1
            counts["artifacts"] = restored
        return counts
