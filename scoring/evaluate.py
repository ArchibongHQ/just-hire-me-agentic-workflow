"""Applicability decision and the one-call evaluation.

``evaluate_opportunity`` runs the whole Batch A model over one job
dict: canonicalise, quality gate, ghost risk, true age, channel,
route, proof, text similarity, pay screen, explainable fit, and a
final applicability decision:

- ``strong``, passes the gate, meets the tailor bar, low ghost risk.
- ``stretch``, passes the gate and the show bar; worth a look, or
  worth tailoring with eyes open about the weak components.
- ``manual-review``, something a human must resolve first:
  ambiguous fields, unknown pay against a floor, currency mismatch,
  high ghost risk, or fit below the show bar but not rejected.
- ``skip``, hard gate failure. Reasons are always attached.

The decision advises; it never approves. Approval stays the user's.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from .channels import channel_weight
from .compensation import pay_score
from .filters import fit_reasons_list
from .fit import fit_breakdown, role_match_score
from .freshness import freshness_score
from .ghost import ghost_risk
from .opportunity import normalize_opportunity
from .proof import proof_fit
from .quality import quality_gate
from .taxonomy import classify_role_family
from .embeddings import choose_similarity

DECISIONS = ("strong", "stretch", "manual-review", "skip")


def applicability_decision(gate: dict, fit: dict, ghost: dict,
                           job: dict) -> dict:
    reasons: list[str] = []
    if not gate["passed"]:
        reasons += [f"{r['code']}: {r['detail']}"
                    for r in gate["hard_reasons"]]
        return {"decision": "skip", "reasons": reasons}
    review = []
    if job.get("ambiguity_flags"):
        review.append("ambiguous fields need review: " + ", ".join(
            sorted({f["field"] for f in job["ambiguity_flags"]})))
    verdict = gate["pay_screen"]["verdict"]
    if verdict == "currency_mismatch":
        review.append("pay currency has no configured floor")
    if ghost["band"] == "high":
        review.append(f"high ghost-job risk ({ghost['score']}/100)")
    if review:
        return {"decision": "manual-review", "reasons": review}
    if fit["meets_tailor_bar"] and ghost["band"] == "low":
        reasons.append(f"fit {fit['score']:g} ({fit['band']}) meets the "
                       f"tailor bar {fit['tailor_bar']:g}; ghost risk low")
        return {"decision": "strong", "reasons": reasons}
    if fit["meets_show_bar"]:
        weak = [name for name, comp in fit["components"].items()
                if comp["score"] is not None and comp["score"] < 45]
        reasons.append(f"fit {fit['score']:g} ({fit['band']}) meets the "
                       f"show bar {fit['show_bar']:g}")
        if weak:
            reasons.append("weak components: " + ", ".join(sorted(weak)))
        if ghost["band"] == "medium":
            reasons.append(f"medium ghost-job risk ({ghost['score']}/100)")
        return {"decision": "stretch", "reasons": reasons}
    return {"decision": "manual-review",
            "reasons": [f"fit {fit['score']:g} below the show bar "
                        f"{fit['show_bar']:g}; human decides"]}


def evaluate_opportunity(job: dict, profile: Optional[dict] = None,
                         master_text: str = "",
                         config: Optional[dict] = None,
                         now: Optional[datetime] = None) -> dict:
    """Full evaluation of one lead. All inputs are plain dicts/text;
    the result is JSON-serialisable and safe to store as-is."""
    profile = profile or {}
    config = config or {}
    canonical = normalize_opportunity(job)
    taxonomy = profile.get("role_families") or config.get("role_families")
    family = classify_role_family(canonical.get("title") or "", taxonomy)
    if not canonical.get("role_family"):
        canonical["role_family"] = family["family"]

    gate = quality_gate(canonical, profile, now)
    age, pay, screen, route = (gate["age"], gate["pay"],
                               gate["pay_screen"], gate["route"])
    ghost = ghost_risk(canonical, now, age=age)
    channel = channel_weight(canonical, profile.get("channel_weights"))
    proof = proof_fit(canonical.get("job_description") or "",
                      master_text, profile)
    similarity = choose_similarity(
        master_text, canonical.get("job_description") or "",
        config=config, corpus=config.get("similarity_corpus"))
    role = role_match_score(canonical, profile, family["family"])

    components = {
        "role_match": role,
        "text_similarity": {
            "score": similarity["score"] if master_text else None,
            "reasons": [f"{similarity['method']} text similarity "
                        f"{similarity['similarity']:.2f}; shared: "
                        + ", ".join(similarity["shared_terms"][:5])]},
        "proof_fit": {"score": proof["score"],
                      "reasons": [proof["detail"]] +
                      (["missing proof: " + ", ".join(proof["missing"])]
                       if proof["missing"] else [])},
        "route_realism": {"score": route["score"],
                          "reasons": route["reasons"]},
        "freshness": {
            "score": freshness_score(age["age_days"],
                                     age["date_confidence"]),
            "reasons": [f"{age['ring']}, age "
                        f"{age['age_days']} days, date confidence "
                        f"{age['date_confidence']}"]},
        "compensation": {"score": pay_score(screen),
                         "reasons": [f"{screen['verdict']}: "
                                     f"{screen['detail']}"]},
        "channel": {"score": channel["weight"],
                    "reasons": [f"channel {channel['channel']} "
                                f"weight {channel['weight']:g}"]},
    }
    fit = fit_breakdown(components, ghost_score=ghost["score"],
                        config=config)
    decision = applicability_decision(gate, fit, ghost, canonical)
    canonical["rejection_reasons"] = (
        list(canonical.get("rejection_reasons") or [])
        + gate["rejection_reasons"])
    canonical["seniority_level"] = canonical.get("seniority_level") \
        or gate["seniority"]["level"]

    fit_reasons = fit_reasons_list(
        canonical, eligibility=route.get("eligibility"),
        fit_score=fit["score"], threshold=fit["show_bar"])
    fit_reasons += decision["reasons"]
    return {
        "job": canonical,
        "decision": decision["decision"],
        "decision_reasons": decision["reasons"],
        "fit_reasons": fit_reasons,
        "fit": fit, "fit_score": fit["score"], "band": fit["band"],
        "quality_gate": {k: gate[k] for k in
                         ("passed", "hard_reasons", "warnings")},
        "ghost_risk": ghost, "age": age, "ring": age["ring"],
        "channel": channel, "route": route, "proof_fit": proof,
        "text_similarity": similarity, "pay": pay, "pay_screen": screen,
        "role_family": family, "seniority": gate["seniority"],
    }
