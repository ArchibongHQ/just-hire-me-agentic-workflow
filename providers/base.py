"""Provider foundation: result types, errors, budget guard, waterfall.

Every data provider (job aggregators, salary benchmarks, people search,
post research) sits behind the same small contract so the hunt is never
locked to one vendor:

- Results are typed dataclasses that always name the ``provider`` and the
  ``tier`` that served them. A fallback is never silent: the tier label
  travels with every row.
- Paid calls run only inside a :class:`BudgetGuard` cap the user set.
  The default cap is zero, which refuses every paid call.
- :func:`run_waterfall` tries adapters cheapest-first, skips providers
  that are not connected, records every attempt, and names the tier that
  finally served the result.

Standard library only. Keys come from the environment / secure config,
never from code or files in this package.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Literal, Optional

RoleKind = Literal["hiring_manager", "vp_clevel", "founder", "other"]
PostKind = Literal["linkedin", "x", "talk", "podcast", "blog", "company_news"]

ROLE_KINDS = ("hiring_manager", "vp_clevel", "founder", "other")
POST_KINDS = ("linkedin", "x", "talk", "podcast", "blog", "company_news")


# --------------------------------------------------------------------------
# Result types
# --------------------------------------------------------------------------

@dataclass
class JobRow:
    """One job posting from any provider, normalised."""

    title: str = ""
    company: str = ""
    location: Optional[str] = None
    remote: Optional[bool] = None
    salary_min: Optional[float] = None
    salary_max: Optional[float] = None
    salary_currency: Optional[str] = None
    salary_period: str = "year"  # period salary figures were stated in
    salary_period_min: Optional[float] = None  # stated-period low
    salary_period_max: Optional[float] = None  # stated-period high
    date_posted: Optional[str] = None  # ISO date/datetime as reported
    apply_url: Optional[str] = None    # employer apply link, preferred
    source_url: Optional[str] = None   # where the row was found
    provider: str = ""
    tier: str = ""
    is_recruiter: bool = False         # staffing / recruiting agency row
    raw: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class SalaryBenchmark:
    """Market salary percentiles for a role, with sample size."""

    median: Optional[float] = None
    p25: Optional[float] = None
    p75: Optional[float] = None
    confidence: Optional[float] = None  # 0..1 as reported/derived
    n: Optional[int] = None             # sample size behind the figures
    source: str = ""
    tier: str = ""
    currency: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExecPerson:
    """A person who may own a hire, with contact-verification state."""

    name: str = ""
    title: str = ""
    company: str = ""
    linkedin_url: Optional[str] = None
    email: Optional[str] = None
    email_verified: bool = False
    ownership_confidence: Optional[float] = None  # 0..1, shown to the user
    role_kind: RoleKind = "other"
    do_not_contact: bool = False
    provider: str = ""
    tier: str = ""

    def __post_init__(self):
        if self.role_kind not in ROLE_KINDS:
            self.role_kind = "other"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class PostItem:
    """One dated, linked public item by/about a person or company."""

    kind: PostKind = "blog"
    title: str = ""
    url: str = ""
    date: Optional[str] = None   # ISO date as reported; never guessed
    quote: str = ""              # short verbatim excerpt, when available
    provider: str = ""
    tier: str = ""

    def __post_init__(self):
        if self.kind not in POST_KINDS:
            self.kind = "blog"

    def to_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

class ProviderError(RuntimeError):
    """Base error; always names the provider and tier that failed."""

    def __init__(self, message: str, *, provider: str = "", tier: str = ""):
        super().__init__(message)
        self.provider = provider
        self.tier = tier


class NotConnected(ProviderError):
    """Provider has no usable key/connection. Carries the connect link so
    the caller can show the generalised connect step instead of blocking."""

    def __init__(self, message: str, *, provider: str = "", tier: str = "",
                 connect_url: str = "", key_env: str = ""):
        super().__init__(message, provider=provider, tier=tier)
        self.connect_url = connect_url
        self.key_env = key_env


class OutOfCredits(ProviderError):
    """Provider balance/allowance exhausted. Route to the next tier and
    say so; never retry blindly."""


class AuthFailed(ProviderError):
    """Provider rejected the key. Only the key owner can rotate it."""


class BudgetExceeded(ProviderError):
    """The budget guard refused a paid call (default cap is zero)."""


class WaterfallExhausted(ProviderError):
    """Every candidate was skipped or failed. ``attempts`` says why."""

    def __init__(self, message: str, *, attempts: Optional[list] = None):
        super().__init__(message)
        self.attempts = attempts or []


# --------------------------------------------------------------------------
# Budget guard
# --------------------------------------------------------------------------

@dataclass
class BudgetGuard:
    """Spend guard for paid provider calls. Default: zero paid spend.

    A call is "paid" when it costs credits and/or money. Free calls
    (keyless feeds, catalogue reads, credit-balance checks) always pass.
    Credit spend draws first on ``free_credit_cap``, an explicit cap on
    credits from a provider's free-tier allowance, which may be spent
    with reporting, then on ``cap_credits`` (paid credits). Money
    (``cap_cents``) is separate and stays zero until the user approves
    spend. All caps default to zero: no cap set, no credit call runs.
    ``authorize`` decides before a call, ``record`` books the actual
    spend after it, so a run can report exactly what it used and which
    allowance funded it. Money is integer minor units (cents).
    """

    cap_credits: int = 0
    free_credit_cap: int = 0
    cap_cents: int = 0
    spent_credits: int = 0
    spent_free_credits: int = 0
    spent_cents: int = 0
    calls_made: int = 0
    currency: str = "USD"
    period: str = ""

    @property
    def remaining_free_credits(self) -> int:
        return max(0, self.free_credit_cap - self.spent_free_credits)

    @property
    def remaining_paid_credits(self) -> int:
        return max(0, self.cap_credits - self.spent_credits)

    @property
    def remaining_credits(self) -> int:
        return self.remaining_free_credits + self.remaining_paid_credits

    @property
    def remaining_cents(self) -> int:
        return max(0, self.cap_cents - self.spent_cents)

    def authorize(self, *, credits: int = 0, cents: int = 0,
                  paid: Optional[bool] = None) -> dict:
        """Decision dict for one call; never raises."""
        credits, cents = int(credits), int(cents)
        if credits < 0 or cents < 0:
            return {"allowed": False, "reason": "negative cost is not a real price"}
        is_paid = (credits > 0 or cents > 0) if paid is None else bool(paid)
        if not is_paid:
            return {"allowed": True, "reason": "free call",
                    "remaining_credits": self.remaining_credits,
                    "remaining_cents": self.remaining_cents}
        if self.cap_credits <= 0 and self.free_credit_cap <= 0 \
                and self.cap_cents <= 0:
            return {"allowed": False,
                    "reason": "spend caps are zero (the default); set a "
                              "free-tier credit cap (reported) or approve "
                              "paid spend before any credit provider call runs",
                    "remaining_credits": 0, "remaining_cents": 0}
        if credits > self.remaining_credits:
            return {"allowed": False,
                    "reason": f"call may spend {credits} credits but only "
                              f"{self.remaining_credits} remain "
                              f"({self.remaining_free_credits} free-tier + "
                              f"{self.remaining_paid_credits} paid)",
                    "remaining_credits": self.remaining_credits}
        if cents > self.remaining_cents:
            return {"allowed": False,
                    "reason": f"call may spend {cents} cents but only "
                              f"{self.remaining_cents} remain in the "
                              f"{self.currency} cap",
                    "remaining_cents": self.remaining_cents}
        free_part = min(credits, self.remaining_free_credits)
        return {"allowed": True, "reason": "within cap",
                "free_credits": free_part,
                "paid_credits": credits - free_part,
                "remaining_credits": self.remaining_credits - credits,
                "remaining_cents": self.remaining_cents - cents}

    def require(self, *, credits: int = 0, cents: int = 0,
                paid: Optional[bool] = None, provider: str = "",
                tier: str = "") -> dict:
        decision = self.authorize(credits=credits, cents=cents, paid=paid)
        if not decision["allowed"]:
            raise BudgetExceeded(decision["reason"],
                                 provider=provider, tier=tier)
        return decision

    def record(self, *, credits: int = 0, cents: int = 0) -> dict:
        """Book a completed call's actual spend (free-tier credits first)."""
        credits = int(credits)
        free_part = min(credits, self.remaining_free_credits)
        self.spent_free_credits += free_part
        self.spent_credits += credits - free_part
        self.spent_cents += int(cents)
        self.calls_made += 1
        return self.to_dict()

    def to_dict(self) -> dict:
        return {
            "cap_credits": self.cap_credits,
            "free_credit_cap": self.free_credit_cap,
            "cap_cents": self.cap_cents,
            "spent_credits": self.spent_credits,
            "spent_free_credits": self.spent_free_credits,
            "spent_cents": self.spent_cents, "calls_made": self.calls_made,
            "remaining_credits": self.remaining_credits,
            "remaining_cents": self.remaining_cents,
            "currency": self.currency, "period": self.period,
        }

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> "BudgetGuard":
        data = data or {}
        return cls(
            cap_credits=int(data.get("cap_credits") or 0),
            free_credit_cap=int(data.get("free_credit_cap") or 0),
            cap_cents=int(data.get("cap_cents") or 0),
            spent_credits=int(data.get("spent_credits") or 0),
            spent_free_credits=int(data.get("spent_free_credits") or 0),
            spent_cents=int(data.get("spent_cents") or 0),
            calls_made=int(data.get("calls_made") or 0),
            currency=str(data.get("currency") or "USD"),
            period=str(data.get("period") or ""),
        )


