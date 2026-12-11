"""Firecrawl-agnostic data providers for the job hunt.

One interface per capability (jobs, salary, people, posts), a provider
catalogue with connect links and free tiers, a zero-default budget
guard, and a cheapest-first waterfall that names the tier that served
every result. Adapters live in ``providers.adapters``.
"""

from .base import (AuthFailed, BudgetExceeded, BudgetGuard, ExecPerson,
                   JobRow, NotConnected, OutOfCredits, PostItem,
                   ProviderError, SalaryBenchmark, WaterfallCandidate,
                   WaterfallExhausted, WaterfallResult, run_waterfall)
from .jobs import CITY_ALIASES, JobQuery, JobSearchProvider, normalize_city
from .people import PeopleProvider, PeopleQuery
from .posts import PostsProvider, PostsQuery
from .registry import CATALOGUE, capability_probe, connect_step, entries_for
from .salary import SalaryBenchmarkProvider, SalaryQuery

__all__ = [
    "AuthFailed", "BudgetExceeded", "BudgetGuard", "CITY_ALIASES",
    "CATALOGUE", "ExecPerson", "JobQuery", "JobRow", "JobSearchProvider",
    "NotConnected", "OutOfCredits", "PeopleProvider", "PeopleQuery",
    "PostItem", "PostsProvider", "PostsQuery", "ProviderError",
    "SalaryBenchmark", "SalaryBenchmarkProvider", "SalaryQuery",
    "WaterfallCandidate", "WaterfallExhausted", "WaterfallResult",
    "capability_probe", "connect_step", "entries_for", "normalize_city",
    "run_waterfall",
]
