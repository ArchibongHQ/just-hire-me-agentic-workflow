"""Volume cap by fit, and outcome tracking.

Applying to everything dilutes quality and burns the user's review
time. Selection takes the best-fitting roles first under a daily
cap, with optional per-band caps (for example, few stretch roles)
and a per-company cap. Everything not selected is returned as
deferred with a reason — capped roles wait, they do not vanish.

Outcome tracking summarises what happened by fit band and channel,
so caps and weights can be tuned from evidence.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Optional

DEFAULT_DAILY_CAP = 20


def select_by_fit(scored: list, config: Optional[dict] = None) -> dict:
    """Pick today's roles from scored entries.

    Each entry needs ``fit_score`` (or ``fit``/``score``) and may
    carry ``band``, ``company`` and ``age_days``. Config:
    ``daily_cap``, ``min_fit``, ``band_caps`` ({band: max}),
    ``per_company_cap``. Ordering: fit desc, then fresher first.
    """
    config = config or {}
    daily_cap = int(config.get("daily_cap", DEFAULT_DAILY_CAP))
    min_fit = float(config.get("min_fit", 0))
    band_caps = dict(config.get("band_caps") or {})
    per_company = config.get("per_company_cap")

    def fit_of(entry: dict) -> float:
        for key in ("fit_score", "fit", "score"):
            value = entry.get(key)
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, dict) and isinstance(
                    value.get("score"), (int, float)):
                return float(value["score"])
        return 0.0

    ordered = sorted(
        scored or [],
        key=lambda e: (-fit_of(e),
                       e.get("age_days") if isinstance(
                           e.get("age_days"), (int, float)) else 9999))
    selected, deferred = [], []
    band_counts: Counter = Counter()
    company_counts: Counter = Counter()
    for entry in ordered:
        fit = fit_of(entry)
        band = entry.get("band") or "unknown"
        company = str(entry.get("company") or "").strip().lower()
        if fit < min_fit:
            reason = f"fit {fit:g} below minimum {min_fit:g}"
        elif len(selected) >= daily_cap:
            reason = f"daily cap {daily_cap} reached"
        elif band in band_caps and band_counts[band] >= int(band_caps[band]):
            reason = f"band cap for {band} reached"
        elif per_company and company and \
                company_counts[company] >= int(per_company):
            reason = f"per-company cap {per_company} reached"
        else:
            selected.append(entry)
            band_counts[band] += 1
            if company:
                company_counts[company] += 1
            continue
        deferred.append({"entry": entry, "reason": reason})
    return {"selected": selected, "deferred": deferred,
            "daily_cap": daily_cap}


def outcome_summary(records: list) -> dict:
    """Response/interview/offer rates by fit band and channel.

    Records carry ``band``, ``channel`` and ``outcome`` (one of
    applied, response, interview, offer, rejection, no_response).
    Rates are over applied-or-later records; empty groups report
    counts with None rates instead of dividing by zero.
    """
    def summarise(key: str) -> dict:
        groups: dict = defaultdict(Counter)
        for record in records or []:
            groups[str(record.get(key) or "unknown")][
                str(record.get("outcome") or "applied")] += 1
        out = {}
        for name, counts in sorted(groups.items()):
            total = sum(counts.values())
            responded = sum(counts[o] for o in
                            ("response", "interview", "offer"))
            out[name] = {
                "total": total, "counts": dict(counts),
                "response_rate": round(responded / total, 3) if total else None,
                "interview_rate": round(counts["interview"] / total, 3)
                if total else None,
                "offer_rate": round(counts["offer"] / total, 3)
                if total else None,
            }
        return out

    return {"by_band": summarise("band"),
            "by_channel": summarise("channel"),
            "total_records": len(records or [])}
