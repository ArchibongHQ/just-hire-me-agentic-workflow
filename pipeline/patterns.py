"""Outcome patterns per channel and score calibration (phase 3).

Advisory only. Nothing in this module changes a score, a gate, or
a status. It reports what happened, with sample sizes attached, so
a human can decide whether a channel or a score band deserves a
second look. Small samples are labelled, never dressed up.
"""

from __future__ import annotations

MIN_CHANNEL_SAMPLE = 10
MIN_CALIBRATION_SAMPLE = 20
POSITIVE = ("Interview", "Offer")
REPLIED = ("Interview", "Offer", "Rejected")


def channel_patterns(rows: list[dict]) -> list[dict]:
    """Per source channel: volume, reply rate, interview rate.

    Rows are tracker-shaped dicts with ``source`` and ``status``.
    """
    buckets: dict[str, list[dict]] = {}
    for row in rows:
        buckets.setdefault(str(row.get("source") or "unknown"), []).append(row)
    report = []
    for channel in sorted(buckets):
        items = buckets[channel]
        n = len(items)
        replied = sum(1 for r in items if r.get("status") in REPLIED)
        positive = sum(1 for r in items if r.get("status") in POSITIVE)
        enough = n >= MIN_CHANNEL_SAMPLE
        report.append({
            "channel": channel,
            "applications": n,
            "reply_rate": round(replied / n, 3) if n else 0.0,
            "interview_rate": round(positive / n, 3) if n else 0.0,
            "sufficient_data": enough,
            "advisory": (
                "compare against other channels before changing effort"
                if enough else
                f"only {n} applications; too few to judge this channel"),
        })
    return report


def calibrate(rows: list[dict]) -> dict:
    """Predicted fit band against observed interview-or-better rate.

    Rows carry ``fit_score`` (0 to 100) and ``status``. The result
    is a report, not a new scoring rule: ``mutates_scores`` is
    always False and any suggested change needs owner approval.
    """
    bands = ((60, 69), (70, 79), (80, 89), (90, 100))
    out = []
    for low, high in bands:
        items = [r for r in rows
                 if isinstance(r.get("fit_score"), (int, float))
                 and low <= r["fit_score"] <= high]
        n = len(items)
        observed = (sum(1 for r in items if r.get("status") in POSITIVE) / n
                    if n else 0.0)
        predicted = ((low + high) / 2) / 100
        delta = round(observed - predicted, 3)
        enough = n >= MIN_CALIBRATION_SAMPLE
        if not enough:
            note = f"only {n} scored outcomes; keep collecting"
        elif delta <= -0.15:
            note = "band overstates outcomes; owner may review the fit bar"
        elif delta >= 0.15:
            note = "band understates outcomes; owner may review the fit bar"
        else:
            note = "band is roughly honest"
        out.append({
            "band": f"{low}-{high}", "n": n,
            "predicted": round(predicted, 3),
            "observed_interview_rate": round(observed, 3),
            "delta": delta, "sufficient_data": enough, "advisory": note,
        })
    return {"bands": out, "advisory_only": True, "mutates_scores": False}
