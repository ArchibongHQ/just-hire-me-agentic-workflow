"""Cover letter angle prompts (phase 4).

Angles feed the existing template bank; they do not replace the
master cover and they never invent facts. A brief is built only
from verified story bank entries, carries a one-page word budget,
and refuses to build when no verified story exists.
"""

from __future__ import annotations

from .story_bank import Story

ONE_PAGE_WORDS = 350

ANGLES = {
    "problem_first": {
        "prompt": "Open on the problem this role exists to solve, then "
                  "show one verified result that speaks to it.",
        "signals": ("challenge", "problem", "fix", "turnaround", "rebuild"),
    },
    "proof_first": {
        "prompt": "Open on the strongest verified result, then connect "
                  "it to the first ninety days of this role.",
        "signals": ("growth", "scale", "revenue", "launch", "ship"),
    },
    "mission_fit": {
        "prompt": "Open on why this company, in specific terms, then "
                  "one verified story that proves the fit is real.",
        "signals": ("mission", "community", "access", "impact", "serve"),
    },
    "craft": {
        "prompt": "Open on how the work is done well here, then a "
                  "verified story that shows that standard in practice.",
        "signals": ("quality", "craft", "detail", "rigour", "standards"),
    },
}


class CoverAngleError(ValueError):
    pass


def select_angle(role_text: str) -> str:
    text = (role_text or "").lower()
    best, best_score = "proof_first", -1
    for name, spec in ANGLES.items():
        score = sum(1 for signal in spec["signals"] if signal in text)
        if score > best_score:
            best, best_score = name, score
    return best


def build_brief(*, company: str, title: str, role_text: str,
                stories: list[Story]) -> dict:
    verified = [s for s in stories if s.verified]
    if not verified:
        raise CoverAngleError(
            "no verified story available; a cover brief needs proof, "
            "not invention")
    angle = select_angle(role_text)
    return {
        "company": company,
        "title": title,
        "angle": angle,
        "prompt": ANGLES[angle]["prompt"],
        "facts": [{"result": s.result, "provenance": s.source}
                  for s in verified[:3]],
        "word_budget": ONE_PAGE_WORDS,
        "rules": [
            "stay inside the master cover",
            "add and reword only; remove nothing the owner included",
            "one page, hard limit",
            "every number traces to a fact above",
        ],
    }


def one_page_check(text: str, max_words: int = ONE_PAGE_WORDS) -> dict:
    words = len((text or "").split())
    return {"words": words, "max_words": max_words,
            "fits_one_page": words <= max_words}
