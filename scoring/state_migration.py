"""Optional state migration for scoring fields (integrator wires it).

The scoring package works on plain job dicts and needs no schema
change. If the integrator wants the results persisted on the
``jobs`` table, this module provides the column set as data plus an
idempotent apply function. It does not import or edit the state
store; wire it into the store's migration list as the next version,
or call ``apply_scoring_migration(conn)`` once at startup.

JSON columns store the structured values exactly as
``evaluate_opportunity`` returns them.
"""

from __future__ import annotations

import sqlite3

MIGRATION_VERSION = 3  # next after the store's current version 2

# column name -> SQLite type/default
SCORING_COLUMNS = {
    "employer_posted_at": "TEXT",
    "discovered_at": "TEXT",
    "date_confidence": "TEXT",
    "ghost_risk_score": "REAL",
    "ghost_risk_band": "TEXT",
    "source_channel": "TEXT",
    "channel_weight": "REAL",
    "route_realism_score": "REAL",
    "proof_fit_score": "REAL",
    "text_similarity_score": "REAL",
    "pay_min_annual": "REAL",
    "pay_max_annual": "REAL",
    "pay_currency": "TEXT",
    "pay_period": "TEXT",
    "pay_integrity_flags": "TEXT NOT NULL DEFAULT '[]'",
    "quality_gate_status": "TEXT",
    "rejection_reasons": "TEXT NOT NULL DEFAULT '[]'",
    "applicability_decision": "TEXT",
    "fit_breakdown": "TEXT NOT NULL DEFAULT '{}'",
    "seniority_level": "TEXT",
    "verification_status": "TEXT",
    "ambiguity_flags": "TEXT NOT NULL DEFAULT '[]'",
    "provenance": "TEXT NOT NULL DEFAULT '{}'",
    "evidence": "TEXT NOT NULL DEFAULT '[]'",
}

MIGRATION_SQL = "\n".join(
    f"ALTER TABLE jobs ADD COLUMN {name} {decl};"
    for name, decl in SCORING_COLUMNS.items())


def apply_scoring_migration(conn: sqlite3.Connection) -> list:
    """Add any missing scoring columns to ``jobs``; return added names.

    Idempotent: existing columns are left untouched, so calling it on
    every start is safe. Raises if there is no ``jobs`` table.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
    if not existing:
        raise ValueError("no jobs table; run the state store init first")
    added = []
    for name, decl in SCORING_COLUMNS.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {decl}")
            added.append(name)
    conn.commit()
    return added
