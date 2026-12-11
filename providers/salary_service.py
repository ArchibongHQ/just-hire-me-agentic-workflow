"""Salary benchmark service: Hirebase -> corpus waterfall.

One entry point for pay screening and the benchmark card:

1. **Hirebase direct** (insights/salary-benchmark) when connected --
   median/p25/p75/confidence by job title or posting URL. Free tier
   is 5 benchmarks/month, so this tier is spent deliberately, first
   in the waterfall because it is the market figure.
2. **Self-built corpus** from the user's own ingested postings --
   free, always available, honestly labelled with its sample size;
   cold start is weak and says so.

Every result names the tier that served it (``source``/``tier``),
lists each attempt and why it fell through, and -- when Hirebase is
not connected -- carries the connect link and free-tier note so the
caller can run the connect step without blocking on it. A missing
key or a provider error never fails the request while the corpus
can answer; both tiers empty returns ``benchmark: None`` with the
attempts explaining why, never an invented figure.

Comparison: pass the user's floor-target-stretch benchmark dict
(``{floor, target, stretch, currency, period, region, level}``, the
shape stored by the state layer) and the result gains a
``comparison`` verdict for pay-screening wiring: ``below_floor``,
``inside`` (with position against target), or ``above_stretch``,
judged on the market median. Currency mismatch is a manual-review
verdict -- no conversion is attempted, matching
``scoring/compensation``. Amounts are annualised on both sides
before comparing (benchmark medians are annual; the dict's
``period`` scales floor/target/stretch).
"""

from __future__ import annotations

from typing import Any, Optional

try:
    from .adapters.corpus import (PERIOD_FACTORS, SalaryCorpus,
                                  confidence_for_n)
    from .adapters.hirebase_salary import (CONNECT_URL, ENV_KEY,
                                           FREE_TIER,
                                           HirebaseSalaryProvider,
                                           NotConnected)
except Exception:  # imported as a top-level module
    from providers.adapters.corpus import (  # type: ignore
        PERIOD_FACTORS, SalaryCorpus, confidence_for_n)
    from providers.adapters.hirebase_salary import (  # type: ignore
        CONNECT_URL, ENV_KEY, FREE_TIER, HirebaseSalaryProvider,
        NotConnected)

WATERFALL = ("hirebase", "corpus")


def benchmark_to_dict(benchmark: Any) -> Optional[dict]:
    """SalaryBenchmark -> plain dict (canonical or fallback shape)."""
    if benchmark is None:
        return None
    fields = ("median", "p25", "p75", "confidence", "n", "source",
              "tier", "currency")
    return {field: getattr(benchmark, field, None) for field in fields}


def confidence_label(confidence: Optional[float],
                     n: Optional[int] = None) -> str:
    """Grade word for a 0-1 confidence (sample size breaks ties)."""
    if confidence is None:
        return confidence_for_n(n or 0)[1]
    if confidence >= 0.9:
        return "very_high"
    if confidence >= 0.7:
        return "high"
    if confidence >= 0.5:
        return "medium"
    if confidence >= 0.3:
        return "low"
    if confidence > 0:
        return "very_low"
    return "none"


def _annualised(value: Any, period: Optional[str]) -> Optional[float]:
    if value is None:
        return None
    factor = PERIOD_FACTORS.get(str(period or "year").strip().lower(), 1)
    try:
        return float(value) * factor
    except (TypeError, ValueError):
        return None


def compare_to_floor_target_stretch(benchmark: Any,
                                    floor_target_stretch: Optional[dict]
                                    ) -> Optional[dict]:
    """Market median vs the user's floor-target-stretch dict.

    Verdicts: ``below_floor`` (median under the floor -- the market
    pays less than the minimum; roles at market will screen out),
    ``inside`` (median within floor..stretch; ``position`` says
    whether it sits below or at/above target), ``above_stretch``
    (median beyond stretch -- the benchmark table may be set low),
    ``currency_mismatch`` (manual review, never converted), and
    ``not_comparable`` (missing median or empty benchmark dict).
    p25/p75 context rides along so screening can see the spread,
    not just the middle.
    """
    if benchmark is None or not floor_target_stretch:
        return None
    median = getattr(benchmark, "median", None)
    if median is None:
        return {"verdict": "not_comparable",
                "detail": "benchmark carries no median"}
    bench_currency = getattr(benchmark, "currency", None)
    dict_currency = floor_target_stretch.get("currency")
    dict_currency = str(dict_currency).upper() if dict_currency else None
    if bench_currency and dict_currency \
            and str(bench_currency).upper() != dict_currency:
        return {"verdict": "currency_mismatch",
                "detail": f"market benchmark is {bench_currency}, "
                          f"floor-target-stretch is {dict_currency}; "
                          "manual review, no conversion attempted",
                "median": median, "currency": bench_currency,
                "benchmark_currency": dict_currency}
    period = floor_target_stretch.get("period")
    floor = _annualised(floor_target_stretch.get("floor"), period)
    target = _annualised(floor_target_stretch.get("target"), period)
    stretch = _annualised(floor_target_stretch.get("stretch"), period)
    if floor is None and target is None and stretch is None:
        return {"verdict": "not_comparable",
                "detail": "floor-target-stretch dict has no amounts"}
    currency = bench_currency or dict_currency
    if floor is not None and median < floor:
        verdict = "below_floor"
        detail = (f"market median {median:g} is below floor "
                  f"{floor:g} {currency or ''}/year".strip())
    elif stretch is not None and median > stretch:
        verdict = "above_stretch"
        detail = (f"market median {median:g} is above stretch "
                  f"{stretch:g} {currency or ''}/year".strip())
    else:
        verdict = "inside"
        detail = (f"market median {median:g} sits inside "
                  f"floor-target-stretch {currency or ''}/year".strip())
    position = None
    if target is not None:
        position = "at_or_above_target" if median >= target \
            else "below_target"
    p25, p75 = getattr(benchmark, "p25", None), getattr(benchmark, "p75", None)
    return {
        "verdict": verdict, "detail": detail, "position": position,
        "median": median, "p25": p25, "p75": p75,
        "floor": floor, "target": target, "stretch": stretch,
        "currency": currency,
        "median_vs_floor": round(median / floor, 3) if floor else None,
        "median_vs_target": round(median / target, 3) if target else None,
        "median_vs_stretch": round(median / stretch, 3) if stretch else None,
        "p75_reaches_floor": (p75 >= floor)
        if (p75 is not None and floor is not None) else None,
        "source": getattr(benchmark, "source", None),
    }


