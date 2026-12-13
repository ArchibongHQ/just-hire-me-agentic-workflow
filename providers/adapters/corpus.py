"""Self-built salary percentiles from the user's own ingested postings.

Every posting the workflow ingests with a stated salary feeds this
corpus. ``benchmark(title, region)`` then answers median/p25/p75
from those postings alone: free, no key, no network, and it improves
as discovery runs. The trade-off is stated plainly wherever the
result is labelled: **cold start is weak**. A benchmark built on
three postings says so -- sample size ``n`` is always carried, the
confidence grade is derived from ``n`` alone, and
:meth:`SalaryCorpus.benchmark_detail` spells out the cold-start
warning in words. Nothing here borrows authority it has not earned.

Rules:

* **One currency per benchmark, never converted.** Matched rows are
  grouped by currency; the largest group (or the requested currency)
  is used and the excluded count is reported in the detail dict.
  Rows with no currency form their own group and are labelled as
  currency-unknown.
* **Annualised at ingest.** Monthly/hourly/etc. salaries are scaled
  to annual figures with the same factors as ``scoring/compensation``
  (hour x 2080, day x 260, week x 52, month x 12), and the original
  period is kept on the row.
* **Ranges contribute their midpoint.** A posting stating
  100k-140k contributes 120k, once. It does not contribute both ends,
  which would double-count one employer's range as two data points.
* **Matching is tiered and labelled.** Exact normalised title first,
  then title-token overlap; level filters when given, with a
  labelled any-level fallback (confidence discounted) rather than a
  silent widening. ``match_scope`` in the detail dict says which
  tier served the answer.
* **Persistence is a plain JSON file** at a caller-supplied path,
  written atomically (temp file + rename). No path means in-memory
  only. A corrupt file raises instead of silently starting empty
  and losing the accumulated corpus.
"""

from __future__ import annotations

import inspect
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Optional

PROVIDER_ID = "corpus"
CAPABILITY = "salary_benchmark"
SOURCE = "corpus"
TIER = "self_built"
FREE_TIER = "Free: built from postings already ingested; no key, no network."

PERIOD_FACTORS = {"hour": 2080, "day": 260, "week": 52, "month": 12,
                  "year": 1}
_PERIOD_ALIASES = {"annual": "year", "annually": "year", "yearly": "year",
                   "monthly": "month", "hourly": "hour", "daily": "day",
                   "weekly": "week", "per_annum": "year"}

_REGION_ALIASES = {
    "usa": "us", "united states": "us", "united states of america": "us",
    "uk": "uk", "united kingdom": "uk", "great britain": "uk",
    "uae": "uae", "united arab emirates": "uae",
}

# Sample-size -> (confidence 0-1, grade label). Deliberately ungenerous:
# percentiles from a handful of postings are a hint, not a market rate.
_CONFIDENCE_BANDS = (
    (100, 0.95, "very_high"),
    (30, 0.8, "high"),
    (10, 0.6, "medium"),
    (5, 0.4, "low"),
    (1, 0.2, "very_low"),
    (0, 0.0, "none"),
)
COLD_START_N = 10  # below this, the label says "cold start" out loud


def confidence_for_n(n: int) -> tuple:
    """(confidence, grade) for a sample size. Pure and testable."""
    for threshold, confidence, grade in _CONFIDENCE_BANDS:
        if n >= threshold:
            return confidence, grade
    return 0.0, "none"  # pragma: no cover - band table ends at 0


# ---------------------------------------------------------------------
# Shared result type: canonical home is providers/base.py; local
# fallback with the same shape keeps this adapter standalone.
# ---------------------------------------------------------------------

try:  # pragma: no cover - exercised only once base.py exists
    from ..base import SalaryBenchmark
except Exception:
    try:
        from providers.base import SalaryBenchmark  # type: ignore
    except Exception:
        @dataclass
        class SalaryBenchmark:  # type: ignore[no-redef]
            """Market salary percentiles for one role (annual amounts
            in ``currency``; ``confidence`` 0.0-1.0; ``n`` the sample
            size; ``source``/``tier`` name what served the result)."""

            median: Optional[float] = None
            p25: Optional[float] = None
            p75: Optional[float] = None
            confidence: float = 0.0
            n: Optional[int] = None
            source: str = ""
            tier: str = ""
            currency: Optional[str] = None


