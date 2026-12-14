"""Phase 1 proof ledger logic tests (v0.8.0).

Synthetic Alex Example data only, including non-tech CV families
(nursing, teaching, legal). No invented fields: missing location
says not_stated, unreviewed claims never explain a role, and the
fit v2 semantic component is an offline hash labelled rules-only.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "state"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from jaw_state import Store  # noqa: E402
from pipeline import proof_ledger as ledger  # noqa: E402

NURSE_CV = """Alex Example
alex@example.com

Clinical Experience
- Ran ward rounds for surgical patients on a 30 bed unit
- Administered medication and recorded patient observations
- Triaged emergency admissions with the duty team

Qualifications
- Registered Nurse licence, renewed 2025
- Basic life support certificate

Skills
Patient care, Triage, Wound care, Care planning
"""

TEACHER_CV = """Alex Example
Location: Leeds, United Kingdom

Teaching Experience
- Taught maths to classes of thirty pupils
- Planned curriculum units for year nine algebra

Education
- Postgraduate certificate in education
"""

LEGAL_CV = """Alex Example

Practice History
- Drafted contracts for small business clients
- Represented tenants in housing disputes

Licences
- Solicitor practising certificate
"""


class ParseTest(unittest.TestCase):
    def test_non_tech_families_parse(self):
        nurse = ledger.parse_text_claims(NURSE_CV)
        texts = [c["text"] for c in nurse["claims"]]
        self.assertTrue(any("ward rounds" in t for t in texts))
        self.assertTrue(any("Registered Nurse" in t for t in texts))
        kinds = {c["kind"] for c in nurse["claims"]}
        self.assertIn("certification", kinds)
        self.assertIn("skill", kinds)
        teacher = ledger.parse_text_claims(TEACHER_CV)
        self.assertTrue(any("maths" in c["text"]
                            for c in teacher["claims"]))
        legal = ledger.parse_text_claims(LEGAL_CV)
        self.assertTrue(any("contracts" in c["text"]
                            for c in legal["claims"]))

    def test_location_detected_or_not_stated(self):
        self.assertEqual(ledger.detect_location(TEACHER_CV),
                         ("Leeds, United Kingdom", "detected"))
        self.assertEqual(ledger.detect_location(NURSE_CV),
                         (None, "not_stated"))

    def test_no_invented_fields_and_contact_skipped(self):
        parsed = ledger.parse_text_claims(NURSE_CV)
        for claim in parsed["claims"]:
            self.assertNotIn("alex@example.com", claim["text"])
            self.assertNotIn("@", claim["text"])
        self.assertGreaterEqual(parsed["skipped"], 1)

    def test_cap_reported(self):
        lines = "\n".join(
            f"- Delivered outcome number {n} for the team"
            for n in range(20))
        parsed = ledger.parse_text_claims(
            "Experience\n" + lines, cap=5)
        self.assertEqual(len(parsed["claims"]), 5)
        self.assertEqual(parsed["capped"], 15)

    def test_json_resume_only_present_fields(self):
        parsed = ledger.parse_json_resume({
            "basics": {"name": "Alex Example",
                       "summary": "Staff nurse with ward experience",
                       "location": {"city": "Leeds",
                                    "countryCode": "GB"}},
            "work": [{"name": "Example Hospital",
                      "position": "Staff Nurse",
                      "highlights": ["Ran ward rounds daily"]}],
            "skills": [{"name": "Care",
                        "keywords": ["Triage", "Wound care"]}],
            "certificates": [{"name": "Basic life support"}],
        })
        texts = [c["text"] for c in parsed["claims"]]
        self.assertTrue(any("ward rounds" in t for t in texts))
        self.assertIn("Triage", texts)
        self.assertEqual(parsed["location"], "Leeds, GB")
        self.assertEqual(parsed["location_status"], "detected")
        empty = ledger.parse_json_resume({"basics": {}})
        self.assertEqual(empty["claims"], [])
        self.assertEqual(empty["location_status"], "not_stated")


class IngestTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "ingest.db"))
        self.store.seed_defaults()

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_ingest_idempotent(self):
        first = ledger.ingest_source(
            self.store, kind="manual", label="Alex notes",
            text=NURSE_CV)
        self.assertGreater(first["pulled"], 0)
        self.assertEqual(first["location_status"], "not_stated")
        second = ledger.ingest_source(
            self.store, kind="manual", label="Alex notes again",
            text=NURSE_CV)
        self.assertTrue(second["duplicate_source"])
        self.assertEqual(second["pulled"], 0)
        self.assertEqual(len(self.store.list_profile_sources()), 1)
        self.assertEqual(len(self.store.list_claims()),
                         first["pulled"])
        # Ingested claims start unreviewed.
        self.assertTrue(all(not c["reviewed"]
                            for c in self.store.list_claims()))

    def test_backfill_dry_run_saves_nothing(self):
        report = ledger.backfill_master_claims(
            self.store, {"pdf": NURSE_CV, "docx": NURSE_CV},
            dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertGreater(report["would_pull"], 0)
        self.assertEqual(self.store.list_profile_sources(), [])
        self.assertEqual(self.store.list_claims(), [])
        done = ledger.backfill_master_claims(
            self.store, {"pdf": NURSE_CV, "docx": NURSE_CV},
            dry_run=False)
        self.assertGreater(done["pulled"], 0)
        # Twins deduped: one source per twin hash kind, claims once
        # per source, all unreviewed and never auto-used.
        self.assertTrue(all(not c["reviewed"]
                            for c in self.store.list_claims()))


class ExplainAndFitTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(str(Path(self.tmp.name) / "explain.db"))
        self.store.seed_defaults()
        ledger.ingest_source(self.store, kind="manual",
                             label="Alex notes", text=NURSE_CV)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def job(self):
        return {
            "id": 1, "title": "Staff Nurse",
            "company": "Example Health", "ring": "ring1",
            "date_posted": "2026-12-14T08:00:00+00:00",
            "fit_score": 82, "eligibility": "worldwide",
            "job_description": (
                "Ward experience required. "
                "You must hold a Registered Nurse licence. "
                "Experience with paediatric intensive care required."),
        }

    def test_unreviewed_claims_give_insufficient_evidence(self):
        out = ledger.explain_role(
            self.job(), self.store.list_claims())
        self.assertTrue(out["insufficient_evidence"])
        self.assertEqual(out["cited_claim_ids"], [])

    def test_explanation_cites_two_claims_and_a_gap(self):
        for claim in self.store.list_claims():
            self.store.set_claim_reviewed(claim["id"], True)
        out = ledger.explain_role(
            self.job(), self.store.list_claims())
        self.assertFalse(out["insufficient_evidence"], out)
        self.assertGreaterEqual(len(out["cited_claim_ids"]), 2)
        self.assertTrue(out["why_this_role"])
        self.assertTrue(out["why_now"])
        self.assertTrue(out["what_is_missing"])
        self.assertTrue(any("paediatric" in gap.lower()
                            for gap in out["what_is_missing"]), out)

    def test_fit_v2_breakdown_rules_only_hash(self):
        for claim in self.store.list_claims():
            self.store.set_claim_reviewed(claim["id"], True)
        fit = ledger.fit_v2(
            self.job(), profile={"target_titles": ["Staff Nurse"]},
            master_text=NURSE_CV,
            claims=self.store.list_claims())
        self.assertEqual(fit["fit_model_version"],
                         "fit-v2-rules-hash-1")
        semantic = fit["components"]["semantic"]
        self.assertEqual(semantic["method"],
                         "offline_hash_rules_only_no_model")
        self.assertIn("no model", semantic["label"].lower())
        self.assertGreater(fit["score"], 0)
        self.assertLessEqual(fit["score"], 100)
        for comp in fit["components"].values():
            self.assertIn("points", comp)
            self.assertIn("weight", comp)

    def test_feedback_bounded(self):
        state = None
        for _ in range(50):
            state = ledger.apply_fit_feedback(
                state, "user_good",
                ["role_match", "proof_coverage", "semantic",
                 "freshness"])
        for value in state["adjustments"].values():
            self.assertLessEqual(abs(value), 5.0)
        self.assertLessEqual(
            sum(abs(v) for v in state["adjustments"].values()), 10.0)


if __name__ == "__main__":
    unittest.main()