class SalaryService:
    """Waterfall over the salary tiers, with labelled attempts.

    Inject providers for tests or alternate wiring; defaults build a
    Hirebase provider (key from ``HIREBASE_API_KEY`` at call time)
    and a corpus at ``corpus_path`` (in-memory when omitted).
    """

    def __init__(self, *, hirebase: Optional[Any] = None,
                 corpus: Optional[Any] = None,
                 corpus_path: Optional[Any] = None):
        self.hirebase = hirebase if hirebase is not None \
            else HirebaseSalaryProvider()
        self.corpus = corpus if corpus is not None \
            else SalaryCorpus(corpus_path)

    def status(self) -> dict:
        """Per-tier capability probe for the connect step."""
        tiers = {}
        for name, provider in (("hirebase", self.hirebase),
                               ("corpus", self.corpus)):
            probe = getattr(provider, "status", None)
            tiers[name] = probe() if callable(probe) else {
                "provider": name, "connected": True}
        return {"capability": "salary_benchmark",
                "waterfall": list(WATERFALL), "tiers": tiers}

    def benchmark(self, title: Optional[str] = None, *,
                  url: Optional[str] = None,
                  region: Optional[str] = None,
                  level: Optional[str] = None,
                  currency: Optional[str] = None,
                  floor_target_stretch: Optional[dict] = None) -> dict:
        """Benchmark by title and/or posting URL, Hirebase -> corpus.

        Returns a dict: ``benchmark`` (SalaryBenchmark or None),
        ``benchmark_dict``, ``source``/``tier`` naming what served
        it, ``confidence`` + ``confidence_label``, ``n``, ``label``
        (human-readable provenance, incl. cold-start warning),
        ``attempts`` (each tier tried, status, detail), ``connect``
        (connect-step info when Hirebase is unconnected, else None),
        and ``comparison`` vs ``floor_target_stretch`` when given.
        """
        attempts: list = []
        connect: Optional[dict] = None
        benchmark = None
        label = ""

        # Tier 1: Hirebase direct.
        if title or url:
            try:
                benchmark = self.hirebase.benchmark(
                    title, url=url, region=region, level=level,
                    currency=currency)
                attempts.append({"provider": "hirebase",
                                 "status": "served",
                                 "detail": "insights/salary-benchmark"})
                label = ("Hirebase salary benchmark"
                         + (f" (n={benchmark.n})"
                            if getattr(benchmark, "n", None) else ""))
            except NotConnected as exc:
                connect = {
                    "provider": getattr(exc, "provider", "hirebase"),
                    "connect_url": getattr(exc, "connect_url",
                                           CONNECT_URL),
                    "env_key": getattr(exc, "env_key", ENV_KEY),
                    "free_tier": getattr(exc, "free_tier", FREE_TIER),
                    "unlocks": "market median/p25/p75 by title or "
                               "posting URL",
                }
                attempts.append({"provider": "hirebase",
                                 "status": "not_connected",
                                 "detail": str(exc)})
            except Exception as exc:  # provider error: fall through
                attempts.append({"provider": "hirebase",
                                 "status": "error",
                                 "detail": f"{type(exc).__name__}: {exc}"})
        else:
            attempts.append({"provider": "hirebase", "status": "skipped",
                             "detail": "needs a title or posting URL"})

        # Tier 2: self-built corpus (title-based; URL-only cannot).
        if benchmark is None:
            if title:
                try:
                    detail = self.corpus.benchmark_detail(
                        title, region, level=level, currency=currency)
                except Exception as exc:
                    attempts.append({
                        "provider": "corpus", "status": "error",
                        "detail": f"{type(exc).__name__}: {exc}"})
                    detail = None
                if detail is not None:
                    if detail["benchmark"] is not None:
                        benchmark = detail["benchmark"]
                        label = detail["label"]
                        attempts.append({"provider": "corpus",
                                         "status": "served",
                                         "detail": detail["label"]})
                    else:
                        attempts.append({"provider": "corpus",
                                         "status": "no_data",
                                         "detail": detail["label"]})
            else:
                attempts.append({
                    "provider": "corpus", "status": "skipped",
                    "detail": "corpus matches by title; a posting URL "
                              "alone cannot be benchmarked from it"})

        result = {
            "benchmark": benchmark,
            "benchmark_dict": benchmark_to_dict(benchmark),
            "source": getattr(benchmark, "source", None),
            "tier": getattr(benchmark, "tier", None),
            "confidence": getattr(benchmark, "confidence", None),
            "confidence_label": confidence_label(
                getattr(benchmark, "confidence", None),
                getattr(benchmark, "n", None)) if benchmark else "none",
            "n": getattr(benchmark, "n", None),
            "currency": getattr(benchmark, "currency", None),
            "label": label or "no salary benchmark available",
            "attempts": attempts,
            "connect": connect,
            "comparison": compare_to_floor_target_stretch(
                benchmark, floor_target_stretch),
        }
        return result
