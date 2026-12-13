"""Deterministic quality gate.

Same input, same verdict, every time, no model judgement. The gate
checks dead URLs (from a recorded check result; this module never
fetches the network), age, thin content, red-flag language,
seniority mismatch, missing company/title/URL, duplicates, pay
integrity and route blocks. Hard failures reject; warnings travel
with the lead for a human to weigh. Every rejection carries a
structured reason ``{code, severity, detail}`` for logging.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from .compensation import pay_from_job, screen_pay
from .freshness import true_age
from .route import route_realism
from .taxonomy import parse_seniority, seniority_gap

RED_FLAG_PATTERNS = [
    ("asks_for_payment",
     r"\b(pay|send|transfer)\s+(a\s+)?(fee|deposit|money|payment)\b|"
     r"\bgift\s+cards?\b|\bcrypto(currency)?\s+payment\b|"
     r"\bwire\s+transfer\b"),
    ("off_platform_contact_only",
     r"\b(contact|message|reach)\s+(us\s+)?(only\s+)?(on|via)\s+"
     r"(whatsapp|telegram|signal)\b"),
    ("too_good_pay", r"\b(earn|make)\s+\$?\d[\d,]*\s*(per|a)\s+"
                     r"(day|week)\s+(from\s+home|easily|guaranteed)\b"),
    ("mlm_language", r"\b(be\s+your\s+own\s+boss|unlimited\s+earning|"
                     r"recruit\s+others|downline|multi[-\s]level\s+marketing)\b"),
    ("personal_data_early",
     r"\b(send|provide)\s+(your\s+)?(passport|bank\s+details|"
     r"social\s+security|national\s+id)\b"),
    ("registration_fee",
     r"\b(registration|application|processing|training)\s+fee\b|"
     r"\bpay\s+to\s+apply\b|\bfee\s+to\s+(start|apply|join)\b"),
    ("commission_only",
     r"\bcommission[-\s]only\b|\bno\s+base\s+salary\b"),
    ("vague_employer", r"\b(confidential\s+company|leading\s+company|"
                       r"our\s+client)\b"),
]

THIN_DESCRIPTION_CHARS = 300
STALE_DAYS = 31


def _reason(code: str, severity: str, detail: str) -> dict:
    return {"code": code, "severity": severity, "detail": detail}


def url_dead(job: dict) -> Optional[bool]:
    """True/False from a recorded check, None when never checked.

    Accepts ``url_status`` ("dead"/"alive"/"ok"), ``http_status``
    (int) or ``url_dead`` (bool) recorded by whatever fetched it.
    """
    if isinstance(job.get("url_dead"), bool):
        return job["url_dead"]
    status = str(job.get("url_status") or "").strip().lower()
    if status in ("dead", "gone", "not_found", "404", "410"):
        return True
    if status in ("alive", "ok", "live", "200"):
        return False
    http = job.get("http_status")
    if isinstance(http, (int, float)) and not isinstance(http, bool):
        return int(http) in (404, 410) or int(http) >= 500
    return None


def quality_gate(job: dict, profile: Optional[dict] = None,
                 now: Optional[datetime] = None,
                 seen_keys: Optional[set] = None) -> dict:
    """Run the gate. Returns passed flag, hard reasons, warnings,
    and the sub-results (age, pay screen, route) for reuse."""
    profile = profile or {}
    hard: list[dict] = []
    warnings: list[dict] = []
    title = str(job.get("title") or "").strip()
    company = str(job.get("company") or "").strip()
    description = str(job.get("job_description") or "")
    url = job.get("apply_url") or job.get("job_url")

    if not company:
        hard.append(_reason("missing_company", "hard",
                            "no employer named"))
    if not title:
        hard.append(_reason("missing_title", "hard", "no role title"))
    if not url:
        hard.append(_reason("missing_url", "hard",
                            "no posting or apply URL"))
    dead = url_dead(job)
    if dead:
        hard.append(_reason("dead_url", "hard",
                            "recorded URL check says the posting is gone"))
    elif dead is None and url:
        warnings.append(_reason("url_unchecked", "warning",
                                "URL has no recorded liveness check"))

    age = true_age(job, now)
    if age["ring"] == "stale":
        hard.append(_reason("stale_posting", "hard",
                            f"posted {age['age_days']:g} days ago"))
    elif age["ring"] == "unknown":
        warnings.append(_reason("unknown_age", "warning",
                                "no usable posting date"))
    elif age["date_confidence"] == "medium":
        warnings.append(_reason("age_is_lower_bound", "warning",
                                "age from discovery date only; the "
                                "posting may be older"))

    if len(description.strip()) < THIN_DESCRIPTION_CHARS:
        # Warning, not hard: a legit short ATS posting must reach
        # review. The flag travels with the lead.
        warnings.append(_reason(
            "thin_content", "warning",
            f"description is {len(description.strip())} characters "
            f"(under {THIN_DESCRIPTION_CHARS}); kept for review"))

    low = (title + " " + description).lower()
    for code, pattern in RED_FLAG_PATTERNS:
        match = re.search(pattern, low)
        if match:
            severity = "warning" if code == "vague_employer" else "hard"
            quote = (title + " " + description)[
                max(0, match.start() - 40):match.end() + 40].strip()
            detail = f'quoted evidence: "...{quote}..."'
            if severity == "hard" and profile.get("scam_override"):
                warnings.append(_reason(
                    f"red_flag:{code}", "warning",
                    detail + " (user override, labelled)"))
                continue
            target = warnings if severity == "warning" else hard
            target.append(_reason(f"red_flag:{code}", severity, detail))

    seniority = parse_seniority(title, description)
    gap = seniority_gap(seniority["level"], profile.get("target_level")
                        or profile.get("seniority_level"))
    max_gap = int(profile.get("max_seniority_gap", 2))
    if gap is not None and gap > max_gap:
        # Hard only for an extreme gap (4+ levels, e.g. chief role
        # vs a junior target). A stretch title such as Head of
        # Product vs a senior target is a warning for the user.
        target_list = hard if gap >= 4 else warnings
        target_list.append(_reason(
            "seniority_mismatch",
            "hard" if gap >= 4 else "warning",
            f"role is {seniority['level']}, {gap} levels above the "
            f"profile target (max gap {max_gap})"))
    elif gap is not None and gap < -2:
        warnings.append(_reason(
            "seniority_below_profile", "warning",
            f"role is {seniority['level']}, well below profile level"))

    if seen_keys is not None:
        from .opportunity import dedupe_key
        key = dedupe_key(job)
        if key and key in seen_keys:
            hard.append(_reason("duplicate", "hard",
                                "same canonical URL or company+title "
                                "already seen"))

    pay = pay_from_job(job)
    screen = screen_pay(pay, profile.get("compensation"))
    if screen["verdict"] == "unpaid_or_bond":
        hard.append(_reason("unpaid_or_bond", "hard", screen["detail"]))
    elif screen["verdict"] == "below_floor":
        # Salary under the floor is a flag and a fit penalty, not a
        # hard out, unless the whole range is far below the floor
        # (top under 65 percent of floor, see compensation.py).
        if screen.get("far_below_floor"):
            hard.append(_reason("pay_below_floor", "hard",
                                screen["detail"] + "; far below floor"))
        else:
            warnings.append(_reason(
                "pay_below_floor", "warning",
                screen["detail"] + "; flagged, kept for review"))
    elif screen["verdict"] == "unknown_pay" and \
            profile.get("require_pay_range"):
        warnings.append(_reason("pay_not_stated", "warning",
                                "profile requires a stated pay range"))

    route = route_realism(job, profile)
    if route["blocked"]:
        hard.append(_reason("route_blocked", "hard",
                            "; ".join(route["reasons"])))

    return {"passed": not hard, "hard_reasons": hard,
            "warnings": warnings,
            "rejection_reasons": hard + warnings,
            "age": age, "pay": pay, "pay_screen": screen,
            "route": route, "seniority": seniority}


# Codes that keep a lead off the primary path (shown only in a
# manual-browse lane): stale, duplicate, unpaid/bond, too senior,
# location-blocked, dead.
PRIMARY_PATH_BLOCKERS = {
    "stale_posting", "duplicate", "unpaid_or_bond", "seniority_mismatch",
    "route_blocked", "dead_url", "missing_company", "pay_below_floor",
}


def primary_path_filter(jobs: list, profile: Optional[dict] = None,
                        now: Optional[datetime] = None) -> dict:
    """Split leads into the primary path and the filtered lane.

    Duplicates are detected across the batch. Filtered entries keep
    their structured reasons so nothing disappears silently.
    """
    from .opportunity import dedupe_key
    primary, filtered = [], []
    seen: set = set()
    for job in jobs or []:
        gate = quality_gate(job, profile, now, seen_keys=seen)
        key = dedupe_key(job)
        if key:
            seen.add(key)
        blockers = [r for r in gate["hard_reasons"]
                    if r["code"] in PRIMARY_PATH_BLOCKERS
                    or r["code"].startswith("red_flag:")]
        entry = {"job": job, "gate": gate}
        (filtered if blockers else primary).append(entry)
    return {"primary": primary, "filtered": filtered}
