"""Salary-benchmark provider interface + query type."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol, runtime_checkable

from .base import SalaryBenchmark
from .jobs import normalize_city


@dataclass
class SalaryQuery:
    """Benchmark for a role in a place (or for one posting URL)."""

    title: str = ""
    city: Optional[str] = None
    country_code: Optional[str] = None
    remote: Optional[bool] = None
    level: Optional[str] = None     # e.g. "senior", when the provider takes it
    url: Optional[str] = None       # benchmark this posting, when supported

    @property
    def normalized_city(self) -> Optional[str]:
        return normalize_city(self.city)

    @property
    def location_text(self) -> Optional[str]:
        parts = [p for p in (self.normalized_city, self.country_code) if p]
        return ", ".join(parts) or None


@runtime_checkable
class SalaryBenchmarkProvider(Protocol):
    """Adapter contract: return percentiles with confidence + sample
    size, source and tier named. A benchmark with no sample size must
    say so (``n=None``), never invent one."""

    provider_id: str
    tier: str
    cost_rank: int

    def benchmark(self, query: SalaryQuery) -> SalaryBenchmark:
        ...
