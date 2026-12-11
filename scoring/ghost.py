"""Ghost-job risk score.

Some postings exist to collect resumes, signal growth, or satisfy a
process — nobody is being hired into them. No single signal proves
that, so this score adds up weak signals (old posting, repeated
reposts, evergreen "talent pool" language, thin content, no named
company, no pay, aggregator-only route) into a 0-100 risk with the
signals listed. It flags; it never silently deletes. A human
decides what a high score means for their search.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from .channels import classify_channel
from .compensation import pay_from_job
from .freshness import true_age

_EVERGREEN_RE = re.compile(
    r"\b(talent\s+(pool|community|pipeline)|future\s+opportunit\w+|"
    r"always\s+(hiring|looking)|evergreen|general\s+application|"
    r"expression\s+of\s+interest|join\s+our\s+talent)\b", re.I)
_NO_DEADLINE_RE = re.compile(r"\b(rolling\s+basis|open\s+until\s+filled|"
                             r"ongoing\s+recruitment)\b", re.I)

# signal -> points at full strength
SIGNAL_POINTS = {
    "stale_age": 25, "old_age": 12, "reposted": 20,
    "evergreen_language": 20, "thin_content": 10,
    "missing_company": 15, "no_pay_stated": 5,
    "aggregator_only": 10, "long_discovery_gap": 10,
    "no_deadline_language": 5, "unknown_age": 8,
}


def ghost_risk(job: dict, now: Optional[datetime] = None,
               age: Optional[dict] = None) -> dict:
    age = age or true_age(job, now)
    description = str(job.get("job_description") or "")
    text = str(job.get("title") or "") + " " + description
    signals: list[dict] = []

    def add(code: str, detail: str) -> None:
        signals.append({"code": code, "points": SIGNAL_POINTS[code],
                        "detail": detail})

    days = age.get("age_days")
    if days is not None and days > 45:
        add("stale_age", f"posted {days:g} days ago")
    elif days is not None and days > 30:
        add("old_age", f"posted {days:g} days ago")
    elif days is None:
        add("unknown_age", "no usable posting date")
    reposts = job.get("repost_count") or job.get("times_seen") or 0
    try:
        reposts = int(reposts)
    except (TypeError, ValueError):
        reposts = 0
    if reposts >= 2:
        add("reposted", f"seen/reposted {reposts} times")
    if _EVERGREEN_RE.search(text):
        add("evergreen_language",
            "talent-pool / future-opportunities language")
    if _NO_DEADLINE_RE.search(text):
        add("no_deadline_language", "rolling / open-until-filled")
    if len(description.strip()) < 300:
        add("thin_content", "description under 300 characters")
    if not str(job.get("company") or "").strip():
        add("missing_company", "no employer named")
    if not pay_from_job(job)["parsed"]:
        add("no_pay_stated", "no pay range stated")
    if classify_channel(job) == "aggregator":
        add("aggregator_only", "found only via an aggregator")
    if "long_posting_to_discovery_gap" in (age.get("flags") or []):
        add("long_discovery_gap",
            "discovered long after the employer date; likely refreshed")

    score = min(100, sum(s["points"] for s in signals))
    band = "high" if score >= 50 else "medium" if score >= 25 else "low"
    return {"score": score, "band": band, "flagged": band == "high",
            "signals": signals}
