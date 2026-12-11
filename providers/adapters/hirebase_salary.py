"""Hirebase salary-benchmark adapter (insights / salary-benchmark).

One capability: given a job title or a posting URL, return a market
salary benchmark -- median, p25, p75 and a confidence -- as a
``SalaryBenchmark`` (see ``providers/base.py``).

Fencing, same posture as every keyed source in this package:

* **Off without the user's own key.** The key comes from the
  ``HIREBASE_API_KEY`` environment variable (or an explicit argument
  sourced from the user's secret store by the calling code). It is
  never read from a file, never logged, and never written anywhere.
  Without it, :meth:`HirebaseSalaryProvider.benchmark` raises
  ``NotConnected`` carrying the connect link and what connecting
  unlocks, so the caller can show the connect step and fall through
  to the next tier (the self-built corpus) instead of blocking.
* **Free tier first.** Hirebase's free tier includes 5 salary
  benchmarks per month with no card; paid plans charge per benchmark
  after that. This adapter does not meter usage -- the caller owns
  the budget guard -- but ``FREE_TIER`` states the allowance so the
  connect step can quote it honestly.
* **Injectable transport.** All network access goes through one
  ``transport`` callable, ``transport(method, url, headers, body)``
  returning the decoded JSON payload as a dict. Tests inject a fake
  and never touch the network; the default transport is a single
  stdlib ``urllib`` POST with a timeout and a response size cap.
* **No invented numbers.** A payload without a usable median is an
  error, not a guess. Percentiles that arrive inverted are rejected
  rather than silently reordered. Amounts are annual figures in the
  payload's currency; no currency conversion is attempted anywhere.

Endpoint note: ``DEFAULT_BASE_URL`` names the insights
salary-benchmark route; it is a constructor parameter so it can be
corrected against the provider's current API documentation without
touching callers. Verify it before first live use.
"""

from __future__ import annotations

import inspect
import json
import os
from dataclasses import dataclass
from typing import Any, Callable, Optional
from urllib.request import Request, urlopen

PROVIDER_ID = "hirebase"
CAPABILITY = "salary_benchmark"
ENV_KEY = "HIREBASE_API_KEY"
CONNECT_URL = "https://hirebase.org/pricing"
FREE_TIER = ("Free tier: 5 salary benchmarks/month, no card required "
             "(paid plans charge per benchmark beyond that).")
DEFAULT_BASE_URL = "https://api.hirebase.org/v1/insights/salary-benchmark"
SOURCE = "hirebase"
TIER = "hirebase_direct"

# ---------------------------------------------------------------------
# Shared result type. ``providers/base.py`` is the canonical home of
# ``SalaryBenchmark`` and ``NotConnected``; import them when present
# and fall back to local equivalents with the same shape so this
# adapter works standalone. The coordinator can delete the fallback
# once base.py lands.
# ---------------------------------------------------------------------

try:  # pragma: no cover - exercised only once base.py exists
    from ..base import SalaryBenchmark
except Exception:  # ImportError, or base.py still being built
    try:
        from providers.base import SalaryBenchmark  # type: ignore
    except Exception:
        @dataclass
        class SalaryBenchmark:  # type: ignore[no-redef]
            """Market salary percentiles for one role.

            ``median``/``p25``/``p75`` are annual amounts in
            ``currency``; ``confidence`` is 0.0-1.0; ``n`` is the
            sample size behind the figures (0/None when the provider
            does not disclose it); ``source``/``tier`` name what
            served the result so it is never presented unlabelled.
            """

            median: Optional[float] = None
            p25: Optional[float] = None
            p75: Optional[float] = None
            confidence: float = 0.0
            n: Optional[int] = None
            source: str = ""
            tier: str = ""
            currency: Optional[str] = None


try:  # pragma: no cover - exercised only once base.py exists
    from ..base import NotConnected
except Exception:
    try:
        from providers.base import NotConnected  # type: ignore
    except Exception:
        class NotConnected(RuntimeError):  # type: ignore[no-redef]
            """A provider was asked to run before the user connected it.

            Carries the connect link and the environment variable the
            key belongs in, so the caller can run the connect step:
            show the link, say what it unlocks, wait -- and meanwhile
            serve the request from another tier.
            """

            def __init__(self, message: str = "", *, provider: str = "",
                         connect_url: str = "", env_key: str = "",
                         free_tier: str = ""):
                super().__init__(message)
                self.provider = provider
                self.connect_url = connect_url
                self.env_key = env_key
                self.free_tier = free_tier