# --------------------------------------------------------------------------
# Waterfall
# --------------------------------------------------------------------------

@dataclass
class WaterfallCandidate:
    """One adapter attempt: cheapest ``cost_rank`` first."""

    name: str                       # provider id, e.g. "hirebase"
    tier: str                       # tier label stamped on results
    cost_rank: int                  # lower = cheaper / tried earlier
    call: Callable[[], Any]         # zero-arg callable doing the work
    connected: bool = True
    connect_url: str = ""
    key_env: str = ""


@dataclass
class WaterfallResult:
    value: Any
    provider: str
    tier: str
    attempts: list = field(default_factory=list)  # every skip/failure, named

    @property
    def downgraded(self) -> bool:
        """True when a cheaper tier was skipped/failed before this one."""
        return any(a["status"] != "ok" for a in self.attempts[:-1])


def _stamp(value: Any, provider: str, tier: str) -> None:
    """Name the serving tier on result rows that do not carry one yet."""
    items = value if isinstance(value, (list, tuple)) else [value]
    for item in items:
        if hasattr(item, "provider") and not getattr(item, "provider"):
            item.provider = provider
        if hasattr(item, "tier") and not getattr(item, "tier"):
            item.tier = tier
        if hasattr(item, "source") and not getattr(item, "source"):
            item.source = provider


