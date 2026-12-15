"""Canonical model, taxonomy, volume/outcomes, migration tests."""

import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scoring import (SCORING_COLUMNS, apply_scoring_migration,
                     classify_role_family, dedupe_key,
                     normalize_opportunity, outcome_summary,
                     parse_seniority, select_by_fit, seniority_gap,
                     verification_status)


class OpportunityTests(unittest.TestCase):
    def test_aliases_map_to_canonical(self):
        job = normalize_opportunity({
            "role": "Data Analyst", "company_name": "Acme",
            "url": "https://example.com/jobs/1?utm_source=x",
            "description": "Analyse data.", "posted_at": "2026-12-10",
            "first_seen": "2026-12-11", "salary": "$90k",
            "custom_field": 7})
        self.assertEqual(job["title"], "Data Analyst")
        self.assertEqual(job["company"], "Acme")
        self.assertEqual(job["employer_posted_at"], "2026-12-10T00:00:00Z")
        self.assertEqual(job["discovered_at"], "2026-12-11T00:00:00Z")
        self.assertEqual(job["pay_text"], "$90k")
        self.assertEqual(job["extra"]["custom_field"], 7)
        self.assertNotIn("utm_source", job["canonical_url"])

    def test_conflict_is_ambiguity_never_verified(self):
        job = normalize_opportunity({
            "title": "Engineer", "role": "Designer", "company": "Acme",
            "job_url": "https://example.com/1",
            "evidence": ["posting snapshot"]})
        self.assertEqual(job["title"], "Engineer")
        self.assertEqual(job["ambiguity_flags"][0]["field"], "title")
        self.assertEqual(job["verification_status"], "needs_review")
        self.assertEqual(verification_status(job), "needs_review")

    def test_verified_needs_evidence(self):
        base = {"title": "Engineer", "company": "Acme",
                "job_url": "https://example.com/1"}
        self.assertEqual(normalize_opportunity(base)["verification_status"],
                         "unverified")
        base["evidence"] = ["employer page snapshot"]
        self.assertEqual(normalize_opportunity(base)["verification_status"],
                         "verified")

    def test_input_not_mutated_and_dedupe_key(self):
        raw = {"role": "Engineer", "company_name": "Acme"}
        normalize_opportunity(raw)
        self.assertEqual(raw, {"role": "Engineer", "company_name": "Acme"})
        a = normalize_opportunity({"company": "Acme", "title": "Engineer"})
        b = normalize_opportunity({"company": "acme", "title": "engineer"})
        self.assertEqual(dedupe_key(a), dedupe_key(b))


class TaxonomyTests(unittest.TestCase):
    def test_family_classification_and_custom_taxonomy(self):
        self.assertEqual(classify_role_family("Senior Data Scientist")
                         ["family"], "data")
        self.assertIsNone(classify_role_family("Wizard")["family"])
        custom = {"craft": ["blacksmith", "farrier"]}
        self.assertEqual(classify_role_family("Head Blacksmith", custom)
                         ["family"], "craft")

    def test_seniority_ladder_and_gap(self):
        self.assertEqual(parse_seniority("Junior Developer")["level"],
                         "junior")
        self.assertEqual(parse_seniority("Principal Engineer")["level"],
                         "principal")
        self.assertEqual(parse_seniority(
            "Engineer", "Requires 7 years of experience.")["level"],
            "senior")
        self.assertEqual(seniority_gap("senior", "junior"), 2)
        self.assertIsNone(seniority_gap("senior", None))


class VolumeTests(unittest.TestCase):
    ENTRIES = [
        {"fit_score": 90, "band": "strong", "company": "A", "age_days": 1},
        {"fit_score": 85, "band": "strong", "company": "A", "age_days": 2},
        {"fit_score": 70, "band": "good", "company": "B", "age_days": 1},
        {"fit_score": 50, "band": "stretch", "company": "C", "age_days": 1},
        {"fit_score": 30, "band": "weak", "company": "D", "age_days": 1},
    ]

    def test_no_daily_cap_min_fit_and_deferred_reasons(self):
        # Legacy daily_cap is ignored: no daily application ceiling.
        result = select_by_fit(self.ENTRIES,
                               {"daily_cap": 2, "min_fit": 45})
        self.assertEqual([e["fit_score"] for e in result["selected"]],
                         [90, 85, 70, 50])
        reasons = " ".join(d["reason"] for d in result["deferred"])
        self.assertNotIn("daily cap", reasons)
        self.assertIn("below minimum", reasons)
        self.assertNotIn("daily_cap", result)

    def test_band_and_company_caps(self):
        result = select_by_fit(self.ENTRIES,
                               {"per_company_cap": 1,
                                "band_caps": {"stretch": 0}})
        self.assertEqual([e["company"] for e in result["selected"]],
                         ["A", "B", "D"])

    def test_outcome_summary_rates(self):
        records = [
            {"band": "strong", "channel": "referral", "outcome": "offer"},
            {"band": "strong", "channel": "referral",
             "outcome": "interview"},
            {"band": "weak", "channel": "aggregator",
             "outcome": "no_response"},
            {"band": "weak", "channel": "aggregator",
             "outcome": "rejection"},
        ]
        summary = outcome_summary(records)
        self.assertEqual(summary["by_band"]["strong"]["response_rate"], 1.0)
        self.assertEqual(summary["by_band"]["weak"]["response_rate"], 0.0)
        self.assertEqual(summary["total_records"], 4)
        self.assertEqual(outcome_summary([])["by_band"], {})


class MigrationTests(unittest.TestCase):
    def test_idempotent_column_adds(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, "
                     "company TEXT, title TEXT)")
        added = apply_scoring_migration(conn)
        self.assertEqual(set(added), set(SCORING_COLUMNS))
        self.assertEqual(apply_scoring_migration(conn), [])
        columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
        self.assertTrue(set(SCORING_COLUMNS) <= columns)
        conn.execute("INSERT INTO jobs (company) VALUES ('Acme')")
        row = conn.execute(
            "SELECT rejection_reasons, fit_breakdown FROM jobs").fetchone()
        self.assertEqual(row, ("[]", "{}"))

    def test_missing_jobs_table_raises(self):
        conn = sqlite3.connect(":memory:")
        with self.assertRaises(ValueError):
            apply_scoring_migration(conn)


if __name__ == "__main__":
    unittest.main()
