"""Task dispatch: config load to provider or CLI call (rows 72, 73,
75 and 76).

One entry point, ``complete_task``, wires the pieces that used to
sit side by side: the task-to-model mapping is validated against
the model catalog at load, catalog prices feed the cost tracker
before any call, the budget cap refuses before spend, provider
adapters run on the user's own key from the environment, and
CLI-subscription routing runs only under its consent guard through
a runner the caller supplies.

Nothing here spends by default. A provider call needs an injected
``transport`` (fixture proof, labelled mock by the caller) or
``allow_live=True`` with the user's key and a budget that covers
the estimate. A CLI call needs an injected ``cli_runner``; this
package never spawns a vendor CLI on its own and never sees the
user's subscription credentials.
"""
from __future__ import annotations

from .costs import CostTracker
from .llm import LLMError, LLMRequest, get_adapter
from .routing import CLISubscriptionRouting, TaskModelMap


def load_config(data, catalog=None):
    """Validate a combined config dict at load.

    Shape: {"tasks": {...}, "default": {...}, "cli": {...},
    "budget_cap": number, "currency": str}. Catalog validation
    runs here, so a retired model fails at load, not mid-run.
    Returns (task_map, cli_routing, cost_tracker).
    """
    data = data or {}
    task_map = TaskModelMap.from_dict(
        {"tasks": data.get("tasks") or {},
         "default": data.get("default") or {}}, catalog=catalog)
    errors = task_map.validate(catalog=catalog)
    if errors:
        raise ValueError("task-to-model mapping is invalid: "
                         + "; ".join(errors))
    cli = CLISubscriptionRouting.from_dict(data.get("cli") or {})
    cli_errors = cli.validate()
    if cli.enabled and cli_errors:
        raise ValueError("CLI routing is invalid: "
                         + "; ".join(cli_errors))
    tracker = CostTracker(
        budget_cap=float(data.get("budget_cap") or 0.0),
        currency=str(data.get("currency") or "USD"))
    if catalog is not None:
        pairs = [(entry.get("provider"), entry.get("model"))
                 for entry in list(task_map.mapping.values())
                 + ([task_map.default] if task_map.default else [])
                 if entry.get("provider") and entry.get("model")
                 and entry.get("provider") != "cli"]
        tracker.load_catalog_pricing(catalog, pairs)
    return task_map, cli, tracker


def complete_task(task, prompt, *, task_map, cli=None, tracker=None,
                  env=None, transport=None, cli_runner=None,
                  allow_live=False, system="", max_tokens=2048):
    """Run one task through its configured route.

    Returns {"text", "provider", "model", "route", "cost"} where
    route is "provider" or "cli". Raises LLMError when no route is
    configured, so agent-driven mode stays the honest default.
    """
    entry = task_map.resolve(task) if task_map else None
    if cli is not None and cli.routes(task):
        if cli_runner is None:
            raise LLMError(
                "CLI routing is on for this task but no cli_runner "
                "was supplied; this package never spawns a vendor "
                "CLI on its own")
        text = cli_runner(cli.command, prompt)
        cli.record_call()
        return {"text": str(text), "provider": "cli",
                "model": cli.command, "route": "cli", "cost": 0.0}
    if not entry or not entry.get("provider"):
        raise LLMError(
            f"no model configured for task '{task}'; agent-driven "
            "mode is the default, or fill the task-to-model mapping")
    provider = str(entry["provider"]).lower()
    model = str(entry.get("model") or "")
    if tracker is not None:
        # Estimate from prompt size; the cap refuses before spend.
        est_in = max(1, len(prompt) // 4)
        tracker.check_before(provider, model, est_in, max_tokens)
    adapter = get_adapter(provider, env=env)
    response = adapter.complete(
        LLMRequest(task=task, prompt=prompt, model=model,
                   system=system, max_tokens=max_tokens),
        transport=transport, allow_live=allow_live)
    cost = 0.0
    if tracker is not None:
        record = tracker.record(provider, model, task,
                                response.input_tokens,
                                response.output_tokens)
        cost = record.cost
    return {"text": response.text, "provider": provider,
            "model": response.model or model, "route": "provider",
            "cost": cost,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens}