def _make_benchmark(**fields: Any) -> Any:
    try:
        params = inspect.signature(SalaryBenchmark).parameters
        if not any(p.kind is inspect.Parameter.VAR_KEYWORD
                   for p in params.values()):
            fields = {k: v for k, v in fields.items() if k in params}
    except (TypeError, ValueError):
        pass
    return SalaryBenchmark(**fields)


# ---------------------------------------------------------------------
# Normalisation + percentiles (pure)
# ---------------------------------------------------------------------

def normalise_title(title: Any) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", str(title or "").lower())
    return " ".join(text.split())


def normalise_region(region: Any) -> str:
    text = " ".join(str(region or "").strip().lower().split())
    return _REGION_ALIASES.get(text, text)


def normalise_level(level: Any) -> str:
    return " ".join(str(level or "").strip().lower().split())


def percentile(sorted_values: list, fraction: float) -> float:
    """Linear-interpolation percentile of pre-sorted values."""
    if not sorted_values:
        raise ValueError("percentile of an empty sample")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = fraction * (len(sorted_values) - 1)
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    weight = rank - low
    return float(sorted_values[low] * (1 - weight)
                 + sorted_values[high] * weight)


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _row_salary(row: dict) -> Optional[float]:
    """Annualised salary for an ingested row, or None if unstated.

    Accepts ``salary`` (single figure) or ``salary_min``/``salary_max``
    (midpoint; one-sided ranges use the stated side). ``period``
    defaults to annual, matching how most postings state pay; the
    assumption is recorded on the stored row.
    """
    period = str(row.get("period") or row.get("salary_period")
                 or "year").strip().lower()
    period = _PERIOD_ALIASES.get(period, period)
    factor = PERIOD_FACTORS.get(period, 1)
    single = _as_float(row.get("salary"))
    if single is not None:
        return single * factor if single > 0 else None
    lo = _as_float(row.get("salary_min"))
    hi = _as_float(row.get("salary_max"))
    values = [v for v in (lo, hi) if v is not None and v > 0]
    if not values:
        return None
    return (sum(values) / len(values)) * factor


# ---------------------------------------------------------------------
# Corpus
# ---------------------------------------------------------------------

