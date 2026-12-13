"""Cost log: tokens and cost per run, estimates labelled.

Agents record each run's token use and estimated cost as a cost_log
event. The weekly digest line sums the last 7 days and always says
estimate when any entry is estimated. It is never a bill: provider
invoices are the only billed fact.
"""
from datetime import datetime, timedelta, timezone


def record_cost(store, run, tokens, cost_cents, estimated=True, at=None):
    at = at or datetime.now(timezone.utc)
    label = "estimate" if estimated else "reported"
    return store.add_event(
        "cost_log",
        f"Run {run}: {int(tokens):,} tokens, "
        f"${int(cost_cents) / 100:.2f} ({label}).",
        metadata={"run": str(run), "tokens": int(tokens),
                  "cost_cents": int(cost_cents),
                  "estimated": bool(estimated),
                  "at": at.astimezone(timezone.utc).isoformat()})


def weekly_cost_line(store, now=None):
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(days=7)
    tokens = cents = 0
    any_estimated = False
    found = False
    for event in store.list_events(limit=1000, type="cost_log"):
        meta = event.get("metadata") or {}
        try:
            at = datetime.fromisoformat(str(meta.get("at")))
        except (TypeError, ValueError):
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=timezone.utc)
        if at < since:
            continue
        found = True
        tokens += int(meta.get("tokens") or 0)
        cents += int(meta.get("cost_cents") or 0)
        any_estimated = any_estimated or bool(meta.get("estimated"))
    if not found:
        return ""
    label = "estimate, not a bill" if any_estimated else "as reported"
    return (f"This week: {tokens:,} tokens, about "
            f"${cents / 100:.2f} ({label}).")
