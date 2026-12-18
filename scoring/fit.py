"""Explainable fit breakdown.

Fit is a weighted sum of named components, each scored 0-100 with
its weight, its point cap, the points it actually contributed, and
the reasons behind its score. Nothing is a black box: a user can
see exactly which component dragged a role down and change the
weights. Components with no data (no pay stated, no proof demanded)
are excluded and the remaining weights renormalised, missing data
is shown as missing, never averaged in as a silent 50.

Ghost risk is a penalty, capped, applied after the weighted sum.
Bands and bars: ``tailor_bar`` is the score worth writing a packet
for, ``show_bar`` the score worth showing at all. Both are config.
"""

from __future__ import annotations

from typing import Optional

from .filters import is_product_title, keyword_match, title_matches_target

DEFAULT_WEIGHTS = {
    "role_match": 0.25,
    "text_similarity": 0.20,
    "proof_fit": 0.15,
    "route_realism": 0.15,
    "freshness": 0.10,
    "compensation": 0.10,
    "channel": 0.05,
}
# A component can never contribute more than its cap in points, even
# if a user raises its weight. Caps keep one strong signal from
# carrying an otherwise weak role.
DEFAULT_CAPS = {name: round(weight * 100 + 5, 1)
                for name, weight in DEFAULT_WEIGHTS.items()}
GHOST_PENALTY_CAP = 15.0
DEFAULT_TAILOR_BAR = 60.0
DEFAULT_SHOW_BAR = 45.0

BANDS = ((75.0, "strong"), (60.0, "good"), (45.0, "stretch"),
         (0.0, "weak"))


def band_for(score: float) -> str:
    for floor, name in BANDS:
        if score >= floor:
            return name
    return "weak"


def role_match_score(job: dict, profile: Optional[dict],
                     family: Optional[str]) -> dict:
    """Title/family match against the profile's targets."""
    profile = profile or {}
    title = str(job.get("title") or "").lower()
    targets = [str(t).lower() for t in (profile.get("target_titles") or [])]
    families = [str(f).lower() for f in
                (profile.get("target_families") or [])]
    blocked = [str(b) for b in (profile.get("blocked_titles") or [])]
    if keyword_match(title, "", blocked, kind="blacklist"):
        return {"score": 0.0, "reasons": ["title matches a blocked term"]}
    if any(title_matches_target(title, t) for t in targets):
        return {"score": 100.0,
                "reasons": ["title matches a target title or variant"]}
    if "product" in families and is_product_title(title):
        return {"score": 90.0,
                "reasons": ["title is a recognised product variant"]}
    if family and family.lower() in families:
        return {"score": 80.0,
                "reasons": [f"role family {family} is a target family"]}
    if targets or families:
        return {"score": 30.0,
                "reasons": ["title and family outside profile targets"]}
    return {"score": None,
            "reasons": ["no target titles or families configured"]}


def fit_breakdown(components: dict, ghost_score: float = 0.0,
                  config: Optional[dict] = None) -> dict:
    """Combine component scores into an explainable total.

    ``components`` maps name -> {"score": 0-100 or None, "reasons": [...]}.
    ``config`` may set ``weights``, ``caps``, ``tailor_bar``,
    ``show_bar`` and ``feedback_adjustments`` (bounded, see
    feedback.py). Unknown component names are ignored.
    """
    config = config or {}
    weights = dict(DEFAULT_WEIGHTS)
    configured = {k: float(v) for k, v in
                  (config.get("weights") or {}).items()
                  if k in DEFAULT_WEIGHTS}
    weights.update(configured)
    caps = dict(DEFAULT_CAPS)
    caps.update({k: float(v) for k, v in (config.get("caps") or {}).items()
                 if k in DEFAULT_CAPS})
    adjustments = config.get("feedback_adjustments") or {}

    present = {name: comp for name, comp in components.items()
               if name in weights and comp.get("score") is not None}
    missing = [name for name in weights if name not in present]
    total_weight = sum(weights[name] for name in present) or 1.0

    breakdown = {}
    subtotal = 0.0
    for name, comp in present.items():
        score = max(0.0, min(100.0, float(comp["score"])))
        adjustment = max(-5.0, min(5.0, float(adjustments.get(name, 0.0))))
        adjusted = max(0.0, min(100.0, score + adjustment))
        effective_weight = weights[name] / total_weight
        points = min(adjusted * effective_weight, caps[name])
        subtotal += points
        breakdown[name] = {
            "score": round(score, 1),
            "feedback_adjustment": adjustment,
            "weight": round(effective_weight, 4),
            "base_weight": weights[name],
            "weight_source": ("user_config" if name in configured
                              else "default"),
            "renormalised": bool(missing),
            "cap_points": caps[name],
            "points": round(points, 2),
            "reasons": list(comp.get("reasons") or []),
        }
    for name in missing:
        breakdown[name] = {"score": None, "weight": 0.0,
                           "base_weight": weights[name],
                           "weight_source": ("user_config"
                                             if name in configured
                                             else "default"),
                           "renormalised": True,
                           "cap_points": caps[name], "points": 0.0,
                           "feedback_adjustment": 0.0,
                           "reasons": ["no data; excluded, weights "
                                       "renormalised"]}
    penalty = round(min(GHOST_PENALTY_CAP,
                        max(0.0, float(ghost_score)) / 100.0
                        * GHOST_PENALTY_CAP), 2)
    total = round(max(0.0, min(100.0, subtotal - penalty)), 1)
    tailor_bar = float(config.get("tailor_bar", DEFAULT_TAILOR_BAR))
    show_bar = float(config.get("show_bar", DEFAULT_SHOW_BAR))
    return {
        "score": total, "band": band_for(total),
        "components": breakdown, "missing_components": missing,
        "ghost_penalty": penalty, "subtotal_before_penalty":
        round(subtotal, 2),
        "tailor_bar": tailor_bar, "show_bar": show_bar,
        "meets_tailor_bar": total >= tailor_bar,
        "meets_show_bar": total >= show_bar,
    }
