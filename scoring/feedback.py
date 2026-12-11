"""Bounded feedback loop.

When a user marks a shown role "good" or "bad" (or an outcome lands:
response, interview, rejection), component scores nudge so similar
roles rank a little higher or lower next time. The loop is bounded
on purpose: each step is small, each component adjustment is capped
at +/-5 points, the total across components is capped, and
adjustments decay. Feedback can reorder close calls; it can never
override the quality gate, a hard rejection, or the user's own
approval decision.
"""

from __future__ import annotations

from typing import Optional

MAX_COMPONENT_ADJUSTMENT = 5.0
MAX_TOTAL_ADJUSTMENT = 10.0
STEP = 1.0
DECAY = 0.9

# signal -> direction (+1 good, -1 bad)
SIGNALS = {
    "user_good": 1, "user_bad": -1, "applied": 1, "skipped": -1,
    "response": 1, "interview": 1, "offer": 1, "rejection": -1,
    "no_response": -1,
}


def new_feedback_state() -> dict:
    return {"adjustments": {}, "events": 0}


def _clamp_total(adjustments: dict) -> dict:
    total = sum(abs(v) for v in adjustments.values())
    if total <= MAX_TOTAL_ADJUSTMENT or total == 0:
        return adjustments
    scale = MAX_TOTAL_ADJUSTMENT / total
    return {k: round(v * scale, 3) for k, v in adjustments.items()}


def apply_feedback(state: Optional[dict], signal: str,
                   components: Optional[list] = None) -> dict:
    """Return a new state after one feedback signal.

    ``components`` names the fit components the signal speaks to
    (e.g. the strongest components of a role the user liked). With
    none named, the signal is recorded but moves nothing — feedback
    must say what it is about.
    """
    state = state or new_feedback_state()
    adjustments = dict(state.get("adjustments") or {})
    direction = SIGNALS.get(str(signal).strip().lower(), 0)
    if direction:
        for name in components or []:
            value = adjustments.get(name, 0.0) + direction * STEP
            adjustments[name] = round(max(
                -MAX_COMPONENT_ADJUSTMENT,
                min(MAX_COMPONENT_ADJUSTMENT, value)), 3)
    return {"adjustments": _clamp_total(adjustments),
            "events": int(state.get("events") or 0) + 1,
            "last_signal": signal}


def decay_feedback(state: Optional[dict], factor: float = DECAY) -> dict:
    """Fade adjustments toward zero (call weekly, for example)."""
    state = state or new_feedback_state()
    adjustments = {k: round(v * factor, 3)
                   for k, v in (state.get("adjustments") or {}).items()
                   if abs(v * factor) >= 0.05}
    return {"adjustments": adjustments,
            "events": int(state.get("events") or 0)}


def adjustments_for_fit(state: Optional[dict]) -> dict:
    """The bounded adjustments dict fit_breakdown accepts."""
    if not state:
        return {}
    return _clamp_total({
        k: max(-MAX_COMPONENT_ADJUSTMENT,
               min(MAX_COMPONENT_ADJUSTMENT, float(v)))
        for k, v in (state.get("adjustments") or {}).items()})
