"""Interview preparation pack (phase 4).

Deterministic scaffold from the role text and verified stories.
It prepares the owner; it sends nothing and books nothing.
"""

from __future__ import annotations

import re

try:
    from jaw_writing.story_bank import Story
except ImportError:  # writing package not on sys.path yet
    import sys
    from pathlib import Path
    _writing = str(Path(__file__).resolve().parents[1] / "writing")
    if _writing not in sys.path:
        sys.path.insert(0, _writing)
    from jaw_writing.story_bank import Story

BEHAVIOURAL = (
    "Tell me about a hard problem you owned end to end.",
    "Tell me about a decision you made with incomplete data.",
    "Tell me about a time you disagreed with a stakeholder.",
    "Tell me about work that failed and what changed after.",
)
QUESTIONS_TO_ASK = (
    "What does success look like in the first ninety days?",
    "Which problem would this role solve first, and why now?",
    "How is the team structured, and where does this role sit?",
    "What has made people succeed or struggle in this role before?",
)
LOGISTICS = (
    "confirm time, time zone, link or address, and interviewer names",
    "test camera, microphone, and a backup connection",
    "keep the master CV and this pack open, not on screen share",
    "plan a thank-you note; sending it stays an owner action",
)


def _keywords(role_text: str, limit: int = 6) -> list[str]:
    stop = {"the", "and", "for", "with", "you", "our", "will", "role",
            "team", "work", "have", "this", "that", "from", "are"}
    words = re.findall(r"[a-z][a-z\-]{3,}", (role_text or "").lower())
    ranked = sorted({w for w in words if w not in stop},
                    key=lambda w: (-words.count(w), w))
    return ranked[:limit]


def build_pack(*, company: str, title: str, role_text: str = "",
               stories: list[Story] | None = None,
               stage: str = "first") -> dict:
    verified = [s for s in (stories or []) if s.verified]
    story_map = []
    for index, question in enumerate(BEHAVIOURAL):
        story = verified[index % len(verified)] if verified else None
        story_map.append({
            "question": question,
            "story": story.title if story else None,
            "provenance": story.source if story else None,
            "gap": None if story else "no verified story yet; prepare one",
        })
    keywords = _keywords(role_text)
    return {
        "company": company, "title": title, "stage": stage,
        "behavioural": story_map,
        "role_craft_questions": [
            f"How would you approach {word} in this role?"
            for word in keywords],
        "questions_to_ask": list(QUESTIONS_TO_ASK),
        "logistics": list(LOGISTICS),
        "red_flags_to_probe": [
            "vague success measures", "unexplained team churn",
            "role scope that changes between conversations"],
        "send_policy": "hold",
        "note": "preparation only; nothing is sent or booked by this pack",
    }
