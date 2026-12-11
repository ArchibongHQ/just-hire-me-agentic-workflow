"""Paid-source budget guard. Default budget: zero.

Any source that costs money per call -- a keyed aggregator, a paid
API -- runs only inside an explicit budget the user set. The default
is zero, which means *blocked*: enabling a keyed source is not enough,
the user must also approve a spend limit, in money and/or calls, for
a named period. This is deliberate. A discovery loop that can spend
is a discovery loop that can spend while nobody is watching.

The guard is pure bookkeeping: ``authorize(cost)`` decides before a
call, ``record(cost)`` books the spend after it. The caller persists
``to_dict()`` wherever it keeps state and restores with
``from_dict()``. Money is handled in integer minor units (cents) to
avoid float drift; helper constructors accept major units.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


class BudgetExceeded(RuntimeError):
    """A paid call was refused by the budget guard."""


@dataclass
class BudgetGuard:
    """Spend guard for one paid source (or all paid sources together).

    ``limit_cents=0`` (the default) blocks every paid call.
    ``call_limit=None`` means no separate call cap; ``call_limit=0``
    blocks every call. ``period`` is a label the caller manages
    (for example "2026-12"); ``reset(period)`` zeroes the counters
    when the period rolls over -- the guard never resets itself
    silently mid-period.
    """

    limit_cents: int = 0
    call_limit: int | None = None
    period: str = ""
    spent_cents: int = 0
    calls_made: int = 0
    currency: str = "USD"

    @classmethod
    def from_major(cls, limit_major, **kwargs):
        """Build with a limit in major units (e.g. 5.00 for $5)."""
        return cls(limit_cents=int(round(float(limit_major) * 100)),
                   **kwargs)

    @property
    def remaining_cents(self):
        return max(0, self.limit_cents - self.spent_cents)

    @property
    def remaining_calls(self):
        if self.call_limit is None:
            return None
        return max(0, self.call_limit - self.calls_made)

    def authorize(self, cost_cents=0):
        """Decision dict for one call costing ``cost_cents``.

        Returns ``{"allowed": bool, "reason": str, ...}`` and never
        raises, so callers can surface the reason. Use
        ``require(cost_cents)`` for the raising form.
        """
        cost_cents = int(cost_cents)
        if cost_cents < 0:
            return {"allowed": False,
                    "reason": "negative cost is not a real price"}
        if self.limit_cents <= 0 and cost_cents > 0:
            return {
                "allowed": False,
                "reason": "paid-source budget is zero (the default); "
                          "the user must set a budget before any "
                          "paid call runs",
                "remaining_cents": 0,
            }
        if cost_cents > self.remaining_cents:
            return {
                "allowed": False,
                "reason": f"call costs {cost_cents} cents but only "
                          f"{self.remaining_cents} cents remain in "
                          f"the {self.currency} budget"
                          + (f" for {self.period}" if self.period else ""),
                "remaining_cents": self.remaining_cents,
            }
        if self.call_limit is not None and self.calls_made >= self.call_limit:
            return {
                "allowed": False,
                "reason": f"call limit reached "
                          f"({self.calls_made}/{self.call_limit})",
                "remaining_calls": 0,
            }
        return {
            "allowed": True,
            "reason": "within budget",
            "remaining_cents": self.remaining_cents - cost_cents,
            "remaining_calls": (
                None if self.call_limit is None
                else self.call_limit - self.calls_made - 1),
        }

    def require(self, cost_cents=0):
        decision = self.authorize(cost_cents)
        if not decision["allowed"]:
            raise BudgetExceeded(decision["reason"])
        return decision

    def record(self, cost_cents=0, *, at=None):
        """Book a completed call. Call only after authorize() allowed
        it and the call actually happened."""
        self.spent_cents += int(cost_cents)
        self.calls_made += 1
        return {
            "spent_cents": self.spent_cents,
            "calls_made": self.calls_made,
            "remaining_cents": self.remaining_cents,
            "at": (at or datetime.now(timezone.utc)).isoformat()
            if not isinstance(at, str) else at,
        }

    def reset(self, period=""):
        self.period = period
        self.spent_cents = 0
        self.calls_made = 0

    def to_dict(self):
        return {
            "limit_cents": self.limit_cents,
            "call_limit": self.call_limit,
            "period": self.period,
            "spent_cents": self.spent_cents,
            "calls_made": self.calls_made,
            "currency": self.currency,
        }

    @classmethod
    def from_dict(cls, data):
        data = data or {}
        return cls(
            limit_cents=int(data.get("limit_cents") or 0),
            call_limit=data.get("call_limit"),
            period=str(data.get("period") or ""),
            spent_cents=int(data.get("spent_cents") or 0),
            calls_made=int(data.get("calls_made") or 0),
            currency=str(data.get("currency") or "USD"),
        )
