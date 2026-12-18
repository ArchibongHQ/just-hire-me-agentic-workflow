"""Live model catalog from models.dev (rows 72, 75 and 76).

The task-to-model mapping names providers and models. This module
checks those names against the live models.dev catalog, so a typo
or a retired model is caught before a run, and it turns catalog
prices into the per-1k shape the cost tracker uses. No model IDs
are hardcoded here: every name comes from the catalog or the
user's own mapping. The catalog is cached on disk with a TTL and
a stale cache is labelled stale, never passed off as live.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

CATALOG_URL = "https://models.dev/api.json"
DEFAULT_TTL_SECONDS = 24 * 3600

#: Which workflow tasks want which price tier. Cheap tasks read and
#: judge; mid tasks write. The user still picks the actual model.
TASK_TIERS = {
    "score_fit": "cheap", "extract_intel": "cheap",
    "review_packet": "cheap", "summarise_digest": "cheap",
    "tailor_resume": "mid", "write_cover_letter": "mid",
    "answer_questions": "mid", "interview_prep": "mid",
}


def _urllib_transport(url):
    import urllib.request
    req = urllib.request.Request(
        url, headers={"User-Agent": "just-hire-me/model-catalog"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8")


def fetch_catalog(transport=None, cache_path=None,
                  ttl_seconds=DEFAULT_TTL_SECONDS, now=None):
    """Return {"catalog", "source", "fetched_at"}.

    source is "live", "cache", or "stale-cache" when the network
    failed and an expired cache was used. With no cache and no
    network the error raises: an empty catalog must never look
    like every model vanished.
    """
    now = time.time() if now is None else now
    cache = Path(cache_path) if cache_path else None
    if cache and cache.exists():
        try:
            saved = json.loads(cache.read_text(encoding="utf-8"))
            if now - float(saved["fetched_at"]) < ttl_seconds:
                return {"catalog": saved["catalog"], "source": "cache",
                        "fetched_at": saved["fetched_at"]}
        except (ValueError, KeyError, OSError):
            saved = None
    else:
        saved = None
    try:
        raw = (transport or _urllib_transport)(CATALOG_URL)
        catalog = json.loads(raw) if isinstance(
            raw, (str, bytes)) else raw
    except Exception:
        if saved:
            return {"catalog": saved["catalog"],
                    "source": "stale-cache",
                    "fetched_at": saved["fetched_at"]}
        raise
    if cache:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(
            {"fetched_at": now, "catalog": catalog}),
            encoding="utf-8")
    return {"catalog": catalog, "source": "live", "fetched_at": now}


def catalog_summary(catalog):
    providers = catalog or {}
    models = sum(len(p.get("models") or {})
                 for p in providers.values() if isinstance(p, dict))
    return {"providers": len(providers), "models": models}


def find_model(catalog, provider, model):
    entry = (catalog or {}).get(str(provider or "").lower()) or {}
    found = (entry.get("models") or {}).get(str(model or ""))
    return found if isinstance(found, dict) else None


def validate_task_map(catalog, mapping):
    """Check a task-to-model mapping against the catalog.

    mapping is the routing shape: {"tasks": {task: entry},
    "default": entry}. Empty entries mean agent-driven mode and
    pass. A named provider or model the catalog does not know is
    an error with the task named.
    """
    errors = []
    entries = list((mapping.get("tasks") or {}).items())
    if mapping.get("default"):
        entries.append(("default", mapping["default"]))
    for task, entry in entries:
        if not isinstance(entry, dict):
            errors.append(f"{task}: entry must be an object")
            continue
        provider = str(entry.get("provider") or "").lower()
        model = str(entry.get("model") or "")
        if not provider and not model:
            continue
        if provider == "cli":
            continue
        if provider not in (catalog or {}):
            errors.append(f"{task}: provider '{provider}' is not "
                          "in the models.dev catalog")
        elif model and find_model(catalog, provider, model) is None:
            errors.append(f"{task}: model '{model}' is not listed "
                          f"under {provider} in the catalog")
    return errors


def pricing_for_cost_tracker(catalog, provider, model):
    """Catalog price as {"input_per_1k", "output_per_1k"}, or None.

    models.dev prices are USD per million tokens. None means the
    catalog carries no price, and unknown cost is never free.
    """
    found = find_model(catalog, provider, model)
    cost = (found or {}).get("cost") or {}
    if cost.get("input") is None or cost.get("output") is None:
        return None
    return {"input_per_1k": float(cost["input"]) / 1000.0,
            "output_per_1k": float(cost["output"]) / 1000.0}


def suggest_models(catalog, task, *, providers=None, limit=5):
    """Cheapest catalog models for a task tier, as suggestions only.

    Cheap tier ranks by input plus output price. Mid tier skips
    the cheapest tenth, because the writing tasks want more than
    the floor model. Models without a price or with a small
    context window are left out. The user picks; nothing here
    writes config.
    """
    tier = TASK_TIERS.get(task, "cheap")
    rows = []
    for provider, entry in (catalog or {}).items():
        if providers and provider not in providers:
            continue
        if not isinstance(entry, dict):
            continue
        for model_id, model in (entry.get("models") or {}).items():
            if not isinstance(model, dict):
                continue
            cost = model.get("cost") or {}
            context = (model.get("limit") or {}).get("context") or 0
            if cost.get("input") is None or context < 32000:
                continue
            rows.append({
                "provider": provider, "model": model_id,
                "input_per_million": float(cost["input"]),
                "output_per_million": float(cost.get("output") or 0),
                "context": context, "tier": tier,
            })
    rows.sort(key=lambda r: r["input_per_million"]
              + r["output_per_million"])
    if tier == "mid" and len(rows) > 10:
        rows = rows[len(rows) // 10:]
    return rows[:limit]