class SalaryCorpus:
    """Rolling salary corpus over ingested postings.

    ``path`` is the JSON persistence file (created on first save,
    loaded on construction when present). ``autosave`` writes after
    every ingest; turn it off for bulk loads and call :meth:`save`.
    """

    provider_id = PROVIDER_ID
    capability = CAPABILITY
    free_tier = FREE_TIER

    def __init__(self, path: Optional[Any] = None, *,
                 autosave: bool = True):
        self.path = Path(path) if path else None
        self.autosave = autosave
        self.rows: list = []
        self._seen_ids: set = set()
        if self.path and self.path.exists():
            self._load()

    # -- persistence --------------------------------------------------

    def _load(self) -> None:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError(
                f"salary corpus at {self.path} is unreadable ({exc}); "
                "refusing to start empty and lose it") from exc
        rows = payload.get("rows") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError(f"salary corpus at {self.path} has no rows list")
        for row in rows:
            if isinstance(row, dict) and _as_float(row.get("salary")):
                self.rows.append(row)
                if row.get("dedupe_id"):
                    self._seen_ids.add(str(row["dedupe_id"]))

    def save(self) -> Optional[Path]:
        """Atomically write the corpus JSON. No-op without a path."""
        if not self.path:
            return None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(
            {"version": 1, "source": SOURCE, "rows": self.rows},
            indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)
        return self.path

    # -- ingest ---------------------------------------------------------

    def ingest(self, rows: Iterable[dict]) -> dict:
        """Add postings: dicts with salary, title, region, level.

        Optional per row: ``salary_min``/``salary_max`` instead of
        ``salary``, ``currency``, ``period``, ``company``, and
        ``url``/``id`` (used to dedupe re-ingested postings; rows
        without either are always appended, since identical salaries
        from different employers are real data points).
        Returns ``{ingested, skipped, duplicates, total}``.
        """
        ingested = skipped = duplicates = 0
        for row in rows or []:
            if not isinstance(row, dict):
                skipped += 1
                continue
            title_key = normalise_title(row.get("title"))
            salary = _row_salary(row)
            if not title_key or salary is None:
                skipped += 1
                continue
            dedupe_id = row.get("url") or row.get("id") \
                or row.get("external_id")
            if dedupe_id and str(dedupe_id) in self._seen_ids:
                duplicates += 1
                continue
            period = str(row.get("period") or row.get("salary_period")
                         or "year").strip().lower()
            period = _PERIOD_ALIASES.get(period, period)
            currency = row.get("currency") or row.get("salary_currency")
            self.rows.append({
                "salary": round(salary, 2),  # annualised
                "title": str(row.get("title")).strip(),
                "title_key": title_key,
                "region": normalise_region(row.get("region")
                                           or row.get("location_region")),
                "level": normalise_level(row.get("level")
                                         or row.get("seniority")),
                "currency": str(currency).upper() if currency else None,
                "period": period,
                "company": row.get("company"),
                "source": row.get("source") or "hunt",
                "dedupe_id": str(dedupe_id) if dedupe_id else None,
            })
            if dedupe_id:
                self._seen_ids.add(str(dedupe_id))
            ingested += 1
        if ingested and self.autosave:
            self.save()
        return {"ingested": ingested, "skipped": skipped,
                "duplicates": duplicates, "total": len(self.rows)}

    def __len__(self) -> int:
        return len(self.rows)

    def status(self) -> dict:
        return {"provider": PROVIDER_ID, "capability": CAPABILITY,
                "connected": True, "rows": len(self.rows),
                "path": str(self.path) if self.path else None,
                "free_tier": FREE_TIER, "tier": TIER}

    # -- benchmark ------------------------------------------------------

    def _match(self, title: str, region: Optional[str],
               level: Optional[str]) -> tuple:
        """(rows, match_scope) using tiered, labelled matching."""
        title_key = normalise_title(title)
        region_key = normalise_region(region) if region else None
        level_key = normalise_level(level) if level else None

        def in_region(row):
            return region_key is None or row["region"] == region_key

        def in_level(row):
            return level_key is None or row["level"] == level_key

        exact = [r for r in self.rows
                 if r["title_key"] == title_key and in_region(r)]
        if level_key:
            levelled = [r for r in exact if in_level(r)]
            if levelled:
                return levelled, "exact_title_region_level"
            if exact:
                return exact, "exact_title_region_any_level"
        elif exact:
            return exact, "exact_title_region"

        query_tokens = set(title_key.split())
        if not query_tokens:
            return [], "none"
        token_rows = []
        for row in self.rows:
            if not in_region(row):
                continue
            row_tokens = set(row["title_key"].split())
            if query_tokens <= row_tokens or row_tokens <= query_tokens:
                token_rows.append(row)
        if level_key:
            levelled = [r for r in token_rows if in_level(r)]
            if levelled:
                return levelled, "title_tokens_region_level"
            if token_rows:
                return token_rows, "title_tokens_region_any_level"
        elif token_rows:
            return token_rows, "title_tokens_region"
        return [], "none"

    def benchmark_detail(self, title: str, region: Optional[str] = None,
                         *, level: Optional[str] = None,
                         currency: Optional[str] = None) -> dict:
        """Benchmark plus the honest label around it.

        Returns ``{benchmark, n, confidence, confidence_grade, label,
        match_scope, currency, excluded_other_currency, cold_start}``.
        ``benchmark`` is None when the corpus has nothing matching --
        stated, never papered over with a neighbouring role's pay.
        """
        matched, scope = self._match(title, region, level)
        if currency:
            wanted = str(currency).upper()
            chosen = [r for r in matched if r["currency"] == wanted]
            excluded = len(matched) - len(chosen)
            chosen_currency: Optional[str] = wanted
        elif matched:
            groups: dict = {}
            for row in matched:
                groups.setdefault(row["currency"], []).append(row)
            chosen_currency, chosen = max(
                groups.items(), key=lambda item: len(item[1]))
            excluded = len(matched) - len(chosen)
        else:
            chosen, chosen_currency, excluded = [], None, 0

        n = len(chosen)
        if n == 0:
            return {"benchmark": None, "n": 0, "confidence": 0.0,
                    "confidence_grade": "none",
                    "label": ("no ingested postings match this title"
                              + (f" in {region}" if region else "")
                              + " yet; corpus cannot answer"),
                    "match_scope": scope, "currency": chosen_currency,
                    "excluded_other_currency": excluded,
                    "bias": "no data yet; seed example not counted",
                    "cold_start": True}

        values = sorted(r["salary"] for r in chosen)
        confidence, grade = confidence_for_n(n)
        if scope.endswith("any_level"):
            confidence = round(confidence * 0.8, 3)  # widened match
        if scope.startswith("title_tokens"):
            confidence = round(confidence * 0.9, 3)  # fuzzy title
        cold_start = n < COLD_START_N
        label = (f"self-built from {n} ingested posting"
                 f"{'s' if n != 1 else ''} ({scope.replace('_', ' ')})"
                 + (f", {chosen_currency}" if chosen_currency
                    else ", currency not stated on postings")
                 + ("; cold start -- weak, treat as a hint not a "
                    "market rate" if cold_start else "")
                 + (f"; {excluded} posting(s) in other currencies "
                    "excluded, never converted" if excluded else ""))
        benchmark = _make_benchmark(
            median=round(percentile(values, 0.5), 2),
            p25=round(percentile(values, 0.25), 2),
            p75=round(percentile(values, 0.75), 2),
            confidence=confidence, n=n, source=SOURCE, tier=TIER,
            currency=chosen_currency)
        return {"benchmark": benchmark, "n": n,
                "confidence": confidence, "confidence_grade": grade,
                "label": label, "match_scope": scope,
                "currency": chosen_currency,
                "excluded_other_currency": excluded,
                "bias": _bias_label(chosen),
                "cold_start": cold_start}

    def benchmark(self, title: str, region: Optional[str] = None, *,
                  level: Optional[str] = None,
                  currency: Optional[str] = None) -> Optional[Any]:
        """SalaryBenchmark for title/region, or None if no data."""
        return self.benchmark_detail(
            title, region, level=level, currency=currency)["benchmark"]


