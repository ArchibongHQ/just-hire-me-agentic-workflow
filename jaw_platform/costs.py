"""LLM cost tracking with a hard budget cap.

Prices are user-supplied (per 1,000 tokens, in the user's currency);
this package ships no price table, because prices change and a stale
table would silently misstate spend. The cap is a hard stop: a call
that would cross it is refused before it is made, never after.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


class BudgetExceeded(Exception):
    """Raised before a call that would cross the budget cap."""


@dataclass
class UsageRecord:
    provider: str
    model: str
    task: str
    input_tokens: int
    output_tokens: int
    cost: float
    at: str = ""

    def to_dict(self):
        return dict(self.__dict__)


@dataclass
class CostTracker:
    budget_cap: float = 0.0          # 0 = no paid calls allowed at all
    currency: str = "USD"
    pricing: dict = field(default_factory=dict)
    # pricing: {"provider/model": {"input_per_1k": x, "output_per_1k": y}}
    records: list = field(default_factory=list)

    def price(self, provider, model, input_tokens, output_tokens):
        """Cost of a call, or None when no user price is configured."""
        entry = (self.pricing.get(f"{provider}/{model}")
                 or self.pricing.get(provider))
        if not entry:
            return None
        return round(input_tokens / 1000.0 * float(entry.get("input_per_1k", 0))
                     + output_tokens / 1000.0
                     * float(entry.get("output_per_1k", 0)), 6)

    def load_catalog_pricing(self, catalog, pairs):
        """Fill pricing from a models.dev catalog for (provider, model)
        pairs. Returns the pairs the catalog could not price; those
        stay unpriced, so check_before still refuses them."""
        from .model_catalog import pricing_for_cost_tracker
        missing = []
        for provider, model in pairs or []:
            entry = pricing_for_cost_tracker(catalog, provider, model)
            if entry is None:
                missing.append(f"{provider}/{model}")
            else:
                self.pricing[f"{provider}/{model}"] = entry
        return missing

    def spent(self):
        return round(sum(r.cost for r in self.records), 6)

    def remaining(self):
        return round(self.budget_cap - self.spent(), 6)

    def check_before(self, provider, model, est_input_tokens,
                     est_output_tokens):
        """Hard stop. Call before every paid request.

        Returns the estimated cost. Raises BudgetExceeded when the cap
        would be crossed, and ValueError when no price is configured
        (unknown cost is never treated as free).
        """
        est = self.price(provider, model, est_input_tokens,
                         est_output_tokens)
        if est is None:
            raise ValueError(
                f"no price configured for {provider}/{model}; add it to "
                "the pricing table before making paid calls")
        if self.spent() + est > self.budget_cap:
            raise BudgetExceeded(
                f"budget cap {self.currency} {self.budget_cap:.2f} would "
                f"be crossed (spent {self.spent():.4f}, this call "
                f"~{est:.4f}); call refused")
        return est

    def record(self, provider, model, task, input_tokens, output_tokens,
               at=None):
        cost = self.price(provider, model, input_tokens, output_tokens)
        if cost is None:
            raise ValueError(
                f"no price configured for {provider}/{model}; cannot "
                "record an unpriced call as free")
        rec = UsageRecord(provider, model, task, int(input_tokens),
                          int(output_tokens), cost,
                          at or datetime.now(timezone.utc).isoformat())
        self.records.append(rec)
        return rec

    def summary(self):
        by_provider, by_task, by_day = {}, {}, {}
        for r in self.records:
            for bucket, key in ((by_provider, r.provider),
                                (by_task, r.task),
                                (by_day, r.at[:10])):
                row = bucket.setdefault(key, {"calls": 0, "cost": 0.0,
                                              "input_tokens": 0,
                                              "output_tokens": 0})
                row["calls"] += 1
                row["cost"] = round(row["cost"] + r.cost, 6)
                row["input_tokens"] += r.input_tokens
                row["output_tokens"] += r.output_tokens
        return {"currency": self.currency, "budget_cap": self.budget_cap,
                "spent": self.spent(), "remaining": self.remaining(),
                "calls": len(self.records), "by_provider": by_provider,
                "by_task": by_task, "by_day": by_day}
