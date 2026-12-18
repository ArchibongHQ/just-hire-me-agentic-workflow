"""Manual create-a-role outreach draft (phase 4).

A weekly, owner-led lane: one draft at a time, built on a stated
hypothesis about a company problem, labelled as synthetic on its
face, and never auto-sent. There is no send path in this module.
"""

from __future__ import annotations

try:
    from jaw_writing.story_bank import Story
except ImportError:  # writing package not on sys.path yet
    import sys
    from pathlib import Path
    _writing = str(Path(__file__).resolve().parents[1] / "writing")
    if _writing not in sys.path:
        sys.path.insert(0, _writing)
    from jaw_writing.story_bank import Story

LABEL = "MANUAL DRAFT - SYNTHETIC HYPOTHESIS - NOT SENT"
WEEKLY_CAP = 1


class GambitError(ValueError):
    pass


def build_gambit(*, company: str, problem_hypothesis: str,
                 stories: list[Story], drafts_this_week: int = 0) -> dict:
    if drafts_this_week >= WEEKLY_CAP:
        raise GambitError(
            "weekly manual outreach cap reached; one draft a week")
    if not problem_hypothesis.strip():
        raise GambitError("a gambit needs a stated problem hypothesis")
    verified = [s for s in stories if s.verified]
    if not verified:
        raise GambitError(
            "no verified story; a gambit needs proof, not invention")
    proof = verified[0]
    body = (
        f"[{LABEL}]\n\n"
        f"Hello {company} team,\n\n"
        f"My hypothesis: {problem_hypothesis.strip()}\n\n"
        f"Relevant proof: {proof.result} "
        f"(source: {proof.source}).\n\n"
        "If that problem is real, I would welcome a short call to "
        "talk through how I would approach it. If it is not, no "
        "follow-up from me.\n\n"
        "[Owner to personalise and send manually, or discard.]"
    )
    return {
        "company": company,
        "label": LABEL,
        "synthetic": True,
        "manual": True,
        "auto_send": False,
        "requires_owner_approval": True,
        "body": body,
    }
