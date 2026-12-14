-- Final schema snapshot. The canonical definition lives in
-- jaw_state/store.py as versioned migrations; this file is for reading.
-- Regenerate after a migration change; do not edit by hand.
-- Schema version 14 (proof ledger, artifacts, closed-role
-- detection, immutable transition log).

CREATE TRIGGER submission_evidence_no_delete
BEFORE DELETE ON submission_evidence
BEGIN SELECT RAISE(ABORT, 'submission evidence is immutable'); END;

CREATE TRIGGER submission_evidence_no_update
BEFORE UPDATE ON submission_evidence
BEGIN SELECT RAISE(ABORT, 'submission evidence is immutable'); END;

CREATE TRIGGER transition_log_no_delete
BEFORE DELETE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition log is immutable'); END;

CREATE TRIGGER transition_log_no_update
BEFORE UPDATE ON transition_log
BEGIN SELECT RAISE(ABORT, 'transition log is immutable'); END;

CREATE TABLE artifact (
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

CREATE TABLE checklist_results (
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

CREATE TABLE claim (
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

CREATE TABLE claim_edge (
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

CREATE VIRTUAL TABLE claim_fts USING fts5(
    text, kind, section, content='claim', content_rowid='id');

CREATE TABLE cursors (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE "dispatch_tasks" (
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

CREATE TABLE events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    message TEXT NOT NULL,
    job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE gate_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    verdict TEXT NOT NULL,
    rule_codes TEXT NOT NULL DEFAULT '[]',
    evidence TEXT NOT NULL DEFAULT '[]',
    source TEXT NOT NULL DEFAULT 'classify',
    created_at TEXT NOT NULL
);

CREATE TABLE jobs (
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
, connections TEXT, cover_letter_mode TEXT, resume_variant TEXT, resume_upload TEXT, resume_form_filled TEXT, latest_word TEXT, latest_word_date TEXT, contact_name TEXT, contact_email TEXT, shade TEXT, priority TEXT, flag TEXT, discard_reason TEXT, discard_source TEXT, discarded_at TEXT, fit_reasons TEXT NOT NULL DEFAULT '[]', eligibility_evidence TEXT NOT NULL DEFAULT '{}', fit_breakdown TEXT NOT NULL DEFAULT '{}', fit_model_version TEXT, closed_at TEXT, missed_sweeps INTEGER NOT NULL DEFAULT 0, cities TEXT NOT NULL DEFAULT '[]', closed_evidence TEXT);

CREATE TABLE master_files (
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

CREATE TABLE notification_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id INTEGER NOT NULL UNIQUE
        REFERENCES submission_evidence(id) ON DELETE RESTRICT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','sent','suppressed','failed')),
    channel TEXT NOT NULL DEFAULT 'agent_chat'
        CHECK (channel IN ('agent_chat','webhook')),
    payload TEXT NOT NULL DEFAULT '{}',
    suppressed_reason TEXT,
    deferred_until TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT
);

CREATE TABLE packet_files (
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

CREATE TABLE packets (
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

CREATE TABLE profile_source (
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

CREATE TABLE referrals (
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

CREATE TABLE requirement (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'requirement',
    normalized_hash TEXT NOT NULL,
    source_text TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (job_id, normalized_hash)
);

CREATE TABLE requirement_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    requirement_id INTEGER NOT NULL
        REFERENCES requirement(id) ON DELETE CASCADE,
    claim_id INTEGER NOT NULL REFERENCES claim(id) ON DELETE CASCADE,
    strength REAL,
    note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (requirement_id, claim_id)
);

CREATE TABLE salary_benchmark (
    region TEXT NOT NULL,
    level TEXT NOT NULL,
    currency TEXT NOT NULL,
    period TEXT NOT NULL,
    floor REAL NOT NULL,
    target REAL NOT NULL,
    stretch REAL NOT NULL,
    PRIMARY KEY (region, level)
);

CREATE TABLE scan_runs (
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

CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);

CREATE TABLE screening_answers (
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

CREATE TABLE self_improve_outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '{}',
    reversible INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE submission_evidence (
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
, cv_file_sha256 TEXT, cv_file_size_bytes INTEGER, cv_file_page_count INTEGER, cv_file_format TEXT, cv_filename TEXT, cv_master_sha256 TEXT, cv_design_proof TEXT);

CREATE TABLE transition_log (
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

CREATE INDEX idx_artifact_job
    ON artifact(job_id, id);

CREATE INDEX idx_artifact_packet
    ON artifact(packet_id, kind, version);

CREATE INDEX idx_checklist_packet ON checklist_results(packet_id, id);

CREATE INDEX idx_claim_edge_from
    ON claim_edge(from_claim_id);

CREATE INDEX idx_claim_edge_to
    ON claim_edge(to_claim_id);

CREATE INDEX idx_claim_reviewed ON claim(reviewed, id);

CREATE INDEX idx_claim_source ON claim(source_id, id);

CREATE INDEX idx_dispatch_status_site
    ON dispatch_tasks(status, site);

CREATE INDEX idx_events_job ON events(job_id, id);

CREATE INDEX idx_evidence_job ON submission_evidence(job_id);

CREATE INDEX idx_gate_events_job
    ON gate_events(job_id, id);

CREATE INDEX idx_jobs_company_title ON jobs(lower(company), lower(title));

CREATE INDEX idx_jobs_status_ring ON jobs(status, ring);

CREATE INDEX idx_notifications_job
    ON notification_outbox(job_id);

CREATE INDEX idx_notifications_status
    ON notification_outbox(status, id);

CREATE INDEX idx_packet_files_job ON packet_files(job_id);

CREATE INDEX idx_packets_job ON packets(job_id, status);

CREATE INDEX idx_referrals_job ON referrals(job_id);

CREATE INDEX idx_req_evidence_claim
    ON requirement_evidence(claim_id);

CREATE INDEX idx_req_evidence_req
    ON requirement_evidence(requirement_id);

CREATE INDEX idx_requirement_job
    ON requirement(job_id, id);

CREATE INDEX idx_self_improve_outcomes_id
    ON self_improve_outcomes(id);

CREATE INDEX idx_transition_entity
    ON transition_log(entity, entity_id, id);

CREATE INDEX idx_transition_job
    ON transition_log(job_id, id);
