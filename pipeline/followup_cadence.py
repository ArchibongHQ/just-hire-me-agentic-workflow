"""Follow-up cadence (phase 3).

Aligns with the existing draft rules instead of replacing them:
a quiet reminder at day 7, the first draft at day 10, the second
at day 17, and never more than two drafts per application.

Send policy is conservative by default. Nothing here sends mail.
The first template is only marked auto-eligible when the owner has
explicitly enabled that option; the second template and every
interview-stage follow-up are always held for the owner.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

STOP_STATUSES = ("Rejected", "Offer", "Withdrawn")
MAX_DRAFTS = 2


@dataclass(frozen=True)
class CadenceStep:
    day: int
    kind: str  # reminder / draft_1 / draft_2
    policy: str  # digest_only / auto_if_enabled / hold


CADENCE = (
    CadenceStep(7, "reminder", "digest_only"),
    CadenceStep(10, "draft_1", "auto_if_enabled"),
    CadenceStep(17, "draft_2", "hold"),
)


@dataclass
class CadenceDecision:
    due: bool
    step: CadenceStep | None
    due_date: str
    send_policy: str  # never / auto / hold / digest_only
    reason: str


def next_step(*, date_applied: date, today: date, status: str,
              drafts_created: int, replied: bool = False,
              auto_send_first: bool = False) -> CadenceDecision:
    """The next cadence action for one application, or why none."""
    if replied:
        return CadenceDecision(False, None, "", "never",
                               "employer replied; cadence stops")
    if status in STOP_STATUSES:
        return CadenceDecision(False, None, "", "never",
                               f"status {status}; cadence stops")
    if status == "Interview":
        return CadenceDecision(False, None, "", "hold",
                               "interview stage follow-up is owner held")
    if status != "Submitted":
        return CadenceDecision(False, None, "", "never",
                               f"status {status} is not in cadence")
    if drafts_created >= MAX_DRAFTS:
        return CadenceDecision(False, None, "", "never",
                               "two draft cap reached")
    elapsed = (today - date_applied).days
    for step in CADENCE:
        if step.kind == "reminder" and (drafts_created > 0 or elapsed >= 10):
            continue  # the day 10 draft supersedes the reminder
        if step.kind == "draft_1" and drafts_created >= 1:
            continue
        if step.kind == "draft_2" and drafts_created < 1:
            continue
        due_date = date_applied + timedelta(days=step.day)
        if elapsed < step.day:
            return CadenceDecision(False, step, due_date.isoformat(),
                                   "hold", f"due on {due_date.isoformat()}")
        if step.policy == "auto_if_enabled":
            policy = "auto" if auto_send_first else "hold"
            reason = ("owner enabled first template auto-send"
                      if auto_send_first else
                      "first template held; auto-send not enabled")
        elif step.policy == "digest_only":
            policy, reason = "digest_only", "quiet reminder, no draft yet"
        else:
            policy, reason = "hold", "second template always owner held"
        return CadenceDecision(True, step, due_date.isoformat(),
                               policy, reason)
    return CadenceDecision(False, None, "", "never", "cadence complete")