class HirebaseError(RuntimeError):
    """The provider answered, but not with a usable benchmark."""


def _make_benchmark(**fields: Any) -> Any:
    """Build a SalaryBenchmark passing only fields it accepts.

    The canonical type may grow extra fields (or defaults); filtering
    by signature keeps this adapter compatible either way.
    """
    try:
        params = inspect.signature(SalaryBenchmark).parameters
        if not any(p.kind is inspect.Parameter.VAR_KEYWORD
                   for p in params.values()):
            fields = {k: v for k, v in fields.items() if k in params}
    except (TypeError, ValueError):
        pass
    return SalaryBenchmark(**fields)


def _not_connected() -> Exception:
    message = (
        f"Hirebase is not connected: no {ENV_KEY} in the environment. "
        f"Connect at {CONNECT_URL} and store the key as {ENV_KEY}. "
        f"{FREE_TIER} Until then, salary benchmarks fall through to "
        "the self-built corpus tier.")
    # Pass whichever keyword spellings the canonical NotConnected
    # accepts (key_env vs env_key, with/without tier/free_tier), then
    # mirror the rest as attributes so callers can read either name.
    offered = {"provider": PROVIDER_ID, "tier": TIER,
               "connect_url": CONNECT_URL, "key_env": ENV_KEY,
               "env_key": ENV_KEY, "free_tier": FREE_TIER}
    try:
        params = inspect.signature(NotConnected.__init__).parameters
        kwargs = {k: v for k, v in offered.items() if k in params}
    except (TypeError, ValueError):
        kwargs = {}
    try:
        exc = NotConnected(message, **kwargs)
    except TypeError:
        try:
            exc = NotConnected(message)
        except TypeError:
            exc = NotConnected()  # type: ignore[call-arg]
    for attr, value in offered.items():
        if getattr(exc, attr, None) in (None, ""):
            try:
                setattr(exc, attr, value)
            except Exception:
                pass
    return exc


# ---------------------------------------------------------------------
# Payload parsing (pure, fixture-tested)
# ---------------------------------------------------------------------

_CONFIDENCE_LABELS = {"very_high": 0.95, "high": 0.9, "medium": 0.6,
                      "moderate": 0.6, "low": 0.35, "very_low": 0.2,
                      "none": 0.0}


def _first(payload: dict, names: tuple) -> Any:
    for name in names:
        if payload.get(name) is not None:
            return payload[name]
    return None


