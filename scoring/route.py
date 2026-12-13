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
Unclear eligibility is scored cautiously, never assumed fine, and
never hard-blocks on its own: a country restriction needs explicit
restriction evidence in the posting text (see filters.py). A stored
country_restricted tag with no evidence in the text is treated as
unclear, not as a block.
"""

from __future__ import annotations

import re
from typing import Optional

from .filters import eligibility_evidence

_RESTRICTED_RE = re.compile(
    r"\b(citizens?\s+only|must\s+be\s+(based|located|resident|living)\s+in|"
    r"only\s+(open\s+to|available\s+to)|no\s+(visa\s+)?sponsorship|"
    r"not\s+open\s+to\s+(international|overseas)|"
    r"authori[sz]ed\s+to\s+work\s+in)\b", re.I)
_WORLDWIDE_RE = re.compile(
    r"\b(worldwide|work\s+from\s+anywhere|globally\s+remote|"
    r"remote\s*[-]?\s*global)\b", re.I)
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
    evidence = eligibility_evidence(
        description, home_country=str(profile.get("home_country") or ""),
        regions=list(profile.get("regions") or []) +
        list(profile.get("work_authorizations") or []),
        location=str(job.get("location") or ""))
    # A place matches only from the location field or a positive
    # eligibility signal, never from a bare description mention.
    matched_place = next((p for p in places if p and p in location),
                         None)
    if matched_place is None and evidence["tag"] in (
            "home_country", "region"):
        matched_place = evidence["tag"]
    tag = evidence["tag"]
    if tag == "country_restricted":
        score, blocked = 0.0, True
        reasons.append("explicit restriction evidence: " + "; ".join(
            evidence["restricted_evidence"]))
    elif matched_place:
        score = 95.0
        reasons.append(f"location matches profile place: {matched_place}")
    elif tag == "worldwide" or eligibility == "worldwide":
        score = 90.0
        reasons.append("open worldwide / work from anywhere")
    elif tag in ("home_country", "region") or eligibility in (
            "home_country", "region", "nigeria", "emea_africa"):
        score = 85.0
        reasons.append("positive eligibility signal: " + "; ".join(
            evidence["positive_signals"] or [eligibility]))
    elif tag == "relocation_sponsorship" or \
            eligibility == "relocation_sponsorship":
        if profile.get("relocation_willing"):
            score = 75.0
            reasons.append("relocation with sponsorship; user is willing")
        else:
            score = 25.0
            reasons.append("needs relocation; profile does not accept it")
    else:
        score = 50.0
        if eligibility == "country_restricted":
            reasons.append("stored country_restricted tag has no "
                           "restriction evidence in the posting; "
                           "treated as unclear, kept for review")
        else:
            reasons.append("eligibility unclear; scored cautiously, "
                           "kept for review")

    if profile.get("sponsorship_needed") and not _SPONSOR_RE.search(
            description) and not matched_place and tag == "unclear":
        # A caution, not a drag to the floor: unclear remote roles
        # must not fall under the fit bar on this alone.
        score = min(score, 45.0)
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
            "matched_place": matched_place, "reasons": reasons,
            "eligibility": evidence}