def _bias_label(rows):
    """Seed bias stated plainly until hunt postings outweigh it."""
    seed = sum(1 for r in rows if r.get("source") == "seed_example")
    hunt = len(rows) - seed
    if seed and not hunt:
        return ("seed example only: biased starting table, not market "
                "data; hunts replace it as salary postings arrive")
    if seed and hunt <= seed:
        return (f"seed example still {seed} of {len(rows)} rows: "
                "biased until hunt postings outweigh the seed")
    if seed:
        return (f"hunt postings outweigh seed ({hunt} hunt, "
                f"{seed} seed): bias fading")
    return "hunt postings only: reflects sources hunted, not the market"


# Seed example mirroring the editable benchmark table. Labelled
# seed_example on every row; never presented as market data.
_SEED_TABLE = [
    ("Nigeria", "NGN", "month", "Associate", 500_000),
    ("Nigeria", "NGN", "month", "Mid", 900_000),
    ("Nigeria", "NGN", "month", "Senior", 1_500_000),
    ("Nigeria", "NGN", "month", "Lead/Principal", 2_000_000),
    ("Nigeria", "NGN", "month", "Director/VP", 2_800_000),
    ("US", "USD", "year", "Associate", 110_000),
    ("US", "USD", "year", "Mid", 165_000),
    ("US", "USD", "year", "Senior", 190_000),
    ("US", "USD", "year", "Lead/Principal", 230_000),
    ("US", "USD", "year", "Director/VP", 270_000),
    ("UK", "GBP", "year", "Associate", 55_000),
    ("UK", "GBP", "year", "Mid", 80_000),
    ("UK", "GBP", "year", "Senior", 105_000),
    ("UK", "GBP", "year", "Lead/Principal", 130_000),
    ("UK", "GBP", "year", "Director/VP", 170_000),
    ("EU", "EUR", "year", "Associate", 58_000),
    ("EU", "EUR", "year", "Mid", 78_000),
    ("EU", "EUR", "year", "Senior", 100_000),
    ("EU", "EUR", "year", "Lead/Principal", 120_000),
    ("EU", "EUR", "year", "Director/VP", 150_000),
    ("UAE", "AED", "month", "Associate", 16_000),
    ("UAE", "AED", "month", "Mid", 24_000),
    ("UAE", "AED", "month", "Senior", 32_000),
    ("UAE", "AED", "month", "Lead/Principal", 38_000),
    ("UAE", "AED", "month", "Director/VP", 55_000),
]


def seed_rows(title="Product Manager"):
    return [{"title": title, "salary": target, "region": region,
             "currency": currency, "period": period, "level": level,
             "source": "seed_example",
             "id": f"seed:{region}:{level}"}
            for region, currency, period, level, target in _SEED_TABLE]
