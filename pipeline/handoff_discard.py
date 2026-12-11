"""Needs-handoff roles are discarded, not parked (v0.4.6 addendum).

A role that ends in a handoff outcome (the user would have to submit
it by hand, a CAPTCHA stopped the send, the site needs a human) is
discarded at once:

- It leaves every active queue (approval, tailoring, ready, heal,
  blocked). Nothing waits on it and nothing retries it.
- The record is kept, with the discard reason in the tracker fields
  and the event history, so the user can always see why it went.
- It is never resubmitted and never counted in sitting totals. A
  later hunt that finds the same role again merges into the
  discarded record; it does not resurrect it.
- Every handoff discard is named, with its reason, in the digest.

Classification of roles already sitting in needs-handoff on a live
board is board-side work. This module is the mechanism every surface
shares, plus the guards that keep a discarded role out for good.

Pure functions over plain dicts. No network, no state.
"""

from __future__ import annotations

from datetime import datetime, timezone

# Outcomes that mean "a human would have to do this by hand". Any of
# these, from a runner, a tier decision, or an agent report, discards
# the role. Ordinary blocked/failed outcomes are not here: those may
# heal or retry once under the existing rules.
HANDOFF_OUTCOMES = (
    "needs_handoff",
    "handoff",
    "manual_handoff",
    "needs_user_handoff",
    "captcha",
    "captcha_stop",
    "human_verification",
    # Runner spellings for the same wall: a human would have to
    # take over the submission by hand.
    "needs_user",
    "blocked_login",
    "login_wall",
)

DISCARDED_STATUS = "discarded"
DISCARD_SOURCE_HANDOFF = "handoff"

# Stages that count as active work in a sitting. Discarded, applied,
# skipped and filtered roles never count.
ACTIVE_STAGES = (
    "awaiting_approval", "manual_browse", "approved",
    "awaiting_tailoring", "packet_ready", "packet_approved",
    "ready_to_submit", "submitting", "blocked", "failed",
    "needs_handoff",
)


def _now_iso(now=None):
    if now is None:
        return datetime.now(timezone.utc).isoformat()
    if isinstance(now, datetime):
        dt = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    return str(now)


def normalise_outcome(outcome) -> str:
    return str(outcome or "").strip().lower().replace("-", "_") \
        .replace(" ", "_")


def is_handoff_outcome(outcome) -> bool:
    text = normalise_outcome(outcome)
    if text in HANDOFF_OUTCOMES:
        return True
    # Runner spellings such as blocked_captcha or needs_handoff_login.
    return any(text.startswith(name + "_") or text.endswith("_" + name)
               for name in HANDOFF_OUTCOMES)


def job_stage(job) -> str:
    job = job or {}
    return str(job.get("workflow_stage") or job.get("workflowStage")
               or job.get("status") or "")


def is_discarded(job) -> bool:
    job = job or {}
    return (str(job.get("status") or "") == DISCARDED_STATUS
            or job_stage(job) == DISCARDED_STATUS
            or bool(job.get("discarded_at") or job.get("discardedAt")))


def discard_for_handoff(job, reason="", *, outcome="needs_handoff",
                        now=None) -> dict:
    """Return a discarded copy of ``job``. The input is not mutated.

    The reason lands in the tracker fields (latest word, blocked
    reason, discard reason) so every surface that reads the row shows
    why the role went. Idempotent: discarding an already discarded
    role keeps the first reason and timestamp.
    """
    out = dict(job or {})
    if is_discarded(out):
        return out
    reason_text = str(reason or "").strip() or (
        f"handoff outcome: {normalise_outcome(outcome) or 'needs_handoff'}")
    stamp = _now_iso(now)
    out["status"] = DISCARDED_STATUS
    out["workflow_stage"] = DISCARDED_STATUS
    out["discard_reason"] = reason_text
    out["discard_source"] = DISCARD_SOURCE_HANDOFF
    out["discarded_at"] = stamp
    out["submission_outcome"] = "discarded_handoff"
    out["blocked_reason"] = reason_text
    out["latest_word"] = f"Discarded, needs handoff: {reason_text}"
    out["latest_word_date"] = stamp[:10]
    out["flag"] = out.get("flag") or "discarded_handoff"
    return out


def apply_handoff_outcome(job, outcome, reason="", *, now=None):
    """Apply a submission outcome. Returns (job, discarded, event).

    A handoff outcome discards. Any other outcome returns the job
    unchanged with ``discarded`` False and no event, so callers keep
    their existing blocked/failed handling.
    """
    if not is_handoff_outcome(outcome):
        return dict(job or {}), False, None
    if is_discarded(job):
        return dict(job or {}), True, None
    discarded = discard_for_handoff(job, reason, outcome=outcome, now=now)
    event = {
        "type": "handoff_discarded",
        "job_id": discarded.get("id"),
        "message": digest_line(discarded),
        "metadata": {
            "outcome": normalise_outcome(outcome),
            "reason": discarded["discard_reason"],
            "discarded_at": discarded["discarded_at"],
            "source": DISCARD_SOURCE_HANDOFF,
        },
    }
    return discarded, True, event


def digest_line(job) -> str:
    """One digest line naming the discarded role and its reason."""
    job = job or {}
    title = str(job.get("title") or job.get("role") or "role").strip()
    company = str(job.get("company") or "").strip()
    where = f"{title} at {company}" if company else title
    reason = str(job.get("discard_reason") or job.get("blocked_reason")
                 or "needs handoff").strip()
    return f"Discarded (needs handoff): {where}. Reason: {reason}"


def digest_lines(jobs) -> list:
    """Digest lines for every discarded role in ``jobs``."""
    return [digest_line(j) for j in jobs or [] if is_discarded(j)]


def in_active_queue(job) -> bool:
    if is_discarded(job):
        return False
    return job_stage(job) in ACTIVE_STAGES


def sitting_totals(jobs) -> dict:
    """Counts for one sitting. Discarded roles never count.

    ``active_total`` is the headline: roles still in a queue the
    user or the pipeline will act on. Discarded and applied are
    reported beside it, never inside it.
    """
    jobs = list(jobs or [])
    by_stage = {}
    for job in jobs:
        if is_discarded(job):
            continue
        stage = job_stage(job)
        if stage in ACTIVE_STAGES:
            by_stage[stage] = by_stage.get(stage, 0) + 1
    return {
        "active_total": sum(by_stage.values()),
        "by_stage": by_stage,
        "discarded_total": sum(1 for j in jobs if is_discarded(j)),
        "applied_total": sum(
            1 for j in jobs
            if not is_discarded(j)
            and str(j.get("status") or "") == "applied"),
        "why": "Discarded needs-handoff roles are out of every "
               "active queue and never counted in sitting totals. "
               "Their records stay, with the reason.",
    }


class DiscardedRoleError(RuntimeError):
    """Raised when discarded work is offered for tailoring or sending."""


def assert_not_discarded(job, action="submit") -> None:
    if is_discarded(job):
        raise DiscardedRoleError(
            f"job {(job or {}).get('id')} was discarded (needs "
            f"handoff: {(job or {}).get('discard_reason') or 'no reason recorded'}). "
            f"Discarded roles are never resubmitted; {action} refused.")
