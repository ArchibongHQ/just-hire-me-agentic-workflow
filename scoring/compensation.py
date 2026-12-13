"""Compensation parsing, pay integrity, and floor/target screening.

Parses pay text in generic currencies: symbols or ISO codes, hourly /
daily / weekly / monthly / annual periods, ranges, and ``k`` notation
(``$120k-$150k``, ``EUR 3.5k per month``, ``USD 50/hr``). Amounts are
annualised for comparison (hour x 2080, day x 260, week x 52,
month x 12). No currency conversion is attempted: screening only
compares within one currency, and a mismatch is a manual-review
result, never a guessed rate.
"""

from __future__ import annotations

import re
from typing import Any, Optional

SYMBOL_CURRENCIES = {"$": "USD", "£": "GBP", "€": "EUR", "₹": "INR",
                     "¥": "JPY", "₦": "NGN", "R": "ZAR"}
# ISO codes recognised when written next to an amount. Extend freely;
# an unrecognised code leaves currency unknown rather than guessed.
CURRENCY_CODES = {
    "USD", "GBP", "EUR", "NGN", "INR", "JPY", "CNY", "AUD", "CAD",
    "CHF", "AED", "SAR", "ZAR", "KES", "GHS", "PKR", "BDT", "PHP",
    "SGD", "HKD", "NZD", "SEK", "NOK", "DKK", "PLN", "BRL", "MXN",
}
PERIOD_FACTORS = {"hour": 2080, "day": 260, "week": 52, "month": 12,
                  "year": 1}
_PERIOD_RE = [
    (r"\b(per\s+hour|/hr\b|/hour\b|hourly|an\s+hour)\b", "hour"),
    (r"\b(per\s+day|/day\b|daily|a\s+day)\b", "day"),
    (r"\b(per\s+week|/wk\b|/week\b|weekly|a\s+week)\b", "week"),
    (r"\b(per\s+month|/mo\b|/month\b|monthly|a\s+month|pcm\b)\b", "month"),
    (r"\b(per\s+annum|per\s+year|/yr\b|/year\b|annually|annual|"
     r"a\s+year|p\.?a\.?\b)\b", "year"),
]
_AMOUNT_RE = re.compile(
    r"(?P<cur>[$£€₹¥₦]|\b[A-Z]{3}\b)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<k>[kK])?\b")

UNPAID_PATTERNS = [r"\bunpaid\b", r"\bno\s+(salary|pay|stipend)\b",
                   r"\bvolunteer(ing)?\s+(role|position)\b"]
EQUITY_ONLY_PATTERNS = [r"\bequity[-\s]only\b", r"\bonly\s+equity\b",
                        r"\bno\s+cash\s+(salary|compensation)\b"]
BOND_PATTERNS = [r"\b(training|joining|security)\s+(bond|fee|deposit)\b",
                 r"\bbond\s+of\s+\d", r"\bpay\s+(a\s+)?(fee|deposit)\s+to\b",
                 r"\bupfront\s+(fee|payment)\b"]


def _amount_value(match: re.Match) -> float:
    value = float(match.group("num").replace(",", ""))
    if match.group("k"):
        value *= 1000
    return value


def parse_compensation(text: Any) -> dict:
    """Parse pay text into a structured, annualised range.

    Returns min/max as written (sorted, with ``inverted_range``
    flagged when the text had them backwards), currency, period,
    annualised bounds, integrity flags and a confidence label.
    Unparseable text yields ``parsed: False``, never invented pay.
    """
    raw = str(text or "").strip()
    low = raw.lower()
    flags: list[str] = []
    if any(re.search(p, low) for p in UNPAID_PATTERNS):
        flags.append("unpaid")
    if any(re.search(p, low) for p in EQUITY_ONLY_PATTERNS):
        flags.append("equity_only")
    if any(re.search(p, low) for p in BOND_PATTERNS):
        flags.append("bond_or_fee")
    if re.search(r"\b(competitive|negotiable|market\s+rate|doe|"
                 r"depending\s+on\s+experience)\b", low):
        flags.append("vague_pay")

    period = None
    for pattern, name in _PERIOD_RE:
        if re.search(pattern, low):
            period = name
            break

    amounts: list[tuple[float, Optional[str]]] = []
    for match in _AMOUNT_RE.finditer(raw):
        cur_token = match.group("cur")
        currency = None
        if cur_token:
            token = cur_token.strip()
            if token in SYMBOL_CURRENCIES:
                currency = SYMBOL_CURRENCIES[token]
            elif token.upper() in CURRENCY_CODES:
                currency = token.upper()
            else:
                continue  # a 3-letter word that is not a currency
        value = _amount_value(match)
        # Bare small numbers ("3 years experience", "401k") are not pay
        # unless a currency or period anchors them.
        if currency is None and period is None and value < 1000:
            continue
        if currency is None and not match.group("k") and value < 100:
            continue
        amounts.append((value, currency))
        if len(amounts) == 2:
            break

    if not amounts:
        return {"parsed": False, "raw": raw or None, "min": None,
                "max": None, "currency": None, "period": period,
                "annual_min": None, "annual_max": None,
                "flags": flags, "confidence": "none"}

    values = [v for v, _ in amounts]
    currencies = {c for _, c in amounts if c}
    if not currencies:  # trailing code, e.g. "120,000 - 90,000 USD"
        currencies = {code for code in CURRENCY_CODES
                      if re.search(rf"\b{code}\b", raw)}
    currency = currencies.pop() if len(currencies) == 1 else None
    if len(currencies) > 1:
        flags.append("mixed_currencies")
    if currency is None:
        flags.append("missing_currency")
    if period is None:
        # A large bare amount is almost always annual; say so openly.
        period = "year"
        flags.append("period_assumed_annual")
    lo, hi = min(values), max(values)
    if len(values) == 2 and values[0] > values[1]:
        flags.append("inverted_range")
    if lo > 0 and hi / lo > 2.0:
        flags.append("very_wide_range")
    factor = PERIOD_FACTORS[period]
    confidence = "high" if currency and "period_assumed_annual" not in flags \
        else "medium" if currency else "low"
    return {"parsed": True, "raw": raw, "min": lo, "max": hi,
            "currency": currency, "period": period,
            "annual_min": round(lo * factor, 2),
            "annual_max": round(hi * factor, 2),
            "flags": flags, "confidence": confidence}


