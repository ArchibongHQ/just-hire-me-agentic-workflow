"""Inbox status proposals from email evidence, with citation.

Email evidence (the shape the email lane already produces: kind,
company, title, subject, date, snippet, message_id, sender) becomes a
*proposal* to change a tracker status. Proposals never apply
themselves: the user approves a batch by id, and only then are rows
updated. Every proposal carries the verbatim snippet and message id
as its citation, so the user can check the evidence before approving.
"""

from __future__ import annotations

import re

from .reply_classify import classify_reply
from .tracker import can_transition, normalise_status

_KIND_TO_STATUS = {
    "confirmation": "applied",
    "interview_invite": "interview",
    "rejection": "rejected",
}


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def propose_status_updates(evidence, applications) -> list[dict]:
    """Match evidence to tracked applications and propose status moves.

    A proposal needs: a known evidence kind, a company match (and title
    match when the evidence names a title), a verbatim snippet
    citation, and a legal status transition. Anything else is skipped,
    not guessed.
    """
    proposals = []
    for index, item in enumerate(evidence or []):
        proposed = _KIND_TO_STATUS.get(str(item.get("kind") or ""))
        if not proposed or not str(item.get("snippet") or "").strip():
            continue
        for row in applications or []:
            if _norm(item.get("company")) != _norm(row.get("company")) \
                    or not _norm(item.get("company")):
                continue
            if item.get("title") and \
                    _norm(item["title"]) != _norm(row.get("title")):
                continue
            current = normalise_status(row.get("status"))
            if current == proposed or not can_transition(current, proposed):
                continue
            verdict = classify_reply(
                str(item.get("subject") or ""),
                str(item.get("snippet") or ""),
                company=str(row.get("company") or ""),
                title=str(row.get("title") or ""),
                sender=str(item.get("sender") or ""))
            proposals.append({
                "proposal_id": f"inbox-{index}-{row.get('id', row.get('job_id'))}",
                "job_id": row.get("id", row.get("job_id")),
                "company": row.get("company"),
                "title": row.get("title"),
                "current_status": current,
                "proposed_status": proposed,
                "evidence_kind": item.get("kind"),
                "citation": {
                    "snippet": item.get("snippet"),
                    "subject": item.get("subject"),
                    "sender": item.get("sender"),
                    "date": item.get("date"),
                    "message_id": item.get("message_id"),
                },
                "reply_category": verdict.category,
                "reply_tier": verdict.tier,
                "reply_evidence": verdict.evidence,
                # Only the auto tier may ever write a status, and
                # even then only through the approval path below.
                "auto_eligible": verdict.tier == "auto",
                "requires_user_approval": True,
                "applied": False,
            })
            break
    return proposals


def apply_approved_proposals(applications, proposals, approved_ids, *,
                             user_approved=False) -> list[dict]:
    """Apply only the proposals the user approved, by id.

    Returns new row dicts; inputs are not mutated. Refuses outright
    without an explicit user approval flag, a batch is never applied
    silently.
    """
    if user_approved is not True:
        raise ValueError("status proposals need explicit user approval")
    approved = {str(pid) for pid in (approved_ids or [])}
    by_job = {}
    for proposal in proposals or []:
        if str(proposal.get("proposal_id")) in approved:
            by_job[str(proposal.get("job_id"))] = proposal
    updated = []
    for row in applications or []:
        new_row = dict(row)
        proposal = by_job.get(str(row.get("id", row.get("job_id"))))
        if proposal and can_transition(row.get("status"),
                                       proposal["proposed_status"]):
            new_row["status"] = proposal["proposed_status"]
            citation = proposal["citation"]
            note = (f"Status set from email evidence "
                    f"({citation.get('message_id') or 'no message id'}): "
                    f"\"{citation.get('snippet')}\"")
            new_row["notes"] = ((str(row["notes"]) + "\n") if row.get("notes")
                                else "") + note
        updated.append(new_row)
    return updated
