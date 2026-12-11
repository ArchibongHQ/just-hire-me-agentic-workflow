"""Route realism: can this person actually take this job?

Profile-driven and generic, no region is hardcoded. The profile
states where the user is, where they may work, and what routes they
accept::

    profile = {
        "home_country": "Exampleland",
        "regions": ["Example Region"],          # places they can work
        "work_authorizations": ["Exampleland"],
        "relocation_willing": True,
        "sponsorship_needed": False,
        "remote_only": False,
        "acceptable_work_modes": ["remote", "hybrid", "onsite"],
    }

The score is 0-100 with reasons. A hard block (country-restricted
to somewhere the user cannot work, on-site where they cannot be)
returns ``blocked: True`` so the quality gate can reject outright.
Unclear eligibility is scored cautiously, never assumed fine.
"""

from __future__ import annotations

import re
from typing import Optional

_RESTRICTED_RE = re.compile(
    r"\b(citizens?\s+only|must\s+be\s+(based|located|resident|living)\s+in|"
    r"only\s+(open\s+to|available\s+to)|no\s+(visa\s+)?sponsorship|"
    r"not\s+open\s+to\s+(international|overseas)|"
    r"authori[sz]ed\s+to\s+work\s+in)\b", re.I)
_WORLDWIDE_RE = re.compile(
    r"\b(worldwide|work\s+from\s+anywhere|globally\s+remote|"
    r"remote\s*[-\u2013\u2014]?\s*global)\b", re.I)
_SPONSOR_RE = re.compile(r"\b(sponsor\w*|relocation\s+(package|support|"
                         r"assistance))\b", re.I)


def _places(profile: dict) -> list[str]:
    places = [profile.get("home_country")]
    places += list(profile.get("regions") or [])
    places += list(profile.get("work_authorizations") or [])
    return [str(p).strip().lower() for p in places if p and str(p).strip()]


def route_realism(job: dict, profile: Optional[dict] = None) -> dict:
    profile = profile or {}
    places = _places(profile)
    location = str(job.get("location") or "").lower()
    description = str(job.get("job_description") or "")
    eligibility = str(job.get("eligibility") or "unclear").lower()
    work_mode = str(job.get("work_mode") or "").lower()
    if not work_mode:
        if re.search(r"\bremote\b", location + " " + description[:400].lower()):
            work_mode = "remote"
        elif "hybrid" in location:
            work_mode = "hybrid"
        elif location:
            work_mode = "onsite"

    reasons: list[str] = []
    score = 50.0
    blocked = False
    matched_place = next((p for p in places
                          if p and (p in location
                                    or p in description.lower())), None)

    if eligibility == "country_restricted" and not matched_place:
        score, blocked = 0.0, True
        reasons.append("country-restricted and no profile place matches")
    elif matched_place:
        score = 95.0
        reasons.append(f"location matches profile place: {matched_place}")
    elif eligibility in ("worldwide",) or _WORLDWIDE_RE.search(
            location + " " + description):
        score = 90.0
        reasons.append("open worldwide / work from anywhere")
    elif eligibility in ("home_country", "region"):
        score = 80.0
        reasons.append(f"eligibility tag {eligibility}")
    elif eligibility == "relocation_sponsorship":
        if profile.get("relocation_willing"):
            score = 75.0
            reasons.append("relocation with sponsorship; user is willing")
        else:
            score = 25.0
            reasons.append("needs relocation; profile does not accept it")
    elif _RESTRICTED_RE.search(description):
        score = 20.0
        reasons.append("restriction language in description; verify "
                       "before applying")
    else:
        score = 50.0
        reasons.append("eligibility unclear; scored cautiously")

    if profile.get("sponsorship_needed") and not _SPONSOR_RE.search(
            description) and not matched_place:
        score = min(score, 35.0)
        reasons.append("profile needs sponsorship; none mentioned")

    acceptable = [str(m).lower() for m in
                  (profile.get("acceptable_work_modes") or [])]
    if profile.get("remote_only") and work_mode in ("onsite", "hybrid"):
        score, blocked = min(score, 10.0), True
        reasons.append(f"profile is remote-only; role is {work_mode}")
    elif acceptable and work_mode and work_mode not in acceptable:
        score = min(score, 30.0)
        reasons.append(f"work mode {work_mode} not in acceptable modes")

    return {"score": round(max(0.0, min(100.0, score)), 1),
            "blocked": blocked, "work_mode": work_mode or None,
            "matched_place": matched_place, "reasons": reasons}
