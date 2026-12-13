"""Generic role-family taxonomy and seniority ladder.

A small built-in taxonomy (no external dataset) maps titles to role
families. Users extend or replace it through profile/settings:
``role_families`` as ``{family: [title keywords]}``. Matching is
plain substring/word matching on the title, longest keyword first,
so results are explainable.
"""

from __future__ import annotations

import re
from typing import Optional

DEFAULT_ROLE_FAMILIES = {
    "engineering": ["software engineer", "developer", "backend",
                    "frontend", "full stack", "full-stack", "devops",
                    "site reliability", "platform engineer",
                    "mobile engineer", "qa engineer", "test engineer"],
    "data": ["data scientist", "data analyst", "data engineer",
             "machine learning", "analytics engineer", "bi analyst"],
    "product": ["product manager", "product owner", "program manager",
                "project manager", "product lead", "head of product",
                "vp of product", "vp product", "director of product",
                "chief product officer", "group product manager",
                "growth pm", "platform pm", "technical pm", "ai pm",
                "associate pm", "senior pm", "principal pm",
                "staff pm", "lead pm", "group pm", "data pm",
                "core pm", "founding pm", "pm"],
    "design": ["product designer", "ux designer", "ui designer",
               "graphic designer", "design lead", "visual designer"],
    "marketing": ["marketing", "growth", "content strategist",
                  "seo", "brand manager", "copywriter"],
    "sales": ["account executive", "sales", "business development",
              "account manager", "customer success"],
    "operations": ["operations", "supply chain", "logistics",
                   "procurement", "office manager"],
    "finance": ["accountant", "finance", "financial analyst",
                "bookkeeper", "auditor", "controller"],
    "people": ["recruiter", "human resources", "people partner",
               "talent acquisition", "hr manager"],
    "support": ["support specialist", "customer support",
                "help desk", "technical support"],
    "healthcare": ["nurse", "clinician", "pharmacist", "therapist",
                   "medical"],
    "education": ["teacher", "tutor", "instructor", "lecturer"],
    "legal": ["counsel", "paralegal", "legal", "compliance officer"],
}

# Ordered ladder; index is the level number.
SENIORITY_LADDER = ("intern", "junior", "mid", "senior", "lead",
                    "principal", "executive")
_SENIORITY_PATTERNS = [
    ("executive", r"\b(chief|vp|vice president|director|head of|"
                  r"c[a-z]o)\b"),
    ("principal", r"\b(principal|distinguished|fellow)\b"),
    ("lead", r"\b(lead|staff|manager|team lead)\b"),
    ("senior", r"\b(senior|sr\.?|experienced)\b"),
    ("junior", r"\b(junior|jr\.?|associate|entry[-\s]level|graduate|"
               r"trainee)\b"),
    ("intern", r"\b(intern|internship|apprentice)\b"),
]


def classify_role_family(title: str,
                         taxonomy: Optional[dict] = None) -> dict:
    """Best family for a title: ``{family, matched_keyword}``.

    ``family`` is None when nothing matches, unknown stays unknown.
    """
    families = taxonomy or DEFAULT_ROLE_FAMILIES
    low = (title or "").lower()
    best: tuple[int, Optional[str], Optional[str]] = (0, None, None)
    for family, keywords in families.items():
        for keyword in keywords or []:
            kw = str(keyword).lower().strip()
            # Word-boundary phrase match (plural s allowed), so "pm"
            # never matches inside "development" and "sales" never
            # matches inside "wholesale".
            if kw and len(kw) > best[0] and re.search(
                    r"(?<![a-z0-9])" + re.escape(kw) + r"s?(?![a-z0-9])",
                    low):
                best = (len(kw), family, kw)
    return {"family": best[1], "matched_keyword": best[2]}


def parse_seniority(title: str, description: str = "") -> dict:
    """Seniority from title first, then required-years in the text."""
    low = (title or "").lower()
    for level, pattern in _SENIORITY_PATTERNS:
        if re.search(pattern, low):
            return {"level": level, "index": SENIORITY_LADDER.index(level),
                    "source": "title", "required_years": None}
    years = required_years(description)
    if years is not None:
        level = ("junior" if years <= 2 else "mid" if years <= 5
                 else "senior" if years <= 8 else "lead")
        return {"level": level, "index": SENIORITY_LADDER.index(level),
                "source": "required_years", "required_years": years}
    return {"level": "mid", "index": SENIORITY_LADDER.index("mid"),
            "source": "assumed_mid", "required_years": None}


def required_years(text: str) -> Optional[int]:
    match = re.search(r"(\d{1,2})\+?\s*(?:-|to)?\s*\d{0,2}\s*years?"
                      r"(?:\s+of)?\s+(?:experience|exp\b)",
                      (text or "").lower())
    return int(match.group(1)) if match else None


def seniority_index(level: Optional[str]) -> Optional[int]:
    if not level:
        return None
    text = str(level).strip().lower()
    if text in SENIORITY_LADDER:
        return SENIORITY_LADDER.index(text)
    for name, pattern in _SENIORITY_PATTERNS:
        if re.search(pattern, text):
            return SENIORITY_LADDER.index(name)
    return None


def seniority_gap(job_level: Optional[str],
                  profile_level: Optional[str]) -> Optional[int]:
    """Job level minus profile level; positive = role is more senior."""
    job_i, prof_i = seniority_index(job_level), seniority_index(profile_level)
    if job_i is None or prof_i is None:
        return None
    return job_i - prof_i
