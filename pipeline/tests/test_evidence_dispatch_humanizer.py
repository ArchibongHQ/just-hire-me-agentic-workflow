"""Evidence, per-application dispatch and humanizer tests (v0.4.7).

Mock only. No real submissions, no network: the installer test uses
a dead local URL to prove the labelled offline fallback.
"""

import importlib.util
import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "state"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "pipeline"))

from jaw_state import Store  # noqa: E402
import dispatch as dispatch_module  # noqa: E402
from writing_gate import (  # noqa: E402
    HUMANIZER_PATTERN_COVERAGE, check_banned_dash,
    mandatory_writing_pass)


def load_installer():
    path = ROOT / "tools" / "install_humanizer.py"
    spec = importlib.util.spec_from_file_location(
        "install_humanizer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


COMPLETE = {
    "cv_as_sent": "Alex Example. Product manager. Shipped billing.",
    "cover_letter_as_sent": "Dear team, I shipped billing. Alex.",
    "screening_qa": [{"question": "Work authorisation?",
                      "answer": "Yes"}],
    "salary_answer": {"value": 90000, "currency": "USD",
                      "source": "benchmark target"},
    "apply_route": "external_ats",
    "apply_url": "https://boards.example.com/apply/1",
    "submitted_at": "2026-12-11T10:00:00+00:00",
    "confirmation_receipt": "Thank you for applying.",
    "attempt_chain": [{"at": "2026-12-11T10:00:00+00:00",
                       "event": "submitted"}],
}


class EvidenceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "t.db"))
        self.store.seed_defaults()
        self.job_id = int(self.store.save_job({
            "company": "Acme", "title": "Product Manager",
            "apply_url": "https://boards.example.com/apply/1",
            "status": "approved", "decided_by": "user"}))

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_complete_evidence_and_manifest(self):
        result = self.store.record_submission(self.job_id, COMPLETE)
        record = result["evidence"]
        self.assertEqual(record["completeness"], "complete")
        self.assertEqual(record["missing_fields"], [])
        self.assertEqual(len(record["content_hash"]), 64)
        self.assertEqual(result["job"]["status"], "applied")
        manifest = self.store.evidence_manifest()
        self.assertEqual(manifest["count"], 1)
        self.assertEqual(manifest["complete"], 1)
        bundle = self.store.export_bundle()
        self.assertEqual(len(bundle["submission_evidence"]), 1)
        self.assertEqual(bundle["evidence_manifest"]["count"], 1)

    def test_without_evidence_refused_then_labelled_incomplete(self):
        with self.assertRaises(ValueError):
            self.store.record_submission(self.job_id, {})
        self.assertIsNone(
            self.store.get_submission_evidence(self.job_id))
        result = self.store.record_submission(
            self.job_id, {"confirmation_receipt": "Thanks."},
            allow_incomplete=True)
        self.assertEqual(result["evidence"]["completeness"],
                         "incomplete")
        self.assertIn("cv_as_sent",
                      result["evidence"]["missing_fields"])

    def test_evidence_immutable_and_no_duplicate(self):
        self.store.record_submission(self.job_id, COMPLETE)
        with self.assertRaises(ValueError):
            self.store.record_submission_evidence(
                self.job_id, COMPLETE)
        raw = sqlite3.connect(self.store.path)
        with self.assertRaises(sqlite3.IntegrityError):
            raw.execute(
                "UPDATE submission_evidence SET cv_as_sent = 'x'")
        with self.assertRaises(sqlite3.IntegrityError):
            raw.execute("DELETE FROM submission_evidence")
        raw.close()

    def test_backfill_labels_missing(self):
        packet_id = self.store.save_packet({
            "job_id": self.job_id, "tailored_resume": "Alex CV.",
            "cover_letter": "Dear team.", "status": "submitted",
            "decided_by": "user"})
        self.store.update_job(
            self.job_id, status="applied",
            applied_at="2026-12-10T09:00:00+00:00",
            confirmation_text="Application received.")
        result = self.store.backfill_submission_evidence()
        self.assertEqual(result["created"], 1)
        record = self.store.get_submission_evidence(self.job_id)
        self.assertEqual(record["source"], "backfill")
        self.assertEqual(record["packet_id"], packet_id)
        self.assertEqual(record["cv_as_sent"], "Alex CV.")
        self.assertIn("screening_qa", record["missing_fields"])
        again = self.store.backfill_submission_evidence()
        self.assertEqual(again["created"], 0)
        self.assertEqual(again["skipped_existing"], 1)


