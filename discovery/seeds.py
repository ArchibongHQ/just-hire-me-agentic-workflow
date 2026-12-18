"""Employer seed list: format, loader, validation, source expansion.

Tier A discovery is driven by a seed list of target employers and the
ATS board each one publishes on. The seed list is a user-owned file;
this module defines its format and loads it without ever guessing a
board token -- a wrong token fetches some other company's board, so
every entry is explicit.

JSON format (a list, or an object with an ``employers`` list)::

    [
      {
        "company": "Example Fintech Ltd",
        "ats": "greenhouse",
        "board_token": "examplefintech",
        "priority": 1,
        "notes": "Recently funded; verify before ranking up"
      },
      {
        "company": "Sample Health Ltd",
        "ats": "workday",
        "tenant": "samplehealth",
        "site": "External",
        "wd_host": "wd5"
      }
    ]

CSV format: a header row with the same field names; empty cells are
ignored. Recognised fields per ATS are the registry ``config_keys``
for that source (minus ``company``, which is always present), plus
``priority`` (lower hunts first, default 5) and ``notes``.

An entry with ``"ats": "manual"`` records a target with no public
board endpoint: it is kept for the weekly manual sweep and expands to
no fetchable source. Inventing an endpoint for it would break the
no-scraping rule.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from .registry import ATS_SOURCE_IDS, get_source

# Config keys (besides company) each ATS seed must supply.
REQUIRED_KEYS = {
    "greenhouse": ("board_token",),
    "lever": ("site",),
    "ashby": ("org",),
    "workday": ("tenant", "site"),
    "smartrecruiters": ("company_id",),
    "workable": ("account",),
    "recruitee": ("company_slug",),
    "personio": ("company_slug",),
    "breezy": ("company_slug",),
    "bamboohr": ("company_slug",),
    "jazzhr": ("company_slug",),
    "teamtailor": ("company_slug",),
    "pinpoint": ("company_slug",),
    "rippling": ("board_slug",),
    "icims": ("portal",),
    "successfactors": ("host",),
    "oracle_hcm": ("host", "site_number"),
    "adp": ("cid", "cc_id"),
    "phenom": ("host",),
    "eightfold": ("host", "domain"),
    "manual": (),
}

OPTIONAL_KEYS = ("wd_host", "domain", "lang", "priority", "notes", "homepage")


@dataclass
class EmployerSeed:
    company: str
    ats: str
    config: dict = field(default_factory=dict)
    priority: int = 5
    notes: str = ""

    @property
    def fetchable(self):
        return self.ats in ATS_SOURCE_IDS

    def source_config(self):
        """Config dict for the ATS adapter (company included)."""
        config = dict(self.config)
        config["company"] = self.company
        return config

    def to_dict(self):
        return {
            "company": self.company,
            "ats": self.ats,
            **self.config,
            "priority": self.priority,
            "notes": self.notes,
        }


class SeedError(ValueError):
    """The seed list is malformed; message names every problem found."""


def _validate_entry(entry, index, problems):
    where = f"entry {index}"
    if not isinstance(entry, dict):
        problems.append(f"{where}: not an object")
        return None
    company = str(entry.get("company") or "").strip()
    ats = str(entry.get("ats") or "").strip().lower()
    if not company:
        problems.append(f"{where}: missing 'company'")
    if ats not in REQUIRED_KEYS:
        problems.append(
            f"{where} ({company or '?'}): unknown ats {ats!r}; "
            f"expected one of {sorted(REQUIRED_KEYS)}")
        return None
    config = {}
    for key in REQUIRED_KEYS[ats]:
        value = str(entry.get(key) or "").strip()
        if not value:
            problems.append(
                f"{where} ({company}): {ats} seed requires {key!r}")
        else:
            config[key] = value
    for key in OPTIONAL_KEYS:
        if key in ("priority", "notes"):
            continue
        value = str(entry.get(key) or "").strip()
        if value:
            config[key] = value
    try:
        priority = int(entry.get("priority") or 5)
    except (TypeError, ValueError):
        problems.append(f"{where} ({company}): priority is not a number")
        priority = 5
    if not company:
        return None
    return EmployerSeed(
        company=company, ats=ats, config=config, priority=priority,
        notes=str(entry.get("notes") or "").strip())


def parse_seeds(entries):
    """Validate raw entries; raise SeedError listing all problems."""
    if isinstance(entries, dict):
        entries = entries.get("employers") or []
    if not isinstance(entries, list):
        raise SeedError("seed list must be a list or {'employers': [...]}")
    problems = []
    seeds = []
    seen = set()
    for index, entry in enumerate(entries):
        seed = _validate_entry(entry, index, problems)
        if seed is None:
            continue
        identity = (seed.company.lower(), seed.ats,
                    tuple(sorted(seed.config.items())))
        if identity in seen:
            problems.append(
                f"entry {index} ({seed.company}): duplicate seed")
            continue
        seen.add(identity)
        seeds.append(seed)
    if problems:
        raise SeedError("invalid employer seed list:\n- "
                        + "\n- ".join(problems))
    return sorted(seeds, key=lambda s: (s.priority, s.company.lower()))


def load_seeds(path):
    """Load a seed list from a .json or .csv file."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".csv":
        return parse_seeds(list(csv.DictReader(io.StringIO(text))))
    return parse_seeds(json.loads(text))


def load_seeds_text(text, *, fmt="json"):
    if fmt == "csv":
        return parse_seeds(list(csv.DictReader(io.StringIO(text))))
    return parse_seeds(json.loads(text))


def expand_to_sources(seeds):
    """Expand seeds to fetchable source instances for the scheduler.

    Returns a list of dicts: ``source_id`` (registry id),
    ``instance_id`` (unique per employer board), ``company``,
    ``config`` (adapter config), ``cadence_hours`` (registry default),
    ``priority``. Manual seeds are skipped here; they belong to the
    weekly manual sweep.
    """
    instances = []
    for seed in seeds:
        if not seed.fetchable:
            continue
        definition = get_source(seed.ats)
        board_key = next(
            (seed.config[key] for key in REQUIRED_KEYS[seed.ats]
             if seed.config.get(key)), seed.company)
        instances.append({
            "source_id": seed.ats,
            "instance_id": f"{seed.ats}:{board_key}",
            "company": seed.company,
            "config": seed.source_config(),
            "cadence_hours": definition.cadence_hours,
            "priority": seed.priority,
        })
    return instances
