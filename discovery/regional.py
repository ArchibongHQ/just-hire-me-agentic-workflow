"""Regional boards weekly sweep + talent-platform profile checklist.

Two slow lanes that official-board discovery misses:

1. **Regional / field boards.** Boards serving the user's region or
   field (the examples below are Nigerian boards; swap in nursing,
   sales, engineering, or any local board for another hunt). Most
   offer no public endpoint and several forbid crawling, so the lane
   is a *weekly manual sweep*: a configured list, a due check, and a
   checklist of what to record per find. If a board offers an RSS/Atom
   feed, register it under the ``rss`` source instead and it leaves
   this lane. Sources serve the user's role and location, never the
   other way round: the shipped examples are starting points to edit,
   not defaults to obey.

2. **Talent platforms.** Profile-first platforms (examples: Andela,
   Turing) where the user maintains a profile and the platform
   matches them to roles. Nothing is scraped and no application is
   automated; the deliverable is a profile checklist the user works
   through, re-checked on the same weekly cadence. The rendered
   checklist also ships as ``TALENT-PLATFORMS.md`` in this package.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

WEEKLY_CADENCE_HOURS = 168

# Example configuration. Edit per user: region, field, boards.
# access is "manual" unless the board offers a feed ("feed" + feed_url,
# which then belongs to the rss source) -- never "crawl".
DEFAULT_REGIONAL_SWEEP = {
    "cadence_hours": WEEKLY_CADENCE_HOURS,
    "region": "",
    "field": "",
    "boards": [
        {"name": "Jobberman", "url": "https://www.jobberman.com/jobs",
         "access": "manual", "region": "Nigeria",
         "notes": "Example regional board; manual sweep only, "
                  "no crawling."},
        {"name": "MyJobMag", "url": "https://www.myjobmag.com",
         "access": "manual", "region": "Nigeria",
         "notes": "Example regional board; manual sweep only."},
        {"name": "Hot Nigerian Jobs",
         "url": "https://www.hotnigerianjobs.com",
         "access": "manual", "region": "Nigeria",
         "notes": "Example regional board; manual sweep only."},
    ],
    "record_per_find": [
        "company", "title", "location", "posting date as stated",
        "external apply URL (hunt the mirror if only in-board apply)",
        "salary range if stated", "closing date if stated",
    ],
    "rules": [
        "Sweep weekly; daily attention belongs to Tier A boards.",
        "Manual browsing only where a board offers no feed; never "
        "crawl a board whose terms forbid it.",
        "A find enters the same pipeline as any other lead: real "
        "posting date, freshness ring, fit gate, user approval.",
        "Prefer the employer's own posting (mirror hunt) over the "
        "board's internal apply.",
    ],
}

EXAMPLE_TALENT_PLATFORMS = [
    {"name": "Andela", "url": "https://andela.com",
     "notes": "Example talent platform; profile-first matching."},
    {"name": "Turing", "url": "https://www.turing.com",
     "notes": "Example talent platform; profile-first matching."},
]

# Each item: id, label, why it matters, how often to re-check.
TALENT_PLATFORM_CHECKLIST = [
    {"id": "headline", "label": "Headline states role family and "
     "strongest proof, not just a job title",
     "why": "Matchers and reviewers skim the headline first.",
     "recheck": "monthly"},
    {"id": "availability", "label": "Availability / start date is "
     "current and truthful",
     "why": "Stale availability silently removes matches.",
     "recheck": "weekly"},
    {"id": "work_authorisation", "label": "Work authorisation, "
     "location, and remote/relocation answers match the answer bank",
     "why": "One inconsistent answer can knock out a match.",
     "recheck": "monthly"},
    {"id": "skills_evidence", "label": "Every listed skill points at "
     "evidence (project, metric, link); nothing unsupported",
     "why": "Unsupported skills fail screening and erode trust.",
     "recheck": "monthly"},
    {"id": "assessments", "label": "Platform assessments/tests are "
     "completed and not expired",
     "why": "Expired assessments pause matching on many platforms.",
     "recheck": "weekly"},
    {"id": "rate_floor", "label": "Rate/salary expectation is at or "
     "above the approved floor, in the platform's currency/period",
     "why": "A low anchor follows every match the platform makes.",
     "recheck": "monthly"},
    {"id": "portfolio_links", "label": "Portfolio/proof links open "
     "and show current work",
     "why": "Dead links read as carelessness.",
     "recheck": "monthly"},
    {"id": "profile_photo_bio", "label": "Photo and bio are "
     "professional, current, and in the user's own voice",
     "why": "First-impression surface for human reviewers.",
     "recheck": "quarterly"},
    {"id": "response_time", "label": "Platform messages answered "
     "within one business day",
     "why": "Slow replies are a ranking signal on most platforms.",
     "recheck": "weekly"},
    {"id": "duplicate_profiles", "label": "Exactly one profile per "
     "platform, under the user's real name",
     "why": "Duplicates split history and can breach platform terms.",
     "recheck": "quarterly"},
]


def default_sweep_config():
    return copy.deepcopy(DEFAULT_REGIONAL_SWEEP)


def validate_sweep_config(config):
    """Problems with a sweep config; empty list means usable."""
    problems = []
    if not isinstance(config, dict):
        return ["sweep config must be an object"]
    cadence = config.get("cadence_hours", WEEKLY_CADENCE_HOURS)
    if not isinstance(cadence, (int, float)) or cadence <= 0:
        problems.append("cadence_hours must be a positive number")
    boards = config.get("boards")
    if not isinstance(boards, list) or not boards:
        problems.append("boards must be a non-empty list")
        boards = []
    for index, board in enumerate(boards):
        if not isinstance(board, dict) or not board.get("name") \
                or not board.get("url"):
            problems.append(f"board {index}: needs name and url")
            continue
        access = board.get("access", "manual")
        if access == "crawl":
            problems.append(
                f"board {index} ({board['name']}): crawling is not an "
                "access mode; use manual, or feed if the board "
                "offers one")
        elif access == "feed" and not board.get("feed_url"):
            problems.append(
                f"board {index} ({board['name']}): feed access needs "
                "feed_url (then register it under the rss source)")
        elif access not in ("manual", "feed"):
            problems.append(
                f"board {index} ({board['name']}): unknown access "
                f"{access!r}")
    return problems


def _parse(moment):
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return moment if moment.tzinfo else moment.replace(
            tzinfo=timezone.utc)
    return datetime.fromisoformat(str(moment).replace("Z", "+00:00"))


def sweep_due(config, *, last_sweep_at=None, now=None):
    """True when the weekly sweep is due (never swept = due)."""
    now = _parse(now) or datetime.now(timezone.utc)
    last = _parse(last_sweep_at)
    if last is None:
        return True
    cadence = float(config.get("cadence_hours", WEEKLY_CADENCE_HOURS))
    return now >= last + timedelta(hours=cadence)


def feed_boards(config):
    """Boards that offer a feed: hand these to the rss source."""
    return [board for board in config.get("boards", [])
            if board.get("access") == "feed" and board.get("feed_url")]


def manual_boards(config):
    return [board for board in config.get("boards", [])
            if board.get("access", "manual") == "manual"]


def render_talent_checklist(platforms=None):
    """The talent-platform profile checklist as Markdown."""
    platforms = platforms if platforms is not None \
        else EXAMPLE_TALENT_PLATFORMS
    lines = [
        "# Talent-platform profile checklist",
        "",
        "Profile-first platforms match the user to roles; the work is",
        "keeping the profile true, current, and evidenced. Nothing is",
        "scraped and no application is automated. Re-check weekly",
        "items on the regional-sweep cadence.",
        "",
        "## Platforms (examples -- edit per user)",
        "",
    ]
    for platform in platforms:
        lines.append(
            f"- **{platform['name']}** -- {platform['url']}"
            + (f" -- {platform['notes']}" if platform.get("notes")
               else ""))
    lines += ["", "## Checklist", ""]
    for item in TALENT_PLATFORM_CHECKLIST:
        lines.append(f"- [ ] **{item['label']}** "
                     f"(re-check: {item['recheck']})")
        lines.append(f"      Why: {item['why']}")
    lines += [
        "",
        "Rules: one truthful profile per platform; answers match the",
        "answer bank; rate expectation never below the approved",
        "floor; the user sends every message and accepts every match",
        "personally.",
        "",
    ]
    return "\n".join(lines)