class DispatchTest(unittest.TestCase):
    def test_90_approvals_one_record_each_site_cap_queueing(self):
        # Simulated 90 approvals on one site, mock only.
        sim = dispatch_module.simulate_approvals(
            90, sites=("boards.example.com",),
            now=datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc),
            cpu_count=8, load1=0.5)
        records, plan = sim["records"], sim["plan"]
        self.assertEqual(len(records), 90)
        self.assertEqual(len({r["job_id"] for r in records}), 90)
        self.assertEqual(len({r["agent_id"] for r in records}), 90)
        report = plan["report"]
        # Site cap binds first: 5 dispatched, 85 queued with ETA.
        self.assertEqual(report["dispatched"], 5)
        self.assertEqual(report["queued"], 85)
        self.assertEqual(report["running"], 0)
        queued = [a for a in plan["assignments"]
                  if a["status"] == "queued"]
        self.assertTrue(all("site cap" in a["wait_reason"]
                            for a in queued))
        self.assertTrue(all(a["eta_at"] for a in queued))

    def test_concurrency_cap_and_duplicates_refused(self):
        records = [{"job_id": i, "site": f"site{i}.example.com",
                    "status": "queued"} for i in range(1, 11)]
        records.append({"job_id": 1, "site": "site1.example.com",
                        "status": "queued"})
        plan = dispatch_module.plan_dispatch(
            records, cpu_count=2, load1=0.1,
            now=datetime(2026, 12, 11, tzinfo=timezone.utc))
        self.assertEqual(plan["report"]["dispatched"], 2)
        self.assertEqual(plan["report"]["queued"], 8)
        self.assertEqual(plan["report"]["duplicates_refused"], [1])

    def test_store_dispatch_idempotent_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(str(Path(tmp) / "t.db"))
            store.seed_defaults()
            ids = []
            for index in range(90):
                job_id = int(store.save_job({
                    "company": f"Co{index}", "title": "Role",
                    "apply_url": "https://boards.example.com/"
                                 f"apply/{index}",
                    "status": "approved", "decided_by": "user"}))
                ids.append(job_id)
                store.create_dispatch(job_id)
                store.create_dispatch(job_id)  # duplicate refused
            report = store.dispatch_report()
            self.assertEqual(report["total"], 90)
            self.assertEqual(report["queued"], 90)
            store.close()


class HumanizerTest(unittest.TestCase):
    def test_26_pattern_coverage_and_banned_dashes(self):
        self.assertEqual(sorted(HUMANIZER_PATTERN_COVERAGE),
                         list(range(1, 27)))
        text = "A" + chr(0x2014) + "B and 1" + chr(0x2013) + "2"
        self.assertFalse(check_banned_dash(text)["passed"])
        result = mandatory_writing_pass(text)
        self.assertTrue(result["passed"])
        self.assertNotIn(chr(0x2014), result["text"])
        self.assertNotIn(chr(0x2013), result["text"])
        self.assertIn("1 to 2", result["text"])

    def test_voice_sample_setting_and_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(str(Path(tmp) / "t.db"))
            sample = ("I write short lines. Numbers first.\n\n"
                      "Then the reason. Plain words win.\n\n"
                      "That is the whole method.")
            saved = store.set_voice_sample(sample)
            self.assertEqual(saved["paragraphs"], 3)
            self.assertEqual(store.get_voice_sample(), sample)
            result = mandatory_writing_pass(
                "Furthermore, I led the work.", voice_sample=sample)
            self.assertNotIn("Furthermore", result["text"])
            store.close()

    def test_installer_offline_fallback_labelled(self):
        installer = load_installer()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "custom-skills" / "humanizer"
            manifest = installer.install(
                str(target), url="http://127.0.0.1:9/SKILL.md",
                timeout=2)
            self.assertEqual(manifest["status"], "offline_fallback")
            self.assertTrue((target / "FALLBACK.md").is_file())
            self.assertFalse((target / "SKILL.md").exists())
            ok, _detail = installer.verify(target / "SKILL.md")
            self.assertFalse(ok)
            saved = json.loads(
                (target / ".installed.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["status"], "offline_fallback")

    def test_installer_verify_present_skill(self):
        installer = load_installer()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "humanizer"
            target.mkdir()
            (target / "SKILL.md").write_text(
                "# Humanizer\n\nRemove AI writing patterns. "
                "Match the user voice sample. " + "Pattern. " * 40)
            ok, detail = installer.verify(target / "SKILL.md")
            self.assertTrue(ok, detail)


if __name__ == "__main__":
    unittest.main()
