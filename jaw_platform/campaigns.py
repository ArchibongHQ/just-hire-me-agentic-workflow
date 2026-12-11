"""Generic campaign presets: starting points the user then tunes.

Presets carry no country, currency, employer, or role assumptions:
compensation floors and locations are left empty for the user to set.
Applying a preset never overwrites a value the user already set.
"""
from __future__ import annotations

import copy

PRESETS = {
    "focused_search": {
        "description": "Few roles, high bar. Quality over volume.",
        "targeting": {"min_fit": 70, "daily_cap": 5,
                      "rings": ["ring1", "ring2"]},
        "digest_per_day": 1, "automation_level": "approve_each",
    },
    "fresh_and_fast": {
        "description": "Freshness first: apply early while postings are "
                       "new, still approve-each.",
        "targeting": {"min_fit": 55, "daily_cap": 15,
                      "rings": ["ring1", "ring2"]},
        "digest_per_day": 3, "automation_level": "approve_each",
    },
    "remote_first": {
        "description": "Remote roles only, worldwide eligibility "
                       "preferred; user sets locations and comp floor.",
        "targeting": {"min_fit": 60, "daily_cap": 10,
                      "work_modes": ["remote"],
                      "rings": ["ring1", "ring2"]},
        "digest_per_day": 2, "automation_level": "approve_each",
    },
    "relocation_sponsorship": {
        "description": "Roles offering relocation and visa sponsorship; "
                       "evidence checklist playbook applies.",
        "targeting": {"min_fit": 60, "daily_cap": 8,
                      "eligibility": ["relocation_sponsorship"],
                      "rings": ["ring1", "ring2"]},
        "digest_per_day": 2, "automation_level": "approve_each",
    },
    "paid_internship": {
        "description": "Paid internships and early-career roles. Unpaid "
                       "postings are screened out by the quality gate.",
        "targeting": {"min_fit": 50, "daily_cap": 10,
                      "require_pay_stated": True,
                      "rings": ["ring1", "ring2"]},
        "digest_per_day": 2, "automation_level": "approve_each",
    },
    "career_switch": {
        "description": "Adjacent-role switch: stretch band allowed, "
                       "proof-fit evidence carries the packet.",
        "targeting": {"min_fit": 45, "daily_cap": 8,
                      "allow_stretch": True,
                      "rings": ["ring1", "ring2"]},
        "digest_per_day": 1, "automation_level": "approve_each",
    },
    "manual_browse_review": {
        "description": "Slow lane: older postings reviewed one at a "
                       "time, never bulk-approved.",
        "targeting": {"min_fit": 65, "daily_cap": 3,
                      "rings": ["ring3"]},
        "digest_per_day": 1, "automation_level": "approve_each",
    },
}


def list_presets():
    return [{"name": name, "description": p["description"]}
            for name, p in sorted(PRESETS.items())]


def get_preset(name):
    preset = PRESETS.get(str(name or "").strip().lower())
    if preset is None:
        raise ValueError("unknown preset; choose one of "
                         + ", ".join(sorted(PRESETS)))
    return copy.deepcopy(preset)


def apply_preset(profile, name):
    """Merge a preset under the user's own settings (user values win).

    Compensation floors are never set by a preset: if the profile has
    none, the result says so instead of inventing a number.
    """
    profile = copy.deepcopy(profile or {})
    preset = get_preset(name)
    merged = dict(preset)
    targeting = dict(preset.get("targeting") or {})
    targeting.update(profile.get("targeting") or {})
    merged["targeting"] = targeting
    for key, value in profile.items():
        if key != "targeting":
            merged[key] = value
    merged["preset"] = name
    merged["comp_floor_set"] = bool(
        (profile.get("comp_floor") or targeting.get("comp_floor")))
    if not merged["comp_floor_set"]:
        merged["note"] = ("No compensation floor set. Add your own per "
                          "currency before relying on pay screening.")
    return merged
