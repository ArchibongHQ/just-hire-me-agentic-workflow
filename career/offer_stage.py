"""Offer stage: compare, walk the contract, prepare negotiation.

Phase 4. An offer is always held for the owner. This module never
accepts, declines, or replies; it lays out the numbers and the
clauses to check so the owner decision is informed.
"""

from __future__ import annotations

from dataclasses import dataclass

CONTRACT_WALK = (
    "base salary, currency, and pay schedule",
    "bonus terms: target, conditions, and when it is paid",
    "equity: amount, vesting, cliff, and exercise window",
    "probation length and what changes after it",
    "notice period on both sides",
    "intellectual property and side project terms",
    "non-compete and non-solicit scope and duration",
    "work authorisation or sponsorship, if relevant",
    "remote terms, location, and travel expectations",
    "start date and any deadline to sign",
)


@dataclass
class Offer:
    company: str
    title: str
    base: float
    currency: str = "USD"
    bonus_target_pct: float = 0.0
    equity_note: str = ""
    deadline: str = ""

    @property
    def cash_total(self) -> float:
        return round(self.base * (1 + self.bonus_target_pct / 100), 2)


def salary_gap(offer: Offer, target_base: float) -> dict:
    gap = round(target_base - offer.base, 2)
    pct = round(gap / target_base * 100, 1) if target_base else 0.0
    return {"target_base": target_base, "offer_base": offer.base,
            "gap": gap, "gap_pct_of_target": pct,
            "meets_target": gap <= 0}


def compare_offers(offers: list[Offer]) -> list[dict]:
    ranked = sorted(offers, key=lambda o: -o.cash_total)
    return [{"company": o.company, "title": o.title, "base": o.base,
             "currency": o.currency, "cash_total": o.cash_total,
             "equity_note": o.equity_note, "deadline": o.deadline}
            for o in ranked]


def negotiation_points(offer: Offer, target_base: float) -> list[str]:
    points = []
    gap = salary_gap(offer, target_base)
    if gap["gap"] > 0:
        points.append(
            f"base is {gap['gap_pct_of_target']}% under target; "
            "ask for base movement before trading it for bonus")
    if not offer.equity_note:
        points.append("equity is unstated; ask for amount and vesting")
    if offer.bonus_target_pct and offer.bonus_target_pct > 30:
        points.append("a large bonus share is variable pay; "
                      "check the conditions in writing")
    points.append("get every agreed change in the written offer")
    return points


def offer_brief(offer: Offer, target_base: float) -> dict:
    return {
        "company": offer.company, "title": offer.title,
        "cash_total": offer.cash_total, "currency": offer.currency,
        "salary_gap": salary_gap(offer, target_base),
        "contract_walk": list(CONTRACT_WALK),
        "negotiation_points": negotiation_points(offer, target_base),
        "state": "hold_for_owner",
        "accept_allowed": False,
        "note": "the owner accepts, declines, or negotiates; "
                "nothing is sent from here",
    }
