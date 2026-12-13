"""Digest builder: configurable 1-5 digests per day, templated.

Pure functions: the integrator decides delivery (email, chat, file).
The digest never approves or sends anything; it only reports state and
points at what needs the user's decision.
"""
from __future__ import annotations

from dataclasses import dataclass
from string import Template

from .mcp_extras import get_pending_approvals, get_tracker_summary, stage_of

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


DEFAULT_TEMPLATE = Template(
    "$headline\n\n"
    "Awaiting your approval: $pending_roles role(s); "
    "packets awaiting review: $pending_packets.\n"
    "New since last digest: $new_roles. Applied so far: $applied "
    "(responses: $responses).\n\n"
    "$top_roles\n"
    "$followups\n"
    "$discarded\n"
    "Nothing is sent without your approval, or your "
    "automatic-applications preset when you have switched it on."
)


@dataclass
class DigestConfig:
    per_day: int = 1                 # 1..5, user-configured
    start_hour: int = 8              # first digest, local time
    end_hour: int = 20               # last digest, local time
    template: str = ""               # optional $placeholder template

    def validate(self):
        errors = []
        if not 1 <= int(self.per_day) <= 5:
            errors.append("digests per day must be between 1 and 5")
        if not (0 <= self.start_hour <= 23 and 0 <= self.end_hour <= 23):
            errors.append("digest hours must be 0-23")
        if self.end_hour < self.start_hour:
            errors.append("end_hour must not be before start_hour")
        return errors

    def schedule(self):
        """Local 'HH:MM' times spread evenly across the waking window."""
        errors = self.validate()
        if errors:
            raise ValueError("; ".join(errors))
        n = int(self.per_day)
        if n == 1:
            minutes = [self.start_hour * 60]
        else:
            span = (self.end_hour - self.start_hour) * 60
            minutes = [self.start_hour * 60 + round(span * i / (n - 1))
                       for i in range(n)]
        return [f"{m // 60:02d}:{m % 60:02d}" for m in minutes]

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(per_day=int(data.get("per_day", 1)),
                   start_hour=int(data.get("start_hour", 8)),
                   end_hour=int(data.get("end_hour", 20)),
                   template=str(data.get("template") or ""))


def build_digest(jobs, packets=None, config=None, since=None, now=None,
                 headline="Job search digest", missed_hunts=None,
                 cost_line=""):
    """Build one digest. ``since`` (ISO str) bounds the 'new' count."""
    jobs = jobs or []
    config = config or DigestConfig()
    pending = get_pending_approvals(jobs, packets)
    summary = get_tracker_summary(jobs, now=now)
    new_roles = sum(1 for j in jobs
                    if since and str(j.get("discovered_at") or "") > since)
    if not since:
        new_roles = sum(1 for j in jobs
                        if stage_of(j) in ("awaiting_approval",
                                           "manual_browse"))
    top = pending["roles_awaiting_approval"][:5]
    top_roles = ("Top roles awaiting your decision:\n" + "\n".join(
        f"- {r['title'] or 'Untitled'} at {r['company'] or 'unknown'}"
        + (f" (fit {r['fit_score']})" if r["fit_score"] is not None else "")
        for r in top)) if top else "No roles are awaiting your decision."
    discarded = [j for j in jobs if stage_of(j) == "discarded"]
    discarded_text = ("\n".join(
        "Discarded (needs handoff): "
        f"{j.get('title') or j.get('role') or 'role'} at "
        f"{j.get('company') or 'company'}. Reason: "
        f"{j.get('discard_reason') or j.get('blocked_reason') or 'needs handoff'}"
        for j in discarded)
        if discarded else "No discarded needs-handoff roles.")
    due = [j for j in jobs if j.get("follow_up_date")
           and stage_of(j) in ("applied", "responded")]
    followups = (f"Follow-ups on the list: {len(due)}."
                 if due else "No follow-ups due.")
    values = {
        "headline": headline,
        "pending_roles": pending["counts"]["roles"],
        "pending_packets": pending["counts"]["packets"],
        "new_roles": new_roles,
        "applied": summary["applied"],
        "responses": summary["responses"],
        "top_roles": top_roles,
        "followups": followups,
        "discarded": discarded_text,
        "discarded_count": len(discarded),
    }
    template = Template(config.template) if config.template \
        else DEFAULT_TEMPLATE
    text = template.safe_substitute(values)
    moment = now
    if isinstance(moment, str):
        from datetime import datetime
        try:
            moment = datetime.fromisoformat(moment)
        except ValueError:
            moment = None
    if moment is not None and moment.weekday() == 4:
        text += ("\n\nFriday review, three questions:\n"
                 "1. Which roles did you skip this week, and why?\n"
                 "2. Which replies arrived?\n"
                 "3. What should change next week: sources, fit bar, "
                 "or materials?")
    if cost_line:
        text += "\n\n" + cost_line
    if missed_hunts:
        text += ("\n\nHunts missed today: "
                 + ", ".join(missed_hunts)
                 + ". One catch-up hunt runs at next start, inside "
                   "source rate caps.")
    # Mandatory writing pass on every digest, custom templates included.
    text = _writing_pass(text, kind="digest")["text"]
    subject = _writing_pass(
        f"{headline}: {values['pending_roles']} awaiting approval",
        kind="ui")["text"]
    return {"subject": subject,
            "text": text, "values": values,
            "schedule": config.schedule(),
            "per_day": int(config.per_day)}
