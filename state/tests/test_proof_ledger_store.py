"""Phase 1 proof spine store tests (v0.8.0, schema v11).

Synthetic Alex Example data only. Covers additive idempotent
migration, FTS5 query speed at 10k claims, one-hop neighbours,
delete-source cascade (claims, edges, FTS, evidence), and the
export/import round trip for every ledger table.
"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jaw_state import SCHEMA_VERSION, Store  # noqa: E402


class LedgerStoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "ledger.db"))
        self.store.seed_defaults()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def source(self, label="Alex Example CV", digest="hash-1"):
        row, created = self.store.upsert_profile_source(
            kind="file", label=label, filename="alex.txt",
            content_hash=digest, location=None,
            location_status="not_stated", metadata={})
        return row, created


class MigrationTest(LedgerStoreCase):
    def test_schema_v11_tables_and_idempotent_init(self):
        self.assertGreaterEqual(SCHEMA_VERSION, 13)
        self.assertGreaterEqual(self.store.init_db(), 13)
        self.assertGreaterEqual(SCHEMA_VERSION, 13)
        self.assertGreaterEqual(self.store.init_db(), 13)
        tables = {row[0] for row in self.store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN "
            "('table','view')")}
        for table in ("profile_source", "claim", "claim_edge",
                      "claim_fts", "requirement",
                      "requirement_evidence"):
            self.assertIn(table, tables)
        job_cols = {row[1] for row in self.store._conn.execute(
            "PRAGMA table_info(jobs)")}
        self.assertIn("fit_breakdown", job_cols)
        self.assertIn("fit_model_version", job_cols)

    def test_source_dedup_by_kind_and_hash(self):
        first, created = self.source()
        again, created_again = self.source(label="Renamed copy")
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(len(self.store.list_profile_sources()), 1)


class ClaimQueryTest(LedgerStoreCase):
    def test_upsert_dedup_fts_and_one_hop(self):
        source, _ = self.source()
        claim, created = self.store.upsert_claim(
            source["id"], kind="experience",
            text="Led roadmap planning for a payments team",
            section="Experience", reviewed=True)
        dupe, dupe_created = self.store.upsert_claim(
            source["id"], kind="experience",
            text="Led roadmap planning for a payments team",
            section="Experience", reviewed=True)
        self.assertTrue(created)
        self.assertFalse(dupe_created)
        self.assertEqual(claim["id"], dupe["id"])
        neighbour, _ = self.store.upsert_claim(
            source["id"], kind="achievement",
            text="Cut checkout drop-off by 18 percent",
            section="Experience", reviewed=True)
        self.store.link_claims(claim["id"], neighbour["id"],
                               relation="supports")
        # Idempotent link.
        self.store.link_claims(claim["id"], neighbour["id"],
                               relation="supports")
        self.assertEqual(len(self.store.list_claim_edges()), 1)
        out = self.store.query_claims("roadmap payments")
        ids = [row["id"] for row in out["claims"]]
        self.assertIn(claim["id"], ids)
        hop_ids = [row["id"] for row in out["neighbours"]]
        self.assertIn(neighbour["id"], hop_ids)
        self.assertTrue(all(row["via_claim_id"] == claim["id"]
                            for row in out["neighbours"]))

    def test_reviewed_only_filter(self):
        source, _ = self.source()
        self.store.upsert_claim(
            source["id"], kind="skill", text="SQL reporting",
            reviewed=False)
        self.store.upsert_claim(
            source["id"], kind="skill", text="SQL dashboards",
            reviewed=True)
        out = self.store.query_claims("SQL", reviewed_only=True)
        self.assertEqual(len(out["claims"]), 1)
        self.assertTrue(out["claims"][0]["reviewed"])

    def test_fts_under_50ms_at_10k_claims(self):
        source, _ = self.source()
        rows = [(source["id"], "experience",
                 f"Delivered project number {n} for a clinic team",
                 "Experience") for n in range(10_000)]
        self.store.bulk_upsert_claims(rows, reviewed=True)
        self.assertEqual(len(self.store.list_claims(limit=20000)),
                         10_000)
        # Best of five: shared CI runners spike; the budget is
        # about the query, not scheduler noise.
        elapsed_ms = None
        out = None
        for _ in range(5):
            start = time.perf_counter()
            out = self.store.query_claims("clinic project",
                                          limit=20)
            took = (time.perf_counter() - start) * 1000
            elapsed_ms = took if elapsed_ms is None else min(
                elapsed_ms, took)
        self.assertTrue(out["claims"])
        self.assertLess(elapsed_ms, 50,
                        f"FTS query took {elapsed_ms:.1f}ms")


class DeleteCascadeTest(LedgerStoreCase):
    def test_delete_source_cascades_everything(self):
        source, _ = self.source()
        other, _ = self.source(label="Alex notes", digest="hash-2")
        claim, _ = self.store.upsert_claim(
            source["id"], kind="experience",
            text="Ran ward rounds for surgical patients",
            reviewed=True)
        keep, _ = self.store.upsert_claim(
            other["id"], kind="skill", text="Triage assessment",
            reviewed=True)
        self.store.link_claims(claim["id"], keep["id"],
                               relation="supports")
        job_id = int(self.store.save_job({
            "company": "Example Health", "title": "Staff Nurse",
            "job_url": "https://example.com/jobs/1",
            "eligibility": "worldwide"}))
        req, _ = self.store.upsert_requirement(
            job_id, text="Ward experience required")
        self.store.link_requirement_evidence(
            req["id"], claim["id"], strength=0.9, note="direct")
        counts = self.store.delete_profile_source(source["id"])
        self.assertEqual(counts["claims_deleted"], 1)
        self.assertEqual(self.store.list_claims(
            source_id=source["id"]), [])
        self.assertEqual(self.store.list_claim_edges(), [])
        out = self.store.query_claims("ward rounds surgical")
        self.assertEqual(out["claims"], [])
        reqs = self.store.list_requirements(job_id)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["evidence"], [])
        self.assertEqual(len(self.store.list_claims()), 1)


class ExportImportTest(LedgerStoreCase):
    def test_ledger_round_trip(self):
        source, _ = self.source()
        claim, _ = self.store.upsert_claim(
            source["id"], kind="experience",
            text="Taught maths to classes of thirty pupils",
            section="Teaching Experience", reviewed=True)
        skill, _ = self.store.upsert_claim(
            source["id"], kind="skill", text="Curriculum planning",
            reviewed=False)
        self.store.link_claims(claim["id"], skill["id"],
                               relation="uses")
        job_id = int(self.store.save_job({
            "company": "Example School", "title": "Maths Teacher",
            "job_url": "https://example.com/jobs/2",
            "eligibility": "worldwide"}))
        req, _ = self.store.upsert_requirement(
            job_id, text="Classroom teaching experience")
        self.store.link_requirement_evidence(req["id"], claim["id"])
        bundle_path = str(Path(self.tmp.name) / "bundle.json")
        self.store.export_json(bundle_path)

        other = Store(str(Path(self.tmp.name) / "restored.db"))
        other.seed_defaults()
        try:
            counts = other.import_json(bundle_path)
            self.assertEqual(counts["profile_sources"], 1)
            self.assertEqual(counts["claims"], 2)
            self.assertEqual(counts["claim_edges"], 1)
            self.assertEqual(counts["requirements"], 1)
            self.assertEqual(counts["requirement_evidence"], 1)
            claims = other.list_claims()
            self.assertEqual(len(claims), 2)
            reviewed = [c for c in claims if c["reviewed"]]
            self.assertEqual(len(reviewed), 1)
            out = other.query_claims("maths pupils")
            self.assertTrue(out["claims"])
            jobs = other.list_jobs()
            reqs = other.list_requirements(jobs[0]["id"])
            self.assertEqual(len(reqs[0]["evidence"]), 1)
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
