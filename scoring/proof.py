"""Proof-fit: does the master evidence prove what the JD asks for?

Job descriptions ask for proof in recognisable ways, shipped work,
metrics, a portfolio, case studies, named tools. This module finds
those proof demands in the description and checks each against the
user's master evidence text. The score is coverage of demanded
proof, with matched and missing terms listed so a human can see
exactly what evidence to add (never invent).
"""

from __future__ import annotations

import re
from typing import Optional

# Generic proof-demand lexicon: term -> patterns that demand it.
PROOF_TERMS = {
    "portfolio": r"\bportfolio\b",
    "case study": r"\bcase\s+stud(y|ies)\b",
    "shipped product": r"\b(shipped|launched|released)\b",
    "metrics impact": r"\b(metrics|measurable\s+impact|kpis?|"
                      r"quantified|data[-\s]driven\s+results)\b",
    "revenue or growth": r"\b(revenue|growth|conversion|retention|"
                         r"acquisition)\b",
    "stakeholder work": r"\b(stakeholders?|cross[-\s]functional|"
                        r"executive\s+communication)\b",
    "leadership": r"\b(mentoring|led\s+a\s+team|team\s+leadership|"
                  r"hiring)\b",
    "writing samples": r"\b(writing\s+samples?|published\s+writing|"
                       r"documentation)\b",
    "code samples": r"\b(github|code\s+samples?|open[-\s]source|"
                    r"repositories)\b",
    "certification": r"\b(certification|certified|accredited)\b",
    "budget ownership": r"\b(budget|p&l|profit\s+and\s+loss)\b",
    "customer research": r"\b(user\s+research|customer\s+interviews?|"
                         r"usability)\b",
    "roadmap": r"\broadmap\b",
    "experimentation": r"\b(a/b\s+test\w*|experiment\w*|hypothesis)\b",
}


def demanded_proof(jd_text: str,
                   extra_terms: Optional[dict] = None) -> list[str]:
    terms = dict(PROOF_TERMS)
    terms.update(extra_terms or {})
    low = (jd_text or "").lower()
    return [term for term, pattern in terms.items()
            if re.search(pattern, low)]


def _evidenced(term: str, master_low: str,
               extra_terms: Optional[dict]) -> bool:
    patterns = dict(PROOF_TERMS)
    patterns.update(extra_terms or {})
    pattern = patterns.get(term)
    if pattern and re.search(pattern, master_low):
        return True
    # The plain term, or a metric near it, also counts as evidence.
    if term.split()[0] in master_low:
        return True
    return bool(re.search(r"\d+\s*%|\$\s?\d|\d+x\b", master_low)) \
        and term in ("metrics impact", "revenue or growth")


def proof_fit(jd_text: str, master_text: str,
              profile: Optional[dict] = None) -> dict:
    """Coverage score 0-100; None when the JD demands no proof terms
    (nothing to judge, excluded from fit, not scored as zero)."""
    extra = (profile or {}).get("proof_terms")
    demanded = demanded_proof(jd_text, extra)
    if not demanded:
        return {"score": None, "demanded": [], "matched": [],
                "missing": [], "vocabulary_bonus": 0,
                "detail": "job description demands no recognisable proof"}
    master_low = (master_text or "").lower()
    matched = [t for t in demanded if _evidenced(t, master_low, extra)]
    missing = [t for t in demanded if t not in matched]
    jd_low = (jd_text or "").lower()
    vocab_hits = [t for t in proof_vocabulary(master_text)
                  if re.search(r"\b" + re.escape(t) + r"\b", jd_low)]
    bonus = min(VOCABULARY_CAP, len(vocab_hits))
    score = min(100.0, round(100.0 * len(matched) / len(demanded), 1)
                + bonus)
    return {"score": score, "vocabulary_bonus": bonus,
            "vocabulary_hits": vocab_hits,
            "demanded": demanded, "matched": matched, "missing": missing,
            "detail": f"{len(matched)}/{len(demanded)} proof demands "
                      f"evidenced in master; vocabulary bonus "
                      f"+{bonus} (capped at {VOCABULARY_CAP})"}


# Domain vocabulary families. A term enters a user's vocabulary only
# when their own master contains it: CV-sourced, never assumed.
VOCABULARY_TERMS = [
    "dispatch", "pricing", "marketplace", "cold start",
    "payment rails", "payments", "kyc", "aml", "alternative credit",
    "credit scoring", "sql", "prd", "underwriting", "logistics",
    "fintech", "lending", "onboarding", "retention", "conversion",
    "experimentation", "roadmap", "stakeholder", "api", "platform",
]
VOCABULARY_CAP = 5  # points; vocabulary never outweighs evidence


def proof_vocabulary(master_text: str) -> list[str]:
    low = (master_text or "").lower()
    return [term for term in VOCABULARY_TERMS
            if re.search(r"\b" + re.escape(term) + r"\b", low)]
