"""Fit breakdown, feedback bounds, proof, similarity, decision tests."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scoring import (adjustments_for_fit, apply_feedback, band_for,
                     decay_feedback, evaluate_opportunity, fit_breakdown,
                     new_feedback_state, proof_fit, semantic_similarity)

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
JD = ("Product manager to own the roadmap, ship with stakeholders, "
      "move metrics and revenue growth, run a/b tests, and show a "
      "portfolio with a case study of shipped work. " * 4)
MASTER = ("Product manager. Owned roadmap, shipped products, metrics "
          "and revenue growth up 20%, a/b tests, stakeholders, "
          "portfolio and case study.")


def job(**overrides):
    base = {"title": "Senior Product Manager", "company": "Acme",
            "location": "Remote worldwide",
            "job_url": "https://boards.greenhouse.io/acme/jobs/1",
            "source": "greenhouse", "employer_posted_at": "2026-12-10",
            "discovered_at": "2026-12-11", "job_description": JD,
            "pay_text": "$140k-$170k per year", "url_status": "alive"}
    base.update(overrides)
    return base


PROFILE = {"target_titles": ["product manager"],
           "target_level": "senior",
           "compensation": {"USD": {"floor": 100000, "target": 130000}}}


class FitBreakdownTests(unittest.TestCase):
    def test_components_explain_points_weights_caps(self):
        fit = fit_breakdown({
            "role_match": {"score": 100, "reasons": ["title match"]},
            "freshness": {"score": 50, "reasons": []}})
        comp = fit["components"]["role_match"]
        self.assertEqual(comp["reasons"], ["title match"])
        self.assertLessEqual(comp["points"], comp["cap_points"])
        # Missing components are excluded and named, not averaged.
        self.assertIn("proof_fit", fit["missing_components"])
        self.assertIsNone(fit["components"]["proof_fit"]["score"])

    def test_caps_bind_even_with_huge_weight(self):
        fit = fit_breakdown(
            {"role_match": {"score": 100, "reasons": []},
             "freshness": {"score": 0, "reasons": []}},
            config={"weights": {"role_match": 0.99, "freshness": 0.01}})
        self.assertLessEqual(fit["components"]["role_match"]["points"],
                             fit["components"]["role_match"]["cap_points"])

    def test_ghost_penalty_capped(self):
        fit = fit_breakdown({"role_match": {"score": 100, "reasons": []}},
                            ghost_score=100)
        self.assertEqual(fit["ghost_penalty"], 15.0)

    def test_bands_and_bars(self):
        self.assertEqual(band_for(80), "strong")
        self.assertEqual(band_for(65), "good")
        self.assertEqual(band_for(50), "stretch")
        self.assertEqual(band_for(10), "weak")
        # One component alone is capped: it cannot carry a fit score
        # over the show bar by itself.
        fit = fit_breakdown({"role_match": {"score": 100, "reasons": []}},
                            config={"tailor_bar": 90, "show_bar": 40})
        self.assertFalse(fit["meets_show_bar"])
        full = fit_breakdown(
            {name: {"score": 100, "reasons": []} for name in
             ("role_match", "text_similarity", "proof_fit",
              "route_realism", "freshness", "compensation", "channel")})
        self.assertEqual(full["score"], 100.0)
        self.assertTrue(full["meets_tailor_bar"])


class FeedbackTests(unittest.TestCase):
    def test_bounded_per_component_and_total(self):
        state = new_feedback_state()
        for _ in range(50):
            state = apply_feedback(state, "user_good",
                                   ["role_match", "proof_fit",
                                    "freshness", "channel"])
        for value in state["adjustments"].values():
            self.assertLessEqual(abs(value), 5.0)
        self.assertLessEqual(
            sum(abs(v) for v in state["adjustments"].values()), 10.0 + 1e-9)
        self.assertEqual(state["events"], 50)

    def test_decay_fades_and_unknown_signal_moves_nothing(self):
        state = apply_feedback(new_feedback_state(), "interview",
                               ["role_match"])
        self.assertGreater(state["adjustments"]["role_match"], 0)
        decayed = decay_feedback(state)
        self.assertLess(decayed["adjustments"]["role_match"],
                        state["adjustments"]["role_match"])
        unchanged = apply_feedback(state, "nonsense", ["role_match"])
        self.assertEqual(unchanged["adjustments"], state["adjustments"])
        self.assertEqual(adjustments_for_fit(None), {})


class ProofAndSimilarityTests(unittest.TestCase):
    def test_proof_coverage_and_missing(self):
        result = proof_fit(JD, MASTER)
        self.assertGreater(result["score"], 70)
        self.assertTrue(set(result["matched"]) <= set(result["demanded"]))
        thin = proof_fit(JD, "General worker with varied duties.")
        self.assertLess(thin["score"], result["score"])
        self.assertTrue(thin["missing"])

    def test_no_proof_demanded_is_none_not_zero(self):
        self.assertIsNone(proof_fit("Do the work each day.", MASTER)["score"])

    def test_tfidf_similarity_honest_and_ordered(self):
        close = semantic_similarity(MASTER, JD)
        far = semantic_similarity(MASTER, "Cooking recipes for soups, "
                                          "baking bread and grilling fish.")
        self.assertGreater(close["similarity"], far["similarity"])
        self.assertEqual(close["method"], "tfidf_cosine_lexical")
        self.assertTrue(close["shared_terms"])
        self.assertEqual(semantic_similarity("", JD)["similarity"], 0.0)


class DecisionTests(unittest.TestCase):
    def test_strong(self):
        result = evaluate_opportunity(job(), PROFILE, MASTER, now=NOW)
        self.assertEqual(result["decision"], "strong", result)
        self.assertTrue(result["fit"]["meets_tailor_bar"])
        self.assertEqual(result["job"]["role_family"], "product")

    def test_skip_on_hard_gate_failure_with_reasons(self):
        result = evaluate_opportunity(job(company=""), PROFILE, MASTER,
                                      now=NOW)
        self.assertEqual(result["decision"], "skip")
        self.assertTrue(any("missing_company" in r
                            for r in result["decision_reasons"]))

    def test_manual_review_on_ambiguity(self):
        ambiguous = job()
        ambiguous["role"] = "Data Analyst"  # conflicts with title
        result = evaluate_opportunity(ambiguous, PROFILE, MASTER, now=NOW)
        self.assertEqual(result["decision"], "manual-review")
        self.assertEqual(result["job"]["verification_status"],
                         "needs_review")

    def test_manual_review_on_currency_mismatch(self):
        result = evaluate_opportunity(job(pay_text="£140k-£170k"),
                                      PROFILE, MASTER, now=NOW)
        self.assertEqual(result["decision"], "manual-review")

    def test_stretch_or_review_for_weak_fit_never_strong(self):
        weak = job(title="Support Specialist",
                   job_description="Answer tickets and help customers "
                                   "with account questions each day. " * 8)
        result = evaluate_opportunity(weak, PROFILE, MASTER, now=NOW)
        self.assertIn(result["decision"], ("stretch", "manual-review"))


if __name__ == "__main__":
    unittest.main()
