"""Scoring, quality gate and opportunity model.

Standard library only. Works on plain job dicts; see README.md in
this directory for the profile shape, the decision vocabulary, and
the optional state fields an integrator may persist.
"""

from .channels import CHANNEL_WEIGHTS, channel_weight, classify_channel
from .compensation import (normalise_comp_config, parse_compensation,
                           pay_from_job, pay_score, screen_pay)
from .evaluate import DECISIONS, applicability_decision, evaluate_opportunity
from .feedback import (adjustments_for_fit, apply_feedback,
                       decay_feedback, new_feedback_state)
from .filters import (canonical_title, eligibility_evidence,
                      fit_reasons_list, is_product_title, keyword_match,
                      title_matches_target)
from .fit import (DEFAULT_CAPS, DEFAULT_WEIGHTS, band_for, fit_breakdown,
                  role_match_score)
from .freshness import freshness_score, ring_for_age, true_age
from .ghost import ghost_risk
from .opportunity import (ALIASES, CANONICAL_FIELDS, canonicalize_url,
                          dedupe_key, normalize_opportunity,
                          verification_status)
from .proof import demanded_proof, proof_fit
from .quality import primary_path_filter, quality_gate, url_dead
from .route import route_realism
from .state_migration import (MIGRATION_SQL, MIGRATION_VERSION,
                              SCORING_COLUMNS, apply_scoring_migration)
from .taxonomy import (DEFAULT_ROLE_FAMILIES, SENIORITY_LADDER,
                       classify_role_family, parse_seniority,
                       seniority_gap)
from .textsim import semantic_similarity, tfidf_cosine, tokenize
from .volume import outcome_summary, select_by_fit

__all__ = [
    "evaluate_opportunity", "applicability_decision", "DECISIONS",
    "normalize_opportunity", "canonicalize_url", "dedupe_key",
    "verification_status", "CANONICAL_FIELDS", "ALIASES",
    "true_age", "ring_for_age", "freshness_score",
    "parse_compensation", "pay_from_job", "screen_pay", "pay_score",
    "normalise_comp_config",
    "quality_gate", "primary_path_filter", "url_dead",
    "ghost_risk", "channel_weight", "classify_channel", "CHANNEL_WEIGHTS",
    "route_realism", "proof_fit", "demanded_proof",
    "fit_breakdown", "band_for", "DEFAULT_WEIGHTS", "DEFAULT_CAPS",
    "role_match_score", "eligibility_evidence", "keyword_match",
    "is_product_title", "canonical_title", "title_matches_target",
    "fit_reasons_list",
    "apply_feedback", "decay_feedback", "new_feedback_state",
    "adjustments_for_fit",
    "tfidf_cosine", "semantic_similarity", "tokenize",
    "classify_role_family", "parse_seniority", "seniority_gap",
    "DEFAULT_ROLE_FAMILIES", "SENIORITY_LADDER",
    "select_by_fit", "outcome_summary",
    "apply_scoring_migration", "SCORING_COLUMNS", "MIGRATION_SQL",
    "MIGRATION_VERSION",
]
