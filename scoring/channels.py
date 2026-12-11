"""Channel quality weighting.

Where a lead was found predicts how real and how fresh it is. A
posting on the employer's own applicant-tracking system outranks an
aggregator repost of the same role. Weights are 0-100 component
scores; a profile may override any channel within bounds, so one
user's bad experience with a board can demote it without letting a
single override dominate the whole fit score.
"""

from __future__ import annotations

import re
from typing import Optional

CHANNEL_WEIGHTS = {
    "referral": 100.0,
    "employer_ats": 95.0,
    "employer_site": 90.0,
    "niche_board": 80.0,
    "job_board": 70.0,
    "community": 65.0,
    "email_alert": 55.0,
    "aggregator": 45.0,
    "social": 40.0,
    "unknown": 50.0,
}

_ATS_HINTS = ("greenhouse", "lever.co", "ashby", "workday",
              "smartrecruiters", "workable", "recruitee", "personio",
              "breezy", "teamtailor", "icims", "taleo", "successfactors")
_AGGREGATOR_HINTS = ("indeed", "glassdoor", "ziprecruiter", "simplyhired",
                     "adzuna", "jooble", "talent.com", "jobrapido")
_SOCIAL_HINTS = ("linkedin", "twitter", "x.com", "facebook", "threads")


def classify_channel(job: dict) -> str:
    """Channel from explicit fields first, then source/URL hints."""
    explicit = str(job.get("source_channel") or "").strip().lower()
    explicit = re.sub(r"[\s-]+", "_", explicit)
    if explicit in CHANNEL_WEIGHTS:
        return explicit
    text = " ".join(str(job.get(k) or "") for k in
                    ("source", "job_url", "apply_url")).lower()
    if "referral" in text:
        return "referral"
    if any(hint in text for hint in _ATS_HINTS):
        return "employer_ats"
    if any(hint in text for hint in _AGGREGATOR_HINTS):
        return "aggregator"
    if any(hint in text for hint in _SOCIAL_HINTS):
        return "social"
    if "alert" in text or "newsletter" in text:
        return "email_alert"
    if "careers" in text or "/jobs" in text:
        return "employer_site"
    if explicit:
        return "job_board"
    return "unknown"


def channel_weight(job: dict, overrides: Optional[dict] = None) -> dict:
    """``{channel, weight, source}``; overrides are clamped to 0-100."""
    channel = classify_channel(job)
    weight = CHANNEL_WEIGHTS[channel]
    source = "default"
    if overrides and channel in overrides:
        try:
            weight = max(0.0, min(100.0, float(overrides[channel])))
            source = "profile_override"
        except (TypeError, ValueError):
            pass
    return {"channel": channel, "weight": weight, "source": source}