def run_waterfall(candidates, *, accept_empty: bool = False) -> WaterfallResult:
    """Try adapters cheapest-first; skip not-connected; never downgrade
    silently.

    Every skip and failure is recorded in ``attempts`` with its reason,
    and the returned result names the provider + tier that served it, so
    callers can tell the user exactly which tier produced the rows. An
    empty result (``None`` or ``[]``) falls through to the next tier
    unless ``accept_empty`` is set. Raises :class:`WaterfallExhausted`
    when nothing serves.
    """
    attempts: list = []
    for cand in sorted(candidates, key=lambda c: c.cost_rank):
        if not cand.connected:
            attempts.append({
                "provider": cand.name, "tier": cand.tier,
                "status": "skipped_not_connected",
                "reason": f"no key/connection; connect at {cand.connect_url}"
                          + (f" and set {cand.key_env}" if cand.key_env else ""),
                "connect_url": cand.connect_url, "key_env": cand.key_env,
            })
            continue
        try:
            value = cand.call()
        except NotConnected as exc:
            attempts.append({
                "provider": cand.name, "tier": cand.tier,
                "status": "skipped_not_connected", "reason": str(exc),
                "connect_url": exc.connect_url or cand.connect_url,
                "key_env": exc.key_env or cand.key_env,
            })
            continue
        except (OutOfCredits, AuthFailed, BudgetExceeded, ProviderError) as exc:
            attempts.append({
                "provider": cand.name, "tier": cand.tier,
                "status": type(exc).__name__, "reason": str(exc),
            })
            continue
        if not accept_empty and (value is None or value == []):
            attempts.append({
                "provider": cand.name, "tier": cand.tier,
                "status": "empty", "reason": "provider returned no rows",
            })
            continue
        attempts.append({"provider": cand.name, "tier": cand.tier,
                         "status": "ok", "reason": ""})
        _stamp(value, cand.name, cand.tier)
        return WaterfallResult(value=value, provider=cand.name,
                               tier=cand.tier, attempts=attempts)
    raise WaterfallExhausted(
        "no provider tier served the request; see attempts for each "
        "skip/failure and its connect link", attempts=attempts)
