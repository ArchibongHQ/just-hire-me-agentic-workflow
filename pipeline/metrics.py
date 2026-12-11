"""Funnel metrics aggregation and the weekly review report.

Counts come only from the rows passed in. Rates with a zero
denominator are None, never dressed up as 0% or 100%.
"""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from statistics import median

def _writing_pass(text, kind="prose", master=None, voice_sample=None):
    """Mandatory humanizer plus unslop pass. Banned dash counts zero."""
    import sys
    from pathlib import Path
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master,
                                  voice_sample=voice_sample)

_APPLIED = {"applied", "awaiting_response", "responded", "screening",
            "interview", "take_home", "final_interview", "offer",
            "accepted", "rejected", "ghosted_presumed_closed"}
_RESPONDED = {"responded", "screening", "interview", "take_home",
              "final_interview", "offer", "accepted", "rejected"}
_INTERVIEW = {"interview", "take_home", "final_interview", "offer",
              "accepted"}
_OFFER = {"offer", "accepted"}


def _status(row) -> str:
    return str(row.get("status") or "unknown").casefold()


def _rate(numerator, denominator):
    return round(numerator / denominator, 4) if denominator else None


def _to_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _fit_band(row) -> str:
    fit = row.get("fit_score")
    if fit is None:
        return "unknown"
    fit = float(fit)
    for low, label in ((90, "90+"), (80, "80-89"), (70, "70-79"),
                       (60, "60-69")):
        if fit >= low:
            return label
    return "below 60"


def funnel_metrics(applications) -> dict:
    rows = list(applications or [])
    by_status = Counter(_status(r) for r in rows)
    applied = sum(1 for r in rows if _status(r) in _APPLIED)
    responded = sum(1 for r in rows if _status(r) in _RESPONDED)
    interviews = sum(1 for r in rows if _status(r) in _INTERVIEW)
    offers = sum(1 for r in rows if _status(r) in _OFFER)
    response_days = []
    for row in rows:
        applied_on = _to_date(row.get("applied_at"))
        responded_on = _to_date(row.get("responded_at")
                                or row.get("response_date"))
        if applied_on and responded_on and responded_on >= applied_on:
            response_days.append((responded_on - applied_on).days)
    return {
        "total_tracked": len(rows),
        "by_status": dict(sorted(by_status.items())),
        "applied": applied,
        "responded": responded,
        "interviews": interviews,
        "offers": offers,
        "rejections": by_status.get("rejected", 0),
        "presumed_closed": by_status.get("ghosted_presumed_closed", 0),
        "response_rate": _rate(responded, applied),
        "interview_rate": _rate(interviews, applied),
        "offer_rate": _rate(offers, applied),
        "median_days_to_response": (median(response_days)
                                    if response_days else None),
        "by_source": dict(sorted(Counter(
            str(r.get("source") or "unknown") for r in rows).items())),
        "by_fit_band": dict(sorted(Counter(
            _fit_band(r) for r in rows).items())),
    }


def weekly_review(applications, *, week_start, week_end) -> dict:
    """Weekly review: the week's numbers plus plain next actions.

    Returns {"metrics": all-time funnel, "week": {...},
    "markdown": str}. Actions are derived from the counts shown.
    """
    rows = list(applications or [])
    start, end = _to_date(week_start), _to_date(week_end)
    if start is None or end is None or end < start:
        raise ValueError("week_start/week_end must be a valid date range")
    in_week = lambda value: (d := _to_date(value)) is not None \
        and start <= d <= end
    week = {
        "applied": sum(1 for r in rows if in_week(r.get("applied_at"))),
        "responded": sum(1 for r in rows if in_week(r.get("responded_at"))),
        "interviews": sum(1 for r in rows
                          if in_week(r.get("interview_at"))),
        "offers": sum(1 for r in rows if in_week(r.get("offer_at"))),
        "rejections": sum(1 for r in rows if in_week(r.get("rejected_at"))),
    }
    metrics = funnel_metrics(rows)
    actions = []
    if week["applied"] == 0:
        actions.append("No applications sent this week: check the "
                       "approval queue and hunt cadence.")
    if metrics["applied"] and metrics["response_rate"] is not None \
            and metrics["response_rate"] < 0.1:
        actions.append("Response rate under 10%: review fit targeting "
                       "and packet quality before raising volume.")
    if metrics["presumed_closed"]:
        actions.append(f"{metrics['presumed_closed']} application(s) "
                       "presumed closed after silence: confirm or "
                       "revive each one.")
    if not actions:
        actions.append("Keep the cadence; review fit bands and sources "
                       "for where responses actually come from.")

    def pct(value):
        return "n/a" if value is None else f"{value:.0%}"

    lines = [
        f"# Weekly review {start.isoformat()} to {end.isoformat()}",
        "",
        "## This week",
        f"- Applied: {week['applied']}",
        f"- Responses: {week['responded']}",
        f"- Interviews: {week['interviews']}",
        f"- Offers: {week['offers']}",
        f"- Rejections: {week['rejections']}",
        "",
        "## Funnel so far",
        f"- Tracked: {metrics['total_tracked']}; applied: "
        f"{metrics['applied']}; responded: {metrics['responded']} "
        f"({pct(metrics['response_rate'])}); interviews: "
        f"{metrics['interviews']} ({pct(metrics['interview_rate'])}); "
        f"offers: {metrics['offers']} ({pct(metrics['offer_rate'])})",
        f"- Median days to response: "
        f"{metrics['median_days_to_response'] if metrics['median_days_to_response'] is not None else 'n/a'}",
        "",
        "## Next actions",
        *[f"- {action}" for action in actions],
    ]
    markdown = _writing_pass("\n".join(lines) + "\n",
                             kind="digest")["text"]
    actions = [_writing_pass(a, kind="digest")["text"] for a in actions]
    return {"metrics": metrics, "week": week, "next_actions": actions,
            "markdown": markdown}