def _as_float(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def normalise_confidence(value: Any, n: Optional[int] = None) -> float:
    """Provider confidence -> 0.0-1.0.

    Accepts a 0-1 fraction, a 0-100 percentage, or a word label.
    When the provider discloses no confidence, the sample size is
    the only honest signal; with neither, 0.5 says "unknown" rather
    than pretending precision.
    """
    if isinstance(value, str):
        label = value.strip().lower().replace(" ", "_").replace("-", "_")
        if label in _CONFIDENCE_LABELS:
            return _CONFIDENCE_LABELS[label]
        value = _as_float(value.rstrip("%"))
    number = _as_float(value)
    if number is not None:
        if number > 1.0:
            number = number / 100.0
        return max(0.0, min(1.0, number))
    if n:
        if n >= 100:
            return 0.95
        if n >= 30:
            return 0.8
        if n >= 10:
            return 0.6
        if n >= 5:
            return 0.4
        return 0.2
    return 0.5


def parse_payload(payload: Any) -> Any:
    """Parse an insights/salary-benchmark response -> SalaryBenchmark.

    Tolerates the usual envelope shapes (bare object, or nested
    under ``data``/``result``/``benchmark``) and field spellings.
    Raises :class:`HirebaseError` when no usable median is present
    or the percentiles contradict each other.
    """
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    if not isinstance(payload, dict):
        raise HirebaseError("Hirebase salary response was not an object")
    body = payload
    for key in ("data", "result", "benchmark", "salary_benchmark"):
        nested = payload.get(key)
        if isinstance(nested, dict) and nested:
            body = nested
            break

    median = _as_float(_first(body, ("median", "median_salary", "p50",
                                     "percentile_50", "salary_median")))
    p25 = _as_float(_first(body, ("p25", "percentile_25", "salary_p25",
                                  "lower_quartile")))
    p75 = _as_float(_first(body, ("p75", "percentile_75", "salary_p75",
                                  "upper_quartile")))
    if median is None or median <= 0:
        raise HirebaseError(
            "Hirebase salary response carried no usable median; "
            "refusing to invent one")
    for name, value in (("p25", p25), ("p75", p75)):
        if value is not None and value <= 0:
            raise HirebaseError(f"Hirebase {name} was not positive")
    if p25 is not None and p25 > median:
        raise HirebaseError("Hirebase p25 exceeded its median")
    if p75 is not None and p75 < median:
        raise HirebaseError("Hirebase p75 was below its median")

    raw_n = _first(body, ("n", "sample_size", "count", "samples",
                          "job_count", "postings"))
    n = int(raw_n) if _as_float(raw_n) is not None else None
    currency = _first(body, ("currency", "salary_currency"))
    return _make_benchmark(
        median=median, p25=p25, p75=p75,
        confidence=normalise_confidence(
            _first(body, ("confidence", "confidence_score",
                          "confidence_level")), n),
        n=n, source=SOURCE, tier=TIER,
        currency=str(currency).upper() if currency else None)


# ---------------------------------------------------------------------
# Transport + provider
# ---------------------------------------------------------------------

Transport = Callable[[str, str, dict, dict], dict]


def default_transport(method: str, url: str, headers: dict,
                      body: dict, *, timeout: float = 30.0,
                      max_bytes: int = 1_000_000) -> dict:
    """Single stdlib JSON request. Only used when no fake is injected."""
    request = Request(url, method=method,
                      data=json.dumps(body).encode("utf-8"),
                      headers={"Content-Type": "application/json",
                               "Accept": "application/json", **headers})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise HirebaseError("Hirebase salary response exceeded size cap")
    return json.loads(raw.decode("utf-8", errors="replace"))


class HirebaseSalaryProvider:
    """SalaryBenchmarkProvider backed by Hirebase insights.

    ``api_key`` defaults to the ``HIREBASE_API_KEY`` environment
    variable, read at call time so a key connected mid-session is
    picked up without rebuilding the provider.
    """

    provider_id = PROVIDER_ID
    capability = CAPABILITY
    env_key = ENV_KEY
    connect_url = CONNECT_URL
    free_tier = FREE_TIER

    def __init__(self, *, api_key: Optional[str] = None,
                 transport: Optional[Transport] = None,
                 base_url: str = DEFAULT_BASE_URL):
        self._api_key = api_key
        self._transport = transport or default_transport
        self.base_url = base_url

    def _key(self) -> Optional[str]:
        return self._api_key or os.environ.get(ENV_KEY) or None

    def connected(self) -> bool:
        return self._key() is not None

    def status(self) -> dict:
        """Capability probe for the connect step; never raises."""
        return {"provider": PROVIDER_ID, "capability": CAPABILITY,
                "connected": self.connected(), "env_key": ENV_KEY,
                "connect_url": CONNECT_URL, "free_tier": FREE_TIER,
                "tier": TIER}

    def benchmark(self, title: Optional[str] = None, *,
                  url: Optional[str] = None,
                  region: Optional[str] = None,
                  level: Optional[str] = None,
                  currency: Optional[str] = None) -> Any:
        """Benchmark by job title or posting URL -> SalaryBenchmark.

        Raises ``NotConnected`` (with connect link) when no key is
        configured, ``ValueError`` when neither title nor URL is
        given, and :class:`HirebaseError` on an unusable response.
        """
        title = str(title).strip() if title else None
        url = str(url).strip() if url else None
        if not title and not url:
            raise ValueError(
                "salary benchmark needs a job title or a posting URL")
        key = self._key()
        if not key:
            raise _not_connected()
        body: dict[str, Any] = {}
        if title:
            body["title"] = title
        if url:
            body["url"] = url
        if region:
            body["region"] = region
        if level:
            body["level"] = level
        if currency:
            body["currency"] = str(currency).upper()
        headers = {"Authorization": f"Bearer {key}"}
        payload = self._transport("POST", self.base_url, headers, body)
        result = parse_payload(payload)
        if getattr(result, "currency", None) is None and currency:
            try:
                result.currency = str(currency).upper()
            except Exception:
                pass
        return result
