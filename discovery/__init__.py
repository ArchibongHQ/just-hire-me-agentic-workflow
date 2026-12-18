"""Discovery: find roles from official boards, feeds, and community
sources, and return them all as canonical job dicts.

See README.md in this package for the source contract, the canonical
shape, cadences, and the terms-of-service rules every adapter obeys.
Standard library only; tests run offline against fixtures.
"""

from . import (  # noqa: F401
    alerts,
    ats,
    ats_selected,
    budget,
    canonical,
    community,
    feeds,
    fetch,
    health,
    health_ui,
    jsearch,
    mirror,
    reach,
    regional,
    registry,
    safety,
    scan_history,
    scheduler,
    seeds,
)
from .canonical import dedupe_jobs, make_job  # noqa: F401
from .registry import REGISTRY, get_source, list_sources  # noqa: F401

__all__ = [
    "alerts", "ats", "ats_selected", "budget", "canonical", "community", "feeds",
    "fetch", "health", "health_ui", "jsearch", "mirror", "regional", "registry",
    "reach", "safety", "scan_history", "scheduler", "seeds", "REGISTRY", "get_source", "list_sources",
    "make_job", "dedupe_jobs",
]
