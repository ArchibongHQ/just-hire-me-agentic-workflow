"""Phase 2 artifact store tests (v0.9.0, schema v12).

Artifact table, versioning, failure rows never ready, packet
files migrate by reference with hash lineage, export round trip.
Synthetic Alex Example data only.
"""

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jaw_state import SCHEMA_VERSION, Store  # noqa: E402


class ArtifactStoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "art.db"))
        self.store.seed_defaults()
        self.job_id = int(self.store.save_job({
            "company": "Example Health", "title": "Staff Nurse",
            "job_url": "https://example.com/jobs/nurse-1",
            "apply_url": "https://example.com/jobs/nurse-1/apply",
            "ring": "ring1", "status": "approved",
            "decided_by": "user", "eligibility": "worldwide"}))
        self.packet_id = self.store.save_packet({
            "job_id": self.job_id,
            "tailored_resume": "Alex Example\nRan ward rounds.",
            "cover_letter": "Dear Hiring Manager,\n\nWard rounds.\n"
                            "\nSincerely,\nAlex Example",
            "keywords_matched": ["ward rounds"],
            "keywords_missing": ["neurosurgery"],
            "diff_removed": [],
            "requirement_evidence_map": [
                {"requirement": "ward rounds",
                 "evidence": "Ran ward rounds"}],
            "status": "ready"})

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def row(self, kind="cold_email", **overrides):
        data = {"job_id": self.job_id, "packet_id": self.packet_id,
                "kind": kind, "status": "ready",
                "content_text": "Subject: Staff Nurse\n\nWard rounds.",
                "model_or_rules": "rules_only_no_model_v1",
                "input_claim_ids": [1, 2],
                "coverage": {"matched": ["ward rounds"],
                             "missing": ["neurosurgery"],
                             "injected": []},
                "writing": {"humanizer_plus_unslop": "ran"}}
        data.update(overrides)
        return data


class MigrationTest(ArtifactStoreCase):
    def test_schema_v12_idempotent(self):
        self.assertGreaterEqual(SCHEMA_VERSION, 13)
        self.assertGreaterEqual(self.store.init_db(), 13)
        self.assertGreaterEqual(self.store.init_db(), 13)
        tables = {row[0] for row in self.store._conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertIn("artifact", tables)
        cols = {row[1] for row in self.store._conn.execute(
            "PRAGMA table_info(artifact)")}
        for col in ("kind", "version", "sha256", "model_or_rules",
                    "input_claim_ids", "coverage_json"):
            self.assertIn(col, cols)


class VersioningTest(ArtifactStoreCase):
    def test_versions_increment_and_latest_wins(self):
        first = self.store.save_artifact(self.row())
        second = self.store.save_artifact(self.row(
            content_text="Subject: Staff Nurse\n\nTriage too."))
        self.assertEqual(first["version"], 1)
        self.assertEqual(second["version"], 2)
        self.assertNotEqual(first["sha256"], second["sha256"])
        self.assertEqual(
            second["sha256"],
            hashlib.sha256(second["content_text"].encode()).hexdigest())
        latest = self.store.list_artifacts(
            packet_id=self.packet_id, latest_only=True)
        self.assertEqual(len(latest), 1)
        self.assertEqual(latest[0]["version"], 2)
        self.assertEqual(latest[0]["input_claim_ids"], [1, 2])
        self.assertEqual(latest[0]["coverage"]["matched"],
                         ["ward rounds"])

    def test_failure_row_never_ready_and_retry_versions(self):
        failed = self.store.record_artifact_failure(
            self.job_id, self.packet_id, "cold_email",
            failure_class="transient", reason="timeout 503")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["failure_class"], "transient")
        ready = self.store.save_artifact(self.row())
        self.assertEqual(ready["version"], failed["version"] + 1)
        self.assertEqual(ready["status"], "ready")

    def test_x_dm_kind_refused(self):
        with self.assertRaises(ValueError):
            self.store.save_artifact(self.row(kind="x_dm"))


class PacketMigrationTest(ArtifactStoreCase):
    def test_packet_files_migrate_by_reference(self):
        content = b"%PDF-1.4 fake packet bytes"
        meta = self.store.save_packet_file(
            self.packet_id, self.job_id,
            {"filename": "Alex-Example-Staff-Nurse-Resume.pdf",
             "format": "pdf", "source": "pdf_master_unchanged",
             "master_format": "pdf", "master_sha256": "b" * 64,
             "page_count": 2, "headings": ["Experience"],
             "proof": {}, "flags": []}, content)
        report = self.store.migrate_packet_artifacts()
        self.assertGreaterEqual(report["created"], 2)
        rows = self.store.list_artifacts(
            packet_id=self.packet_id, latest_only=True)
        by_kind = {row["kind"]: row for row in rows}
        tailored = by_kind["tailored_resume_pdf"]
        self.assertEqual(tailored["sha256"], meta["sha256"])
        self.assertEqual(tailored["master_sha256"], "b" * 64)
        self.assertEqual(tailored["source_ref"],
                         f"packet_files:{self.packet_id}")
        self.assertEqual(tailored["model_or_rules"],
                         "migrated_by_reference")
        self.assertIn("cover_letter", by_kind)
        # Idempotent: a second migration creates nothing new.
        again = self.store.migrate_packet_artifacts()
        self.assertEqual(again["created"], 0)


class ExportTest(ArtifactStoreCase):
    def test_export_import_round_trip(self):
        self.store.save_artifact(self.row())
        bundle_path = Path(self.tmp.name) / "bundle.json"
        self.store.export_json(bundle_path)
        other = Store(str(Path(self.tmp.name) / "other.db"))
        try:
            counts = other.import_json(bundle_path)
            self.assertEqual(counts["artifacts"], 1)
            rows = other.list_artifacts(latest_only=True)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["kind"], "cold_email")
            self.assertEqual(rows[0]["input_claim_ids"], [1, 2])
        finally:
            other.close()


if __name__ == "__main__":
    unittest.main()
