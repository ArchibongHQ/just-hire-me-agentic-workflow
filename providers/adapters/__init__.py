"""Provider adapters. Each implements one or more capability protocols
from ``providers.jobs`` / ``salary`` / ``people`` / ``posts`` and stamps
its provider + tier on every result row."""

from .firecrawl import FirecrawlAdapter

__all__ = ["FirecrawlAdapter"]
