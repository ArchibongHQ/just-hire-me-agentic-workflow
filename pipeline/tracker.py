"""Tracker field expansion spec, status vocabulary, next actions.

This is a spec plus pure helpers: it does not edit the existing state
schema. An integrator maps these fields onto storage; exports and the
UI read the same field list so names never drift.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

# name, type, description. Types: text | number | date | url | bool |
# select | list. ``core`` fields already exist in typical job rows;
# the rest are the expansion.
TRACKER_FIELDS = (
    {"name": "id", "type": "number", "core": True,
     "description": "Stable tracker id."},
    {"name": "company", "type": "text", "core": True,
     "description": "Employer name as posted."},
    {"name": "title", "type": "text", "core": True,
     "description": "Role title as posted."},
    {"name": "status", "type": "select", "core": True,
     "description": "Pipeline status from STATUS_VOCABULARY."},
    {"name": "industry", "type": "text", "core": False,
     "description": "Employer industry, when known."},
    {"name": "role_family", "type": "text", "core": False,
     "description": "Normalised role family for grouping."},
    {"name": "ghost_risk", "type": "select", "core": False,
     "description": "Ghost-job risk: low | medium | high | unknown."},
    {"name": "priority", "type": "select", "core": False,
     "description": "User priority: high | normal | low."},
    {"name": "flag", "type": "text", "core": False,
     "description": "Free-form user flag, e.g. 'referral pending'."},
    {"name": "next_action", "type": "text", "core": False,
     "description": "The single next step, in plain words."},
    {"name": "next_action_date", "type": "date", "core": False,
     "description": "When the next action is due."},
    {"name": "connections", "type": "list", "core": False,
     "description": "Known contacts at the company (names/URLs the "
                    "user recorded)."},
    {"name": "referral_status", "type": "select", "core": False,
     "description": "none | identified | asked | agreed | submitted."},
    {"name": "salary_normalised_amount", "type": "number", "core": False,
     "description": "Salary normalised to the stated period."},
    {"name": "salary_normalised_currency", "type": "text", "core": False,
     "description": "ISO currency of the normalised salary."},
    {"name": "salary_normalised_period", "type": "select", "core": False,
     "description": "hour | month | year."},
    {"name": "application_form", "type": "select", "core": False,
     "description": "How applying works: external_form | email | "
                    "handoff | internal_only. Internal-only on LinkedIn "
                    "means hunt-only: record and stop."},
    {"name": "source", "type": "text", "core": True,
     "description": "Where the role was found."},
    {"name": "job_url", "type": "url", "core": True,
     "description": "Posting URL."},
    {"name": "apply_url", "type": "url", "core": True,
     "description": "External apply URL."},
    {"name": "fit_score", "type": "number", "core": True,
     "description": "Fit score 0-100."},
    {"name": "applied_at", "type": "date", "core": True,
     "description": "Date the application was submitted."},
    {"name": "responded_at", "type": "date", "core": False,
     "description": "Date of first employer response."},
    {"name": "followups_sent", "type": "list", "core": False,
     "description": "Heartbeat stages already sent by the user."},
    {"name": "notes", "type": "text", "core": True,
     "description": "User notes."},
)
TRACKER_FIELD_NAMES = tuple(f["name"] for f in TRACKER_FIELDS)

STATUS_VOCABULARY = (
    "discovered", "filtered", "pending_review", "approved", "tailoring",
    "packet_ready", "awaiting_approval", "queued", "submitting",
    "blocked_needs_user", "applied", "awaiting_response", "responded",
    "screening", "interview", "take_home", "final_interview", "offer",
    "accepted", "rejected", "withdrawn", "ghosted_presumed_closed",
    "skipped",
)
TERMINAL_STATUSES = {"accepted", "rejected", "withdrawn", "skipped",
                     "filtered"}
# Legacy state-store statuses mapped onto the vocabulary.
LEGACY_STATUS_MAP = {"pending": "pending_review", "approved": "approved",
                     "skipped": "skipped", "filtered": "filtered",
                     "applied": "applied"}

_TRANSITIONS = {
    "discovered": {"filtered", "pending_review", "skipped"},
    "pending_review": {"approved", "skipped", "filtered"},
    "approved": {"tailoring", "packet_ready", "withdrawn"},
    "tailoring": {"packet_ready", "blocked_needs_user", "withdrawn"},
    "packet_ready": {"awaiting_approval", "queued", "withdrawn"},
    "awaiting_approval": {"queued", "packet_ready", "withdrawn"},
    "queued": {"submitting", "blocked_needs_user", "withdrawn"},
    "submitting": {"applied", "blocked_needs_user", "queued"},
    "blocked_needs_user": {"queued", "applied", "withdrawn", "skipped"},
    "applied": {"awaiting_response", "responded", "screening",
                "interview", "rejected", "ghosted_presumed_closed",
                "withdrawn"},
    "awaiting_response": {"responded", "screening", "interview",
                          "rejected", "ghosted_presumed_closed",
                          "withdrawn"},
    "responded": {"screening", "interview", "rejected", "withdrawn"},
    "screening": {"interview", "take_home", "rejected", "withdrawn"},
    "interview": {"take_home", "final_interview", "offer", "rejected",
                  "withdrawn"},
    "take_home": {"final_interview", "interview", "offer", "rejected",
                  "withdrawn"},
    "final_interview": {"offer", "rejected", "withdrawn"},
    "offer": {"accepted", "rejected", "withdrawn"},
    "ghosted_presumed_closed": {"responded", "interview", "rejected",
                                "withdrawn"},
}


def normalise_status(status) -> str:
    value = str(status or "").strip().casefold()
    return LEGACY_STATUS_MAP.get(value, value)


def is_valid_status(status) -> bool:
    return normalise_status(status) in STATUS_VOCABULARY


def can_transition(current, proposed) -> bool:
    current, proposed = normalise_status(current), normalise_status(proposed)
    if current == proposed:
        return True
    if current in TERMINAL_STATUSES:
        return False
    return proposed in _TRANSITIONS.get(current, set())


def expand_tracker_row(row: dict) -> dict:
    """Return a row with every tracker field present (None default),
    status normalised, unknown extra keys preserved."""
    expanded = {name: None for name in TRACKER_FIELD_NAMES}
    expanded.update(row or {})
    if expanded.get("status") is not None:
        expanded["status"] = normalise_status(expanded["status"])
    if expanded.get("connections") is None:
        expanded["connections"] = []
    if expanded.get("followups_sent") is None:
        expanded["followups_sent"] = []
    return expanded


def validate_tracker_row(row: dict) -> list[str]:
    problems = []
    if row.get("status") is not None and not is_valid_status(row["status"]):
        problems.append(f"unknown status: {row['status']!r}")
    if row.get("ghost_risk") not in (None, "low", "medium", "high",
                                     "unknown"):
        problems.append(f"unknown ghost_risk: {row['ghost_risk']!r}")
    if row.get("priority") not in (None, "high", "normal", "low"):
        problems.append(f"unknown priority: {row['priority']!r}")
    fit = row.get("fit_score")
    if fit is not None and not 0 <= float(fit) <= 100:
        problems.append("fit_score outside 0-100")
    return problems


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


def suggest_next_action(row: dict, today=None) -> dict:
    """One plain next action with a due date and the reason for it."""
    today_d = _to_date(today) or date.today()
    status = normalise_status(row.get("status"))
    applied = _to_date(row.get("applied_at"))

    def result(action, due, reason, requires_user=True):
        return {"next_action": action,
                "next_action_date": due.isoformat() if due else None,
                "reason": reason, "requires_user": requires_user}

    if row.get("next_action") and _to_date(row.get("next_action_date")) \
            and _to_date(row["next_action_date"]) <= today_d:
        return result(str(row["next_action"]),
                      _to_date(row["next_action_date"]),
                      "user-set next action is due")
    table = {
        "discovered": ("Review fit and approve or skip", today_d),
        "pending_review": ("Approve or skip this role", today_d),
        "approved": ("Tailor the packet", today_d),
        "tailoring": ("Finish the packet and run the checklist", today_d),
        "packet_ready": ("Review and approve the packet", today_d),
        "awaiting_approval": ("Approve the packet to queue the send",
                              today_d),
        "queued": ("Submit the approved application", today_d),
        "submitting": ("Check the submission outcome", today_d),
        "blocked_needs_user": ("Resolve the blocker named on the card",
                               today_d),
        "responded": ("Reply to the employer", today_d),
        "screening": ("Prepare for the screening call", today_d),
        "interview": ("Prepare the interview pack; send thank-you after",
                      today_d),
        "take_home": ("Review take-home guardrails before starting",
                      today_d),
        "final_interview": ("Prepare for the final interview", today_d),
        "offer": ("Review the offer terms before deciding", today_d),
        "ghosted_presumed_closed": ("Confirm closure or revive", today_d),
    }
    if status in ("applied", "awaiting_response") and applied:
        for days, label in ((7, "Send the day-7 follow-up draft"),
                            (14, "Send the day-14 follow-up draft"),
                            (21, "Decide: final nudge or presumed closed")):
            due = applied + timedelta(days=days)
            stage = {7: "day7_nudge", 14: "day14_nudge",
                     21: "day21_close_proposal"}[days]
            if stage not in (row.get("followups_sent") or []):
                return result(label, due,
                              f"heartbeat day {days} after applying")
        return result("No follow-up left; confirm closure", today_d,
                      "heartbeat complete")
    if status in table:
        action, due = table[status]
        return result(action, due, f"status is {status}")
    if status in TERMINAL_STATUSES:
        return result("None - closed", None, f"status is {status}",
                      requires_user=False)
    return result("Review this row", today_d, "status needs a human look")