def pay_from_job(job: dict) -> dict:
    """Structured pay for a job: stored fields first, else pay text."""
    if job.get("salary_min") is not None or job.get("salary_max") is not None:
        period = str(job.get("salary_period") or "year").lower()
        period = {"annual": "year", "monthly": "month",
                  "hourly": "hour"}.get(period, period)
        factor = PERIOD_FACTORS.get(period, 1)
        lo = job.get("salary_min")
        hi = job.get("salary_max")
        lo = float(lo) if lo is not None else float(hi)
        hi = float(hi) if hi is not None else float(lo)
        flags = ["inverted_range"] if lo > hi else []
        lo, hi = min(lo, hi), max(lo, hi)
        return {"parsed": True, "raw": job.get("pay_text") or job.get("salary_text"),
                "min": lo, "max": hi,
                "currency": (str(job["salary_currency"]).upper()
                             if job.get("salary_currency") else None),
                "period": period, "annual_min": round(lo * factor, 2),
                "annual_max": round(hi * factor, 2), "flags": flags,
                "confidence": "high" if job.get("salary_currency") else "medium"}
    return parse_compensation(job.get("pay_text") or job.get("salary_text")
                              or job.get("compensation"))


def normalise_comp_config(config: Optional[dict]) -> dict:
    """``{currency: {floor, target}}`` with annual amounts.

    Accepts floors/targets per currency as a campaign constraint.
    Entries may carry ``period``; amounts are annualised. Invalid
    entries are dropped, not guessed.
    """
    out: dict[str, dict] = {}
    for currency, entry in (config or {}).items():
        if not isinstance(entry, dict):
            continue
        factor = PERIOD_FACTORS.get(str(entry.get("period") or "year").lower(), 1)
        floor, target = entry.get("floor"), entry.get("target")
        out[str(currency).upper()] = {
            "floor": float(floor) * factor if floor is not None else None,
            "target": float(target) * factor if target is not None else None,
        }
    return out


def screen_pay(pay: dict, comp_config: Optional[dict]) -> dict:
    """Early screen of parsed pay against per-currency floors/targets.

    Verdicts: ``below_floor`` (whole range under the floor),
    ``meets_floor`` (range reaches the floor but not the target),
    ``meets_target``, ``unknown_pay``, ``no_floor_set``,
    ``currency_mismatch`` (manual review; no conversion attempted),
    ``unpaid_or_bond`` (integrity failure regardless of numbers).
    """
    flags = list(pay.get("flags") or [])
    if "unpaid" in flags or "bond_or_fee" in flags:
        return {"verdict": "unpaid_or_bond", "flags": flags,
                "detail": "unpaid, equity-only or bond/fee terms"}
    config = normalise_comp_config(comp_config)
    if not pay.get("parsed"):
        return {"verdict": "unknown_pay", "flags": flags,
                "detail": "no pay range stated"}
    if not config:
        return {"verdict": "no_floor_set", "flags": flags,
                "detail": "no compensation floor configured"}
    currency = pay.get("currency")
    if not currency or currency not in config:
        return {"verdict": "currency_mismatch", "flags": flags,
                "detail": f"pay currency {currency or 'unknown'} has no "
                          "configured floor; manual review"}
    floor, target = config[currency]["floor"], config[currency]["target"]
    annual_min, annual_max = pay["annual_min"], pay["annual_max"]
    if floor is not None and annual_max < floor:
        verdict, detail = "below_floor", \
            f"range top {annual_max:g} under floor {floor:g} {currency}/year"
    elif target is not None and annual_min >= target:
        verdict, detail = "meets_target", \
            f"range bottom {annual_min:g} at/above target {target:g} {currency}/year"
    elif floor is not None and annual_max >= floor:
        verdict, detail = "meets_floor", \
            f"range reaches floor {floor:g} {currency}/year"
    else:
        verdict, detail = "meets_target", "no floor/target constraint binds"
    ratio = (round(annual_max / floor, 3)
             if floor else None)
    return {"verdict": verdict, "flags": flags, "detail": detail,
            "currency": currency, "floor": floor, "target": target,
            "ratio_to_floor": ratio,
            # Far below means the whole range top is under 65 percent
            # of the floor. Only then may a hard filter apply; a range
            # just under the floor is a flag for the user, not an out.
            "far_below_floor": bool(ratio is not None and ratio < 0.65)}


def pay_score(screen: dict) -> Optional[float]:
    """0-100 component score, or None when pay cannot be judged."""
    return {"meets_target": 100.0, "meets_floor": 70.0,
            "below_floor": 10.0, "unpaid_or_bond": 0.0,
            "unknown_pay": None, "no_floor_set": None,
            "currency_mismatch": None}.get(screen.get("verdict"))
