"""Phase 3 onboarding wizard: six steps, dry-run, replayable.

The wizard is a pure validator plus a summary builder. A dry run
saves nothing. A real run hands the summary to the caller's save
callback exactly once, and only when every step validates. The
same answers always produce the same summary, so onboarding can be
replayed safely.
"""

from __future__ import annotations

import re

STEPS = (
    ("identity", "Who you are: name and email"),
    ("target_roles", "Roles you want: titles"),
    ("locations", "Where you can work: home country, remote"),
    ("sources", "Discovery lanes to sweep"),
    ("profile_sources", "Proof sources: CV, GitHub, portfolio, "
                        "LinkedIn export"),
    ("review", "Review and confirm"),
)

KNOWN_LANES = ("greenhouse", "lever", "ashby", "workable",
               "smartrecruiters", "recruitee", "personio", "breezy",
               "hn_who_is_hiring", "github_jobs", "reddit_jobs",
               "rss", "linkedin")


def _problems(step, answers):
    data = answers.get(step) or {}
    if not isinstance(data, dict):
        return [f"{step}: answers must be an object"]
    if step == "identity":
        problems = []
        if not str(data.get("name") or "").strip():
            problems.append("identity: name required")
        email = str(data.get("email") or "").strip()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            problems.append("identity: valid email required")
        return problems
    if step == "target_roles":
        titles = data.get("titles") or []
        if not [t for t in titles if str(t).strip()]:
            return ["target_roles: at least one title required"]
        return []
    if step == "locations":
        if not str(data.get("home_country") or "").strip():
            return ["locations: home_country required"]
        return []
    if step == "sources":
        lanes = data.get("lanes") or []
        unknown = [lane for lane in lanes if lane not in KNOWN_LANES]
        if unknown:
            return [f"sources: unknown lanes {unknown}"]
        if not lanes:
            return ["sources: pick at least one lane"]
        return []
    if step == "profile_sources":
        return []  # optional; proof can be added later
    if step == "review":
        if data.get("confirm") is not True:
            return ["review: confirm must be true"]
        return []
    return [f"unknown step {step}"]


def run_onboarding(answers, *, dry_run=True, save=None):
    answers = answers or {}
    missing, problems = [], []
    for step, _label in STEPS:
        step_problems = _problems(step, answers)
        if step_problems:
            missing.append(step)
            problems.extend(step_problems)
    complete = not problems
    summary = None
    if complete:
        summary = {
            "name": str(answers["identity"]["name"]).strip(),
            "email": str(answers["identity"]["email"]).strip(),
            "titles": [str(t).strip() for t in
                       answers["target_roles"]["titles"]
                       if str(t).strip()],
            "home_country": str(
                answers["locations"]["home_country"]).strip(),
            "remote": bool(answers["locations"].get("remote")),
            "lanes": list(answers["sources"]["lanes"]),
            "profile_sources": dict(
                answers.get("profile_sources") or {}),
            "linkedin_note": "LinkedIn is hunt-only. The export zip "
                             "is a file you supply; nothing is "
                             "scraped and nothing is applied there.",
        }
    saved = False
    if complete and not dry_run and save is not None:
        save(summary)
        saved = True
    return {
        "steps": [{"id": step, "label": label,
                   "done": step not in missing}
                  for step, label in STEPS],
        "complete": complete, "missing": missing,
        "problems": problems, "dry_run": bool(dry_run),
        "saved": saved, "summary": summary,
        "note": ("Dry run: nothing was saved." if dry_run else
                 "Saved once, after every step validated."),
    }
