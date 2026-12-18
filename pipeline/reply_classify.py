"""Tiered reply classification for employer mail (phase 3).

Clean-room behaviour, deterministic phrases only, no model call.

Tiers:
- ``auto``: only a rejection or a receipt, only when the company and
  the role title both match a tracked application exactly, and only
  with strong phrase evidence. This is the sole auto-apply path.
- ``hold``: interview, offer, assessment, information requests,
  unknown mail, any fuzzy match, and any mail whose evidence points
  at two outcomes at once. A held item waits for the owner.

A misread rejection can close a live role, so exact match is the
control, not confidence alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

STRONG = {
    "offer": ("offer of employment", "pleased to offer", "formal offer",
              "offer letter", "extend an offer"),
    "rejected": ("decided not to move forward", "not moving forward",
                 "will not be moving forward", "regret to inform",
                 "position has been filled", "chosen another candidate",
                 "not selected for", "unsuccessful on this occasion"),
    "interview": ("invite you to interview", "schedule an interview",
                  "interview invitation", "book a time to speak",
                  "next stage interview"),
    "assessment": ("complete an assessment", "online assessment",
                   "take-home exercise", "coding challenge",
                   "work sample task"),
    "info_request": ("please provide", "could you send",
                     "additional information", "right to work documents",
                     "confirm your availability"),
    "receipt": ("application received", "received your application",
                "thanks for applying", "thank you for applying",
                "we have your application"),
}
WEAK = {
    "offer": ("salary", "start date", "compensation package"),
    "rejected": ("unfortunately", "other candidates", "keep your details"),
    "interview": ("interview", "chat with the team", "phone screen"),
    "assessment": ("assessment", "exercise", "test link"),
    "info_request": ("question for you", "clarify"),
    "receipt": ("application", "applied"),
}
# Priority when several categories have strong evidence. A conflict
# still holds for the owner; priority only names the headline.
PRIORITY = ("offer", "rejected", "interview", "assessment",
            "info_request", "receipt")
AUTO_CATEGORIES = ("rejected", "receipt")
ACTIONS = {
    "rejected": "set_status:Rejected",
    "receipt": "note_receipt",
    "interview": "hold_for_owner:Interview",
    "offer": "hold_for_owner:Offer",
    "assessment": "hold_for_owner:Assessment",
    "info_request": "hold_for_owner:InfoRequest",
    "unknown": "hold_for_owner:Review",
}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower()).strip()


@dataclass
class ReplyVerdict:
    category: str
    tier: str  # "auto" or "hold"
    action: str
    confidence: str  # high / medium / low
    exact_match: bool
    evidence: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    reason: str = ""


def _hits(text: str, table: dict) -> dict[str, list[str]]:
    found = {}
    for category, phrases in table.items():
        matched = [p for p in phrases if p in text]
        if matched:
            found[category] = matched
    return found


def exact_match(text: str, company: str, title: str,
                sender: str = "") -> bool:
    """True only when company and title both appear verbatim
    (normalised), or the sender domain carries the company slug and
    the title appears verbatim. Fuzzy similarity never counts."""
    body = _norm(text)
    company_n, title_n = _norm(company), _norm(title)
    if not company_n or not title_n:
        return False
    title_hit = title_n in body
    if company_n in body and title_hit:
        return True
    slug = company_n.replace(" ", "")
    domain = sender.lower().rsplit("@", 1)[-1].replace("-", "").replace(".", "")
    return bool(slug and slug in domain and title_hit)


def classify_reply(subject: str, body: str, *, company: str = "",
                   title: str = "", sender: str = "") -> ReplyVerdict:
    text = _norm(f"{subject}\n{body}")
    strong = _hits(text, STRONG)
    exact = exact_match(f"{subject}\n{body}", company, title, sender)
    if not strong:
        weak = _hits(text, WEAK)
        evidence = [p for hits in weak.values() for p in hits]
        return ReplyVerdict(
            "unknown", "hold", ACTIONS["unknown"],
            "medium" if evidence else "low", exact, evidence, [],
            "no strong phrase evidence; owner reviews")
    ranked = [c for c in PRIORITY if c in strong]
    category = ranked[0]
    # A receipt phrase inside a decisive mail ("thank you for
    # applying, but...") is background noise, not a conflict.
    conflicts = [c for c in ranked[1:] if c != "receipt"]
    evidence = [p for c in ranked for p in strong[c]]
    confidence = "high" if len(strong[category]) >= 1 else "medium"
    if conflicts:
        return ReplyVerdict(category, "hold", ACTIONS[category],
                            confidence, exact, evidence, conflicts,
                            "evidence points at more than one outcome")
    if category in AUTO_CATEGORIES and exact:
        return ReplyVerdict(category, "auto", ACTIONS[category],
                            confidence, exact, evidence, [],
                            "exact company and title match, strong evidence")
    if category in AUTO_CATEGORIES:
        reason = "no exact company and title match; never auto-close on fuzzy"
    else:
        reason = "interview, offer, assessment and info mail always held"
    return ReplyVerdict(category, "hold", ACTIONS[category], confidence,
                        exact, evidence, [], reason)
