"""Provider catalogue + capability probe + generalised connect step.

Step 1 of any hunt, generalised: probe which data providers are
connected, show each missing provider's connect link and what it would
unlock, then run the hunt with the tiers that are available. A missing
provider never blocks the hunt; the tiers that served are named in the
results instead.

Keys are read from the environment (populated from secure config by the
host). This module only checks presence; it never logs or returns a key
value. Some providers can also be reached through a hosted MCP client
whose credential lives outside the environment; pass those ids via
``mcp_clients`` so the probe reports them connected.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional

# Capability names used across the catalogue and the query modules.
CAP_JOBS = "jobs"
CAP_SALARY = "salary"
CAP_PEOPLE = "people"
CAP_POSTS = "posts"
CAP_WEB = "web_search_scrape"


@dataclass(frozen=True)
class ProviderEntry:
    id: str
    name: str
    capabilities: tuple
    connect_url: str
    key_env: str = ""            # "" = keyless, always available
    free_tier: str = ""
    unlocks: str = ""
    cost_rank: int = 50          # waterfall order hint: lower = cheaper
    tier: str = ""               # default tier label for its results
    notes: str = ""

    def __post_init__(self):
        if not self.tier:
            object.__setattr__(self, "tier", self.id)


CATALOGUE: tuple = (
    ProviderEntry(
        id="free_feeds", name="Free keyless job feeds",
        capabilities=(CAP_JOBS,), connect_url="", key_env="",
        free_tier="Keyless public feeds (remote-leaning); attribution terms apply.",
        unlocks="Zero-cost job rows with salary/apply link where the feed carries them.",
        cost_rank=0, tier="free_feeds",
    ),
    ProviderEntry(
        id="corpus", name="Own posting corpus",
        capabilities=(CAP_SALARY,), connect_url="", key_env="",
        free_tier="Built from postings already ingested; free, improves daily.",
        unlocks="Salary percentiles from your own corpus, labelled with sample size.",
        cost_rank=0, tier="corpus",
    ),
    ProviderEntry(
        id="web", name="Web search + scrape lane",
        capabilities=(CAP_POSTS, CAP_WEB), connect_url="", key_env="",
        free_tier="Search/scrape of public pages; no provider account needed.",
        unlocks="Talks, podcasts, blogs and public posts with dates and links.",
        cost_rank=1, tier="web",
    ),
    ProviderEntry(
        id="hirebase", name="Hirebase (direct)",
        capabilities=(CAP_JOBS, CAP_SALARY, CAP_PEOPLE),
        connect_url="https://www.hirebase.org/pricing",
        key_env="HIREBASE_API_KEY",
        free_tier="Free plan: 1,000 jobs + 100 companies + 5 salary benchmarks/mo, no card (vendor pricing page).",
        unlocks="Employer-board-first job rows with salary + apply link, salary "
                "benchmark percentiles, hiring-manager lookups.",
        cost_rank=2, tier="hirebase_direct",
    ),
    ProviderEntry(
        id="firecrawl", name="Firecrawl (jobs/people tools + Alexandria)",
        capabilities=(CAP_JOBS, CAP_SALARY, CAP_PEOPLE, CAP_POSTS, CAP_WEB),
        connect_url="https://alexandria.firecrawl.dev/go/jobtools",
        key_env="FIRECRAWL_API_KEY",
        free_tier="Free plan: 1,000 credits/mo (observed on the connected "
                  "account). Alexandria catalogue search is free; provider "
                  "calls bill credits per provider rate (Hirebase jobs "
                  "2/job, salary benchmark 168/report). One key reaches "
                  "many providers.",
        unlocks="Normalised jobs search, people search/enrich waterfall, and "
                "Alexandria routes to BlitzAPI, Hirebase, Apollo, HarvestAPI "
                "without separate accounts. Plugin route for chat harnesses: "
                "https://alexandria.firecrawl.dev/go/jobtools",
        cost_rank=3, tier="firecrawl",
        notes="Vendor claims for the jobtools launch (role/people counts) are "
              "marketing figures, not verified here; see providers/README.md.",
    ),
    ProviderEntry(
        id="hunter", name="Hunter (direct)",
        capabilities=(CAP_PEOPLE,),
        connect_url="https://hunter.io/users/sign_up",
        key_env="HUNTER_API_KEY",
        free_tier="Free plan: 50 credits/mo with API access (vendor pricing page).",
        unlocks="Domain-first work-email finder/verifier for a named company.",
        cost_rank=4, tier="hunter_direct",
    ),
    ProviderEntry(
        id="blitzapi", name="BlitzAPI (direct)",
        capabilities=(CAP_JOBS, CAP_PEOPLE),
        connect_url="https://app.blitz-api.ai",
        key_env="BLITZAPI_API_KEY",
        free_tier="1,000 free records, no card (vendor site); paid plans after.",
        unlocks="Broad LinkedIn-sourced job postings and people/email enrichment. "
                "Rows need ghost-risk + open-status checks before use.",
        cost_rank=5, tier="blitzapi_direct",
    ),
    ProviderEntry(
        id="apollo", name="Apollo (direct)",
        capabilities=(CAP_PEOPLE,),
        connect_url="https://www.apollo.io",
        key_env="APOLLO_API_KEY",
        free_tier="Small free credit allowance; people search may need a paid plan.",
        unlocks="People search by title/seniority/company and email enrichment.",
        cost_rank=6, tier="apollo_direct",
    ),
    ProviderEntry(
        id="apify", name="Apify (HarvestAPI actors, direct)",
        capabilities=(CAP_POSTS,),
        connect_url="https://apify.com",
        key_env="APIFY_API_KEY",
        free_tier="Monthly free credit on the platform; actors bill per result.",
        unlocks="Public LinkedIn profile/company posts via no-cookie actors; "
                "never uses the user's own LinkedIn session.",
        cost_rank=7, tier="apify_direct",
    ),
)

_BY_ID = {entry.id: entry for entry in CATALOGUE}


def get_entry(provider_id: str) -> Optional[ProviderEntry]:
    return _BY_ID.get(provider_id)


def entries_for(capability: str) -> list:
    """Catalogue entries offering a capability, cheapest first."""
    return sorted((e for e in CATALOGUE if capability in e.capabilities),
                  key=lambda e: e.cost_rank)


def capability_probe(env: Optional[Mapping] = None, *,
                     mcp_clients: Iterable[str] = ()) -> list:
    """Per-provider connected/missing status. Never returns key values.

    ``env`` defaults to ``os.environ``. ``mcp_clients`` names providers
    reachable through a hosted MCP client with its own credential store
    (for example ``{"firecrawl"}``), which count as connected even when
    no key is in the environment.
    """
    env = os.environ if env is None else env
    via_mcp = set(mcp_clients or ())
    rows = []
    for entry in CATALOGUE:
        if not entry.key_env:
            status, via = "connected", "keyless"
        elif env.get(entry.key_env):
            status, via = "connected", f"env:{entry.key_env}"
        elif entry.id in via_mcp:
            status, via = "connected", "mcp_client"
        else:
            status, via = "missing", ""
        rows.append({
            "id": entry.id, "name": entry.name, "status": status,
            "connected_via": via, "capabilities": list(entry.capabilities),
            "connect_url": entry.connect_url, "key_env": entry.key_env,
            "free_tier": entry.free_tier, "unlocks": entry.unlocks,
            "cost_rank": entry.cost_rank, "tier": entry.tier,
        })
    return rows


def connect_step(env: Optional[Mapping] = None, *,
                 mcp_clients: Iterable[str] = (),
                 capability: Optional[str] = None) -> dict:
    """Generalised step 1: connect instructions that never block the hunt.

    Returns available tiers, missing providers with connect link + what
    each unlocks + the env var to set, and a plain-text rendering. The
    hunt proceeds with available tiers either way; results name the tier
    that served them.
    """
    probe = capability_probe(env, mcp_clients=mcp_clients)
    if capability:
        probe = [r for r in probe if capability in r["capabilities"]]
    available = [r for r in probe if r["status"] == "connected"]
    missing = [r for r in probe if r["status"] != "connected"]
    lines = [
        "Provider check (this never blocks the hunt):",
        "Available now: " + (", ".join(
            f"{r['name']} [{r['tier']}]" for r in available) or "none"),
    ]
    for row in missing:
        lines.append(
            f"Optional: connect {row['name']} at {row['connect_url']} "
            f"and store the key as {row['key_env']} in secure config. "
            f"Unlocks: {row['unlocks']} Free tier: {row['free_tier']}")
    lines.append(
        "Continuing with the available tiers; every result names the "
        "tier that served it.")
    return {
        "blocking": False,
        "capability": capability,
        "available": available,
        "missing": missing,
        "text": "\n".join(lines),
    }
