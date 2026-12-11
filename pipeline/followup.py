"""Follow-up heartbeat (day 7 / 14 / 21) and thank-you drafts.

Drafts only. Nothing in this module sends, schedules a send, or closes
an application: every item is a draft or a proposal for the user to
approve. The day-21 step proposes marking a silent application
presumed closed; the user decides.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

HEARTBEAT_DAYS = (7, 14, 21)

def _writing_pass(text, kind="prose", master=None):
    """Mandatory humanizer plus unslop pass. U+2014 count ends at zero."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master)

_SILENT_STATUSES = {"applied", "awaiting_response", "submitted"}
_ANSWERED_STATUSES = {"responded", "screening", "interview", "take_home",
                      "final_interview", "offer", "accepted", "rejected",
                      "withdrawn", "ghosted_presumed_closed"}


def _to_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


@dataclass
class FollowUpItem:
    job_id: object
    kind: str            # day7_nudge | day14_nudge | day21_close_proposal
    due_date: str
    draft_subject: str
    draft_body: str
    requires_user_approval: bool = True
    sendable: bool = False   # drafts only; a send path must re-approve

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def _draft(application: dict, kind: str, applied: date) -> tuple[str, str]:
    title = application.get("title") or "the role"
    company = application.get("company") or "your company"
    name = application.get("candidate_name") or "[your name]"
    if kind == "day21_close_proposal":
        return (f"Following up: {title} application",
                f"Dear {company} hiring team,\n\n"
                f"I applied for the {title} role on {applied.isoformat()} "
                f"and wanted to check whether the role is still open. "
                f"If it has been filled, no reply is needed.\n\n"
                f"Kind regards,\n{name}")
    opener = ("I wanted to follow up on" if kind == "day7_nudge"
              else "Following up again on")
    return (f"Following up: {title} application",
            f"Dear {company} hiring team,\n\n"
            f"{opener} my application for the {title} role, sent on "
            f"{applied.isoformat()}. I remain interested and would "
            f"welcome a conversation.\n\nKind regards,\n{name}")


def schedule_followups(application: dict) -> list[FollowUpItem]:
    """The full heartbeat for one application (empty once answered)."""
    status = str(application.get("status") or "").casefold()
    if status in _ANSWERED_STATUSES or status not in _SILENT_STATUSES:
        return []
    applied = _to_date(application.get("applied_at")
                       or application.get("applied_date"))
    if applied is None:
        return []
    kinds = {7: "day7_nudge", 14: "day14_nudge",
             21: "day21_close_proposal"}
    items = []
    for days in HEARTBEAT_DAYS:
        subject, body = _draft(application, kinds[days], applied)
        subject = _writing_pass(subject, kind="ui")["text"]
        body = _writing_pass(body, kind="prose")["text"]
        items.append(FollowUpItem(
            job_id=application.get("id", application.get("job_id")),
            kind=kinds[days],
            due_date=(applied + timedelta(days=days)).isoformat(),
            draft_subject=subject, draft_body=body))
    return items


def due_followups(applications, today=None) -> list[FollowUpItem]:
    """Heartbeat items due on or before ``today``, latest stage only
    per application (a day-21 proposal supersedes earlier nudges)."""
    today_d = _to_date(today) or date.today()
    due = []
    for application in applications or []:
        items = [i for i in schedule_followups(application)
                 if _to_date(i.due_date) <= today_d]
        sent = {str(s) for s in application.get("followups_sent") or []}
        items = [i for i in items if i.kind not in sent]
        if items:
            due.append(items[-1])
    return sorted(due, key=lambda i: i.due_date)


def thank_you_draft(application: dict, *, interviewer_name=None,
                    interview_date=None, topics=None) -> dict:
    """Interview thank-you draft from supplied facts only."""
    title = application.get("title") or "the role"
    company = application.get("company") or "your company"
    name = application.get("candidate_name") or "[your name]"
    greeting = (f"Dear {interviewer_name}," if interviewer_name
                else f"Dear {company} team,")
    when = f" on {_to_date(interview_date).isoformat()}" \
        if interview_date else ""
    lines = [greeting, "",
             f"Thank you for speaking with me{when} about the {title} "
             f"role at {company}."]
    for topic in topics or []:
        lines.append(f"I enjoyed discussing {topic}.")
    lines += ["", "I remain very interested in the role and would "
                  "welcome next steps.", "", "Kind regards,", name]
    return {"subject": _writing_pass(
                f"Thank you: {title} interview", kind="ui")["text"],
            "body": _writing_pass("\n".join(lines),
                                  kind="prose")["text"],
            "requires_user_approval": True, "sendable": False}
