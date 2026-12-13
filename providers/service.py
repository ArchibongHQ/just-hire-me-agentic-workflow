"""Integration service: providers wired to the board, MCP server and UI.

One place implements the provider-backed read tools so the MCP server
and the local UI cannot drift apart:

- ``provider_capabilities`` -- probe + connect links + free allowances
- ``job_table`` -- Top 10 strong fits / Best-Paying from stored jobs
  merged with provider rows (``providers.aggregate``)
- ``salary_benchmark`` -- Hirebase -> own-corpus waterfall
  (``providers.salary_service``), compared with floor-target-stretch
- ``find_execs`` -- hiring manager + VP/C-level/founder selection with
  ownership confidence, do-not-contact hard block, verified-email
  waterfall (``providers.execs``)
- ``exec_posts`` -- 90-day post research aggregation
  (``providers.outreach.aggregate_posts``)
- ``draft_outreach`` -- quote-tied draft, drafts only, never sent
  (``providers.outreach.generate_draft``)

Hard design rule -- spend never stalls the hunt: a paid,
quota-exhausted, budget-refused or unconnected provider is an
automatic pivot to the next free/default adapter, never a block.
Stored/supplied data is the default lane and is tried first; provider
tiers are called only to fill a gap, cheapest adequate first. Every
result names the tier(s) that served it, lists each attempt, and says
plainly what was skipped and what served instead. When no tier can
serve, the result is an honest ``status: "unavailable"`` naming the
tier and connect link -- results are never faked.

Budget caps come from the server environment only (set by the user,
never by an agent tool call): ``JAW_PROVIDER_FREE_CREDIT_CAP`` caps
free-tier credit spend (reported per call), ``JAW_PROVIDER_PAID_CREDIT_CAP``
and ``JAW_PROVIDER_PAID_CENT_CAP`` cap paid spend and default to
zero. Provider keys likewise come from the environment / secure
config only and are never returned.

Standard library only. ``context`` is a plain dict built by the caller
from the state store: ``jobs``, ``profile``, ``settings``,
``salary_benchmark_rows``, ``referrals``, ``exec_cards``,
``outreach_drafts``, ``exec_posts``. Nothing here mutates state.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Callable, Optional

from .aggregate import best_paying, top10_strong_fits
from .base import BudgetGuard, ExecPerson, PostItem
from .execs import VerifiedEmailWaterfall, coerce_person, select_execs
from .jobs import JobQuery
from .outreach import DraftRefused, aggregate_posts, generate_draft
from .people import PeopleQuery
from .posts import PostsQuery
from .registry import capability_probe, connect_step, entries_for
from .salary_service import SalaryService

PIVOT_RULE = (
    "Spend never stalls the hunt: a paid, quota-exhausted, "
    "budget-refused or unconnected provider pivots automatically to "
    "the next free/default adapter. The workflow keeps working, the "
    "result names the tier that served it, and the user is told "
    "plainly what was skipped and what served instead.")

FREE_CREDIT_CAP_ENV = "JAW_PROVIDER_FREE_CREDIT_CAP"
PAID_CREDIT_CAP_ENV = "JAW_PROVIDER_PAID_CREDIT_CAP"
PAID_CENT_CAP_ENV = "JAW_PROVIDER_PAID_CENT_CAP"

# Capability -> registry capability name, for connect-step filtering.
_CAPABILITY = {
    "jobs": "jobs", "salary": "salary", "people": "people",
    "posts": "posts",
}


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _env(env: Optional[dict]) -> dict:
    return os.environ if env is None else env


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [v for v in value if v not in (None, "")]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [v for v in parsed if v not in (None, "")]
        except ValueError:
            pass
        return [v.strip() for v in re.split(r"[\n,;]+", text) if v.strip()]
    return [value]


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def budget_from_env(env: Optional[dict] = None) -> BudgetGuard:
    """Spend caps from the user-set server environment. Default zero.

    Paid caps are env-only on purpose: an agent tool call or a stored
    setting must never be able to authorise spend.
    """
    env = _env(env)
    return BudgetGuard(
        free_credit_cap=max(0, _int(env.get(FREE_CREDIT_CAP_ENV))),
        cap_credits=max(0, _int(env.get(PAID_CREDIT_CAP_ENV))),
        cap_cents=max(0, _int(env.get(PAID_CENT_CAP_ENV))),
    )


def _attempt(provider: str, tier: str, status: str, reason: str = "",
             connect_url: str = "", key_env: str = "",
             rows: Optional[int] = None) -> dict:
    attempt = {"provider": provider, "tier": tier, "status": status,
               "reason": reason}
    if connect_url:
        attempt["connect_url"] = connect_url
    if key_env:
        attempt["key_env"] = key_env
    if rows is not None:
        attempt["rows"] = rows
    return attempt


def _error_attempt(provider: str, tier: str, exc: Exception) -> dict:
    connect_url = str(getattr(exc, "connect_url", "") or "")
    key_env = str(getattr(exc, "key_env", "") or
                  getattr(exc, "env_var", "") or "")
    name = type(exc).__name__
    if name == "NotConnected" or connect_url:
        status = "skipped_not_connected"
    elif name in ("OutOfCredits", "BudgetExceeded", "AuthFailed"):
        status = name
    else:
        status = "error"
    return _attempt(provider, tier, status,
                    f"{name}: {exc}"[:500], connect_url, key_env)


def _pivot_fields(attempts: list, tiers_used: list) -> dict:
    """Plain-language skipped/served summary required by the pivot rule."""
    skipped = [
        {"provider": a["provider"], "tier": a["tier"],
         "status": a["status"], "reason": a.get("reason", ""),
         **({"connect_url": a["connect_url"]}
            if a.get("connect_url") else {}),
         **({"key_env": a["key_env"]} if a.get("key_env") else {})}
        for a in attempts
        if a["status"] not in ("ok", "served", "not_needed")]
    if tiers_used and skipped:
        note = ("Skipped " + ", ".join(
            f"{s['provider']} ({s['status']})" for s in skipped)
            + "; served instead by " + ", ".join(tiers_used)
            + ". The hunt continued; spend did not stall it.")
    elif tiers_used:
        note = "Served by " + ", ".join(tiers_used) + "."
    elif skipped:
        note = ("No tier could serve this: skipped " + ", ".join(
            f"{s['provider']} ({s['status']})" for s in skipped)
            + ". Nothing was faked; connect a provider or supply "
              "the data and retry.")
    else:
        note = "No provider tier was tried."
    return {"tiers_used": list(tiers_used), "skipped": skipped,
            "pivot_note": note, "pivot_rule": PIVOT_RULE}


def _connect_info(env: dict, capability: str) -> dict:
    step = connect_step(env, capability=_CAPABILITY.get(capability))
    return {"blocking": False,
            "available": step["available"], "missing": step["missing"],
            "text": step["text"]}


def _profile(context: dict) -> dict:
    return _as_dict((context or {}).get("profile"))


def _settings(context: dict) -> dict:
    return _as_dict((context or {}).get("settings"))


def profile_titles(context: dict, args: Optional[dict] = None) -> list:
    """Target titles: explicit args, then profile, then whitelist."""
    args = args or {}
    profile, settings = _profile(context), _settings(context)
    for source in (args.get("titles"), args.get("title"),
                   profile.get("target_titles"), profile.get("titles"),
                   profile.get("role_family"), profile.get("target_role"),
                   settings.get("keyword_whitelist"),
                   profile.get("whitelist")):
        titles = [str(t).strip() for t in _as_list(source) if str(t).strip()]
        if titles:
            return titles
    return []


def do_not_contact_list(context: dict, args: Optional[dict] = None) -> list:
    args = args or {}
    profile, settings = _profile(context), _settings(context)
    out: list = []
    for source in (args.get("do_not_contact"),
                   profile.get("do_not_contact"),
                   settings.get("do_not_contact")):
        for item in _as_list(source):
            if str(item).strip() and str(item).strip() not in out:
                out.append(str(item).strip())
    return out


# --------------------------------------------------------------------------
# Capabilities
# --------------------------------------------------------------------------

def provider_capabilities(env: Optional[dict] = None,
                          capability: Optional[str] = None) -> dict:
    """Probe every provider: connected/missing, connect link, free tier.

    Read-only and free: no provider is called, no key value is
    returned. Missing providers never block; the connect step names
    what each would unlock.
    """
    env = _env(env)
    probe = capability_probe(env)
    if capability:
        probe = [r for r in probe if capability in r["capabilities"]]
    budget = budget_from_env(env)
    return {
        "status": "ok",
        "providers": probe,
        "connected": [r["id"] for r in probe if r["status"] == "connected"],
        "missing": [r["id"] for r in probe if r["status"] != "connected"],
        "connect_step": connect_step(env, capability=capability),
        "budget": {**budget.to_dict(),
                   "free_credit_cap_env": FREE_CREDIT_CAP_ENV,
                   "paid_credit_cap_env": PAID_CREDIT_CAP_ENV,
                   "paid_cent_cap_env": PAID_CENT_CAP_ENV,
                   "note": "Caps default to zero. Set "
                           f"{FREE_CREDIT_CAP_ENV} to let credit "
                           "providers spend free-tier credits with "
                           "per-call reporting; paid caps stay zero "
                           "until the user approves spend."},
        "pivot_rule": PIVOT_RULE,
    }


# --------------------------------------------------------------------------
# Job tables (Top 10 strong fits / Best-Paying)
# --------------------------------------------------------------------------

def stored_job_row(job: dict) -> dict:
    """One stored board job as an aggregator row."""
    remote = None
    mode = str(job.get("work_mode") or "").lower()
    location = str(job.get("location") or "")
    if "remote" in mode or "remote" in location.lower():
        remote = True
    elif mode:
        remote = False
    return {
        "id": job.get("id"),
        "title": job.get("title") or "",
        "company": job.get("company") or "",
        "location": location or None,
        "remote": remote,
        "salary_min": job.get("salary_min"),
        "salary_max": job.get("salary_max"),
        "salary_currency": job.get("salary_currency"),
        "date_posted": job.get("date_posted") or job.get("posted_at"),
        "apply_url": job.get("apply_url"),
        "source_url": job.get("job_url") or job.get("canonical_url")
                      or job.get("url"),
        "provider": "stored_board",
        "tier": "stored_board",
        "is_recruiter": bool(job.get("is_recruiter")),
        "fit_score_stored": job.get("fit_score"),
    }


def _stored_rows(context: dict) -> list:
    rows = []
    for job in (context or {}).get("jobs") or []:
        if not isinstance(job, dict):
            continue
        stage = str(job.get("workflow_stage") or job.get("status") or "")
        if stage in ("skipped", "filtered", "applied"):
            continue
        if job.get("blacklist_match") or job.get("blacklist_keyword"):
            continue
        if job.get("eligibility") == "country_restricted":
            continue
        rows.append(stored_job_row(job))
    return rows


def _row_dict(row: Any) -> dict:
    if isinstance(row, dict):
        return dict(row)
    if hasattr(row, "to_dict"):
        return row.to_dict()
    fields = ("title", "company", "location", "remote", "salary_min",
              "salary_max", "salary_currency", "date_posted",
              "apply_url", "source_url", "provider", "tier",
              "is_recruiter")
    return {f: getattr(row, f, None) for f in fields}


def _call_adapter(adapter: Any, method: str, *call_args, **call_kwargs):
    fn = getattr(adapter, method, None) or adapter
    return fn(*call_args, **call_kwargs)


def _job_query(context: dict, args: dict, titles: list,
               sort: str, limit: int) -> JobQuery:
    profile = _profile(context)
    city = args.get("city") or profile.get("city")
    if not city and profile.get("location"):
        city = str(profile["location"]).split(",")[0].strip() or None
    remote = args.get("remote")
    if remote is None:
        remote = profile.get("remote")
    return JobQuery(
        titles=tuple(titles),
        city=city,
        country_code=args.get("country_code") or profile.get("country_code"),
        remote=remote if isinstance(remote, bool) else None,
        days=_int(args.get("days"), 30) or 30,
        sort=sort,
        limit=max(30, limit * 3),
        company=args.get("company") or None,
        keywords=tuple(str(k) for k in _as_list(args.get("keywords"))),
    )


def job_table(kind: str, context: dict, args: Optional[dict] = None,
              env: Optional[dict] = None,
              adapters: Optional[dict] = None) -> dict:
    """Top 10 strong fits (``kind="top10"``) or Best-Paying table.

    Stored/supplied rows are the default lane. When they cannot fill
    the table and ``fetch`` is not false, provider tiers are tried
    cheapest first -- keyless free feeds, Hirebase direct free tier,
    Firecrawl credits inside the budget cap -- merging rows until the
    table fills or tiers run out. Any tier failure pivots to the
    next; the hunt completes either way and names what served.
    """
    args = args or {}
    env = _env(env)
    adapters = adapters or {}
    limit = max(1, min(_int(args.get("limit"), 10) or 10, 50))
    titles = profile_titles(context, args)
    aggregate_fn = top10_strong_fits if kind == "top10" else best_paying

    def table(rows):
        if kind == "top10":
            return aggregate_fn(rows, titles, limit=limit)
        return aggregate_fn(rows, limit=limit, profile_titles=titles)

    supplied = [_row_dict(r) for r in _as_list(args.get("rows"))]
    rows = supplied or _stored_rows(context)
    for row in rows:
        row.setdefault("provider", "supplied" if supplied else "stored_board")
        row.setdefault("tier", row["provider"])
    attempts: list = []
    tiers_used: list = []
    if rows:
        attempts.append(_attempt(
            "supplied" if supplied else "stored_board",
            "supplied" if supplied else "stored_board", "ok",
            "default lane: rows already on the board"
            if not supplied else "rows supplied by the caller",
            rows=len(rows)))
        tiers_used.append("supplied" if supplied else "stored_board")
    result = table(rows)

    fetch = args.get("fetch", True)
    result_budget = budget_from_env(env).to_dict()
    if result["count"] >= limit:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "not_needed",
            "default lane filled the table; no provider call or "
            "spend was needed"))
    elif not fetch:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "skipped_by_request",
            "fetch=false: stored/supplied rows only, no provider "
            "was called"))
    else:
        budget = budget_from_env(env)
        query = _job_query(context, args, titles,
                           "fit" if kind == "top10" else "salary", limit)
        tiers = _job_tiers(env, budget, adapters)
        for provider, tier, connected, connect_url, key_env, call in tiers:
            if result["count"] >= limit:
                break
            if not connected:
                attempts.append(_attempt(
                    provider, tier, "skipped_not_connected",
                    f"not connected; connect at {connect_url} and set "
                    f"{key_env} in secure config to unlock this tier",
                    connect_url, key_env))
                continue
            try:
                found = [_row_dict(r) for r in (call(query) or [])]
            except Exception as exc:  # pivot, never stall
                attempts.append(_error_attempt(provider, tier, exc))
                continue
            if not found:
                attempts.append(_attempt(provider, tier, "empty",
                                         "provider returned no rows",
                                         rows=0))
                continue
            for row in found:
                row.setdefault("provider", provider)
                row.setdefault("tier", tier)
            rows = rows + found
            attempts.append(_attempt(provider, tier, "ok", "",
                                     rows=len(found)))
            if tier not in tiers_used:
                tiers_used.append(tier)
            result = table(rows)
        result_budget = budget.to_dict()

    out = {
        "status": "ok" if (rows or result["count"]) else "unavailable",
        "kind": "top10_strong_fits" if kind == "top10" else "best_paying_jobs",
        "titles": titles,
        **result,
        "attempts": attempts,
        "budget": result_budget,
        "connect": _connect_info(env, "jobs"),
        **_pivot_fields(attempts, tiers_used),
    }
    if out["status"] == "unavailable":
        out["reason"] = (
            "No stored or provider rows could serve this table. "
            "Connect a jobs provider (see connect.missing) or save "
            "discovered jobs first; nothing was faked.")
    if kind == "top10" and not titles:
        out["note_titles"] = (
            "No target titles on the profile or in the call, so "
            "strong-fit matching has nothing to match against. Set "
            "target titles or pass titles=[...].")
    return out


def _job_tiers(env: dict, budget: BudgetGuard, adapters: dict) -> list:
    """(provider, tier, connected, connect_url, key_env, call) cheapest first."""
    entries = {e.id: e for e in entries_for("jobs")}
    tiers = []

    def tier(provider, tier_label, connected, make_call):
        entry = entries.get(provider)
        tiers.append((provider, tier_label, connected,
                      entry.connect_url if entry else "",
                      entry.key_env if entry else "", make_call))

    if "free_feeds" in adapters:
        tier("free_feeds", "free_feeds", True,
             lambda q: _call_adapter(adapters["free_feeds"], "search", q))
    else:
        def call_free(q):
            from .adapters.free_feeds import FreeFeedsAdapter
            return FreeFeedsAdapter().search(q)
        tier("free_feeds", "free_feeds", True, call_free)

    if "hirebase" in adapters:
        tier("hirebase", "hirebase_direct", True,
             lambda q: _call_adapter(adapters["hirebase"], "search", q))
    else:
        def call_hirebase(q):
            from .adapters.hirebase import HirebaseAdapter
            return HirebaseAdapter(
                api_key=env.get("HIREBASE_API_KEY")).search(q)
        tier("hirebase", "hirebase_direct",
             bool(env.get("HIREBASE_API_KEY")), call_hirebase)

    if "firecrawl" in adapters:
        tier("firecrawl", "firecrawl:jobs_search", True,
             lambda q: _call_adapter(adapters["firecrawl"], "search", q))
    else:
        def call_firecrawl(q):
            from .adapters.firecrawl import FirecrawlAdapter
            return FirecrawlAdapter(budget=budget, env=env).search(q)
        tier("firecrawl", "firecrawl:jobs_search",
             bool(env.get("FIRECRAWL_API_KEY")), call_firecrawl)
    return tiers


# --------------------------------------------------------------------------
# Salary benchmark
# --------------------------------------------------------------------------

def _floor_target_stretch(context: dict, args: dict) -> Optional[dict]:
    if isinstance(args.get("floor_target_stretch"), dict):
        return args["floor_target_stretch"]
    profile = _profile(context)
    region = str(args.get("region") or profile.get("region") or "").lower()
    level = str(args.get("level") or profile.get("level") or "").lower()
    rows = (context or {}).get("salary_benchmark_rows") or []
    if not region and not level and len(rows) != 1:
        # Never compare against an arbitrary region/level row.
        bench = profile.get("salary_benchmark")
        return bench if isinstance(bench, dict) and \
            bench.get("floor") is not None else None
    chosen = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if region and str(row.get("region", "")).lower() != region:
            continue
        if level and str(row.get("level", "")).lower() != level:
            continue
        chosen = row
        break
    if chosen is None and rows and (region or level):
        chosen = None  # never compare against a different region/level
    if chosen is not None:
        return {k: chosen.get(k) for k in
                ("floor", "target", "stretch", "currency", "period",
                 "region", "level")}
    bench = profile.get("salary_benchmark")
    if isinstance(bench, dict) and bench.get("floor") is not None:
        return bench
    return None


def salary_benchmark(context: dict, args: Optional[dict] = None,
                     env: Optional[dict] = None,
                     service: Optional[Any] = None,
                     corpus_only: bool = False) -> dict:
    """Percentile benchmark: Hirebase direct -> own posting corpus.

    The corpus is built in memory from stored jobs with stated pay.
    ``corpus_only`` (the UI page render) never calls a provider, so
    opening a page spends nothing. A missing/exhausted Hirebase tier
    pivots to the corpus; both empty is honest ``unavailable``.
    """
    args = args or {}
    env = _env(env)
    profile = _profile(context)
    titles = profile_titles(context, args)
    title = args.get("title") or (titles[0] if titles else None)
    region = args.get("region") or profile.get("region") or \
        profile.get("city")
    level = args.get("level") or profile.get("level")
    currency = args.get("currency") or profile.get("currency")
    fts = _floor_target_stretch(context, args)

    if service is None:
        from .adapters.corpus import SalaryCorpus, seed_rows
        corpus = SalaryCorpus(None, autosave=False)
        corpus.ingest([
            {"title": j.get("title"), "salary_min": j.get("salary_min"),
             "salary_max": j.get("salary_max"),
             "currency": j.get("salary_currency"),
             "period": j.get("salary_period") or "year",
             "region": str(j.get("location") or "").split(",")[0].strip() or None,
             "level": j.get("level"),
             "company": j.get("company"),
             "url": j.get("apply_url") or j.get("job_url"),
             "id": j.get("id")}
            for j in (context or {}).get("jobs") or []
            if isinstance(j, dict)])
        if len(corpus) == 0:
            # Seed example only until hunts bring real postings.
            # Bias is labelled in the corpus detail, never market data.
            corpus.ingest(seed_rows())
        if corpus_only:
            class _NoHirebase:
                def benchmark(self, *a, **k):
                    from .adapters.hirebase_salary import _not_connected
                    raise _not_connected()
            service = SalaryService(hirebase=_NoHirebase(), corpus=corpus)
        else:
            # HirebaseSalaryProvider reads HIREBASE_API_KEY from the
            # process env at call time; pass the injected env's key
            # explicitly so tests/callers stay honest.
            from .adapters.hirebase_salary import HirebaseSalaryProvider
            service = SalaryService(
                hirebase=HirebaseSalaryProvider(
                    api_key=env.get("HIREBASE_API_KEY")),
                corpus=corpus)
    result = service.benchmark(
        title, url=args.get("url"), region=region, level=level,
        currency=currency, floor_target_stretch=fts)
    benchmark = result.get("benchmark_dict")
    attempts = [
        _attempt(a.get("provider", ""), a.get("provider", ""),
                 {"served": "ok", "not_connected": "skipped_not_connected",
                  "no_data": "empty", "skipped": "skipped_by_request",
                  "error": "error"}.get(a.get("status"), a.get("status", "")),
                 a.get("detail", ""),
                 (result.get("connect") or {}).get("connect_url", "")
                 if a.get("provider") == "hirebase" else "",
                 (result.get("connect") or {}).get("env_key", "")
                 if a.get("provider") == "hirebase" else "")
        for a in result.get("attempts") or []]
    tiers_used = [result["tier"]] if benchmark and result.get("tier") else []
    out = {
        "status": "ok" if benchmark else "unavailable",
        "title": title, "region": region, "level": level,
        "benchmark": benchmark,
        "source": result.get("source"), "tier": result.get("tier"),
        "confidence": result.get("confidence"),
        "confidence_label": result.get("confidence_label"),
        "n": result.get("n"), "currency": result.get("currency"),
        "label": result.get("label"),
        "comparison": result.get("comparison"),
        "floor_target_stretch": fts,
        "attempts": attempts,
        "connect": result.get("connect") or _connect_info(env, "salary"),
        "budget": budget_from_env(env).to_dict(),
        **_pivot_fields(attempts, tiers_used),
    }
    if not benchmark:
        out["reason"] = (
            "No salary benchmark could be served: Hirebase is not "
            "connected or returned nothing, and the own-posting "
            "corpus has no matching salary-stated postings yet. "
            "Connect Hirebase (free tier: 1,000 jobs + 5 salary "
            "benchmarks/month) or ingest salary-stated postings; "
            "no figure was invented.")
    return out


# --------------------------------------------------------------------------
# Exec finder
# --------------------------------------------------------------------------

def _stored_candidates(context: dict, company: str) -> list:
    candidates = []
    for card in (context or {}).get("exec_cards") or []:
        if isinstance(card, dict):
            candidates.append(dict(card))
    for ref in (context or {}).get("referrals") or []:
        if not isinstance(ref, dict):
            continue
        notes = _as_dict(ref.get("notes"))
        card = notes.get("exec_card") if isinstance(
            notes.get("exec_card"), dict) else None
        if card:
            candidates.append(dict(card))
        elif ref.get("person_name"):
            candidates.append({
                "name": ref.get("person_name"),
                "title": ref.get("role") or "",
                "company": ref.get("company") or "",
                "linkedin_url": ref.get("contact_url"),
                "provider": "stored_referrals", "tier": "stored_board",
            })
    if company:
        wanted = company.strip().lower()
        same = [c for c in candidates
                if str(c.get("company") or "").strip().lower() == wanted]
        # Stored cards for other companies are not candidates here.
        candidates = same
    return candidates


def find_execs(context: dict, args: Optional[dict] = None,
               env: Optional[dict] = None,
               adapters: Optional[dict] = None) -> dict:
    """Select the hiring manager + VP/C-level/founder who own the hire.

    Supplied/stored candidates first, then provider tiers cheapest
    adequate first (Hunter domain search on its free tier, Apollo,
    Firecrawl people search inside the budget cap), merging until
    both slots fill. Verified email resolves through the
    firecrawl-enrich -> Hunter -> Apollo waterfall; a guessed
    pattern is never presented as verified. Do-not-contact is a
    hard block at selection, card and email stages.
    """
    args = args or {}
    env = _env(env)
    adapters = adapters or {}
    company = str(args.get("company") or "")
    domain = str(args.get("domain") or args.get("company_domain") or "")
    role = str(args.get("role") or args.get("role_title") or "")
    if not role:
        titles = profile_titles(context, args)
        role = titles[0] if titles else ""
    limit = max(1, min(_int(args.get("limit"), 2) or 2, 5))
    dnc = do_not_contact_list(context, args)
    budget = budget_from_env(env)

    supplied = [dict(c) for c in _as_list(args.get("candidates"))
                if isinstance(c, dict)]
    for candidate in supplied:
        candidate.setdefault("provider", "supplied")
        candidate.setdefault("tier", "supplied")
    candidates = supplied or _stored_candidates(context, company)
    attempts: list = []
    tiers_used: list = []
    if candidates:
        attempts.append(_attempt(
            "supplied" if supplied else "stored_board",
            "supplied" if supplied else "stored_board", "ok",
            "default lane: candidates already known",
            rows=len(candidates)))
        tiers_used.append("supplied" if supplied else "stored_board")

    def selection():
        return select_execs(candidates, company=company, role=role,
                            company_size=args.get("company_size"),
                            do_not_contact=dnc, limit=limit)

    picked = selection()
    fetch = args.get("fetch", True)
    if len(picked["selected"]) >= limit:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "not_needed",
            "default lane filled both exec slots; no provider call "
            "or spend was needed"))
    elif not fetch:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "skipped_by_request",
            "fetch=false: supplied/stored candidates only"))
    elif not company and not domain:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "skipped_by_request",
            "provider exec search needs a company or domain; none "
            "was given, so no provider was called"))
    else:
        for provider, tier, connected, connect_url, key_env, call in \
                _people_tiers(env, budget, adapters, company, domain, role):
            if len(picked["selected"]) >= limit:
                break
            if not connected:
                attempts.append(_attempt(
                    provider, tier, "skipped_not_connected",
                    f"not connected; connect at {connect_url} and set "
                    f"{key_env} in secure config to unlock this tier",
                    connect_url, key_env))
                continue
            try:
                found = call() or []
            except Exception as exc:  # pivot, never stall
                attempts.append(_error_attempt(provider, tier, exc))
                continue
            people = [coerce_person(p).to_dict() for p in found]
            if not people:
                attempts.append(_attempt(provider, tier, "empty",
                                         "provider returned no people",
                                         rows=0))
                continue
            candidates = candidates + people
            attempts.append(_attempt(provider, tier, "ok", "",
                                     rows=len(people)))
            if tier not in tiers_used:
                tiers_used.append(tier)
            picked = selection()

    cards = picked["cards"]
    email_attempts: list = []
    if args.get("resolve_email", True) and cards:
        waterfall = _email_waterfall(env, budget, adapters)
        for card in cards:
            if card.get("do_not_contact") or not card.get("outreach_allowed"):
                email_attempts.append({
                    "name": card.get("name"), "blocked": True,
                    "block_reason": card.get("block_reason")})
                continue
            if card.get("email") and card.get("email_verified"):
                continue
            person = coerce_person(card)
            resolved = waterfall.resolve(
                person, company=company or card.get("company") or "",
                domain=domain, verified_only=True, do_not_contact=dnc)
            email_attempts.append({"name": card.get("name"), **resolved})
            if resolved.get("email") and resolved.get("email_verified"):
                card["email"] = resolved["email"]
                card["email_verified"] = True
                card["email_provider"] = resolved.get("provider")
                card["email_tier"] = resolved.get("tier")
                if resolved.get("tier") not in tiers_used:
                    tiers_used.append(resolved["tier"])
            else:
                # Never present an unverified/guessed address as usable.
                if not card.get("email_verified"):
                    card["email"] = None
                    card["email_verified"] = False
                card["email_note"] = (
                    "no verified email found through the waterfall; "
                    "attempts name each tier tried")

    out = {
        "status": "ok" if cards else "unavailable",
        "company": company, "domain": domain or None, "role": role,
        "execs": cards,
        "excluded": picked["excluded"],
        "email_attempts": email_attempts,
        "attempts": attempts,
        "budget": budget.to_dict(),
        "connect": _connect_info(env, "people"),
        **_pivot_fields(attempts, tiers_used),
    }
    if not cards:
        out["reason"] = (
            "No exec could be selected: no supplied/stored "
            "candidates and no connected people provider served "
            "anyone for this company. Connect a people provider "
            "(see connect.missing) or supply candidates; nobody "
            "was invented.")
    return out


def _people_tiers(env, budget, adapters, company, domain, role):
    entries = {e.id: e for e in entries_for("people")}
    tiers = []

    def tier(provider, tier_label, connected, call):
        entry = entries.get(provider)
        tiers.append((provider, tier_label, connected,
                      entry.connect_url if entry else "",
                      entry.key_env if entry else "", call))

    if "hunter" in adapters:
        tier("hunter", "hunter_free", True,
             lambda: _call_adapter(adapters["hunter"], "domain_search",
                                   domain, company=company)
             if domain else [])
    else:
        def call_hunter():
            if not domain:
                return []
            from .adapters.hunter import HunterAdapter
            return HunterAdapter(env=env).domain_search(
                domain, company=company)
        tier("hunter", "hunter_free", bool(env.get("HUNTER_API_KEY")),
             call_hunter)

    if "apollo" in adapters:
        tier("apollo", "apollo_direct", True,
             lambda: _call_adapter(adapters["apollo"], "search_people",
                                   domain=domain, company=company))
    else:
        def call_apollo():
            from .adapters.apollo import ApolloAdapter
            return ApolloAdapter(env=env).search_people(
                domain=domain, company=company)
        tier("apollo", "apollo_direct", bool(env.get("APOLLO_API_KEY")),
             call_apollo)

    if "firecrawl" in adapters:
        tier("firecrawl", "firecrawl:people_company_search", True,
             lambda: _call_adapter(
                 adapters["firecrawl"], "find_execs",
                 PeopleQuery(company=company, company_domain=domain or None,
                             role_title=role)))
    else:
        def call_firecrawl():
            from .adapters.firecrawl import FirecrawlAdapter
            return FirecrawlAdapter(budget=budget, env=env).find_execs(
                PeopleQuery(company=company,
                            company_domain=domain or None,
                            role_title=role))
        tier("firecrawl", "firecrawl:people_company_search",
             bool(env.get("FIRECRAWL_API_KEY")), call_firecrawl)
    return tiers


def _email_waterfall(env, budget, adapters) -> VerifiedEmailWaterfall:
    if "firecrawl_enrich" in adapters or "hunter_email" in adapters \
            or "apollo_email" in adapters:
        return VerifiedEmailWaterfall(
            firecrawl_enrich=adapters.get("firecrawl_enrich"),
            hunter=adapters.get("hunter_email"),
            apollo=adapters.get("apollo_email"))

    def firecrawl_enrich(person, **_kwargs):
        from .adapters.firecrawl import FirecrawlAdapter
        enriched = FirecrawlAdapter(budget=budget, env=env).verified_email(
            coerce_person(person))
        return {"email": enriched.email,
                "email_verified": enriched.email_verified,
                "provider": "firecrawl", "tier": enriched.tier}

    def hunter(person, company="", domain="", verified_only=True):
        from .adapters.hunter import HunterAdapter
        return HunterAdapter(env=env).verified_email(
            person, domain=domain, company=company,
            verified_only=verified_only)

    def apollo(person, company="", domain="", verified_only=True):
        from .adapters.apollo import ApolloAdapter
        return ApolloAdapter(env=env).verified_email(
            person, domain=domain, company=company,
            verified_only=verified_only)

    return VerifiedEmailWaterfall(firecrawl_enrich=firecrawl_enrich,
                                  hunter=hunter, apollo=apollo)


# --------------------------------------------------------------------------
# Post research + outreach draft
# --------------------------------------------------------------------------

def _post_item(item: Any) -> PostItem:
    if isinstance(item, PostItem):
        return item
    data = item if isinstance(item, dict) else {}
    return PostItem(
        kind=data.get("kind") or "blog",
        title=data.get("title") or "",
        url=data.get("url") or data.get("link") or "",
        date=data.get("date") or data.get("published_at"),
        quote=data.get("quote") or data.get("snippet") or "",
        provider=data.get("provider") or "",
        tier=data.get("tier") or "")


def _person_dict(context: dict, args: dict) -> dict:
    person = args.get("person")
    if isinstance(person, dict):
        return dict(person)
    if isinstance(person, str) and person.strip():
        return {"name": person.strip(),
                "company": args.get("company") or "",
                "title": args.get("title") or ""}
    return {"name": args.get("person_name") or args.get("name") or "",
            "company": args.get("company") or "",
            "title": args.get("title") or "",
            "linkedin_url": args.get("linkedin_url"),
            "email": args.get("email"),
            "email_verified": bool(args.get("email_verified")),
            "do_not_contact": bool(args.get("do_not_contact"))}


def exec_posts(context: dict, args: Optional[dict] = None,
               env: Optional[dict] = None,
               adapters: Optional[dict] = None) -> dict:
    """90-day post research for one exec, honestly labelled.

    Supplied/stored items first, then provider tiers (web search +
    scrape lane when a transport is connected, Apify HarvestAPI on
    its free monthly credit, Firecrawl HarvestAPI inside the budget
    cap). Company news stays labelled apart from the person's own
    words. Nothing recent is stated plainly with the newest dated
    item; not searched at all is ``unavailable``, never dressed up
    as "no posts".
    """
    args = args or {}
    env = _env(env)
    adapters = adapters or {}
    person = _person_dict(context, args)
    company = str(args.get("company") or person.get("company") or "")
    days = max(1, min(_int(args.get("days"), 90) or 90, 90))
    dnc = do_not_contact_list(context, args)
    blocked = bool(person.get("do_not_contact")) or any(
        str(person.get("name", "")).strip().lower() == entry.lower()
        or str(person.get("email") or "").strip().lower() == entry.lower()
        for entry in dnc)
    budget = budget_from_env(env)

    supplied = [_post_item(i) for i in _as_list(args.get("posts"))]
    stored = []
    if not supplied:
        for item in (context or {}).get("exec_posts") or []:
            if isinstance(item, dict) and (
                    not item.get("person_name")
                    or str(item["person_name"]).strip().lower()
                    == str(person.get("name", "")).strip().lower()):
                stored.append(_post_item(item))
    items = supplied or stored
    attempts: list = []
    tiers_used: list = []
    searched = bool(items)
    if items:
        attempts.append(_attempt(
            "supplied" if supplied else "stored_board",
            "supplied" if supplied else "stored_board", "ok",
            "default lane: post items already known", rows=len(items)))
        tiers_used.append("supplied" if supplied else "stored_board")

    fetch = args.get("fetch", True)
    if items:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "not_needed",
            "default lane supplied post items; no provider call or "
            "spend was needed"))
    elif not fetch:
        attempts.append(_attempt(
            "providers", "provider_waterfall", "skipped_by_request",
            "fetch=false: supplied/stored items only"))
    elif not person.get("name"):
        attempts.append(_attempt(
            "providers", "provider_waterfall", "skipped_by_request",
            "post research needs the exec's name; none was given"))
    else:
        for provider, tier, connected, connect_url, key_env, call in \
                _post_tiers(env, budget, adapters, person, company, days):
            if not connected:
                attempts.append(_attempt(
                    provider, tier, "skipped_not_connected",
                    f"not connected; connect at {connect_url} and set "
                    f"{key_env} in secure config to unlock this tier"
                    if connect_url else
                    "lane not configured on this server",
                    connect_url, key_env))
                continue
            try:
                found = [_post_item(i) for i in (call() or [])]
            except Exception as exc:  # pivot, never stall
                attempts.append(_error_attempt(provider, tier, exc))
                continue
            searched = True
            if not found:
                attempts.append(_attempt(provider, tier, "empty",
                                         "provider returned no posts",
                                         rows=0))
                continue
            items = items + found
            attempts.append(_attempt(provider, tier, "ok", "",
                                     rows=len(found)))
            if tier not in tiers_used:
                tiers_used.append(tier)
            break  # one serving posts tier is adequate

    person_obj = coerce_person({**person, "company": company,
                                "do_not_contact": blocked})
    report = aggregate_posts(person_obj, items, window_days=days,
                             company=company, do_not_contact=blocked)
    out = {
        "status": "ok" if searched else "unavailable",
        "person": {"name": person.get("name"), "company": company,
                   "do_not_contact": blocked},
        "research": report.to_dict(),
        "attempts": attempts,
        "budget": budget.to_dict(),
        "connect": _connect_info(env, "posts"),
        **_pivot_fields(attempts, tiers_used),
    }
    if not searched:
        out["reason"] = (
            "Post research was not run: no supplied/stored items "
            "and no connected posts provider could serve. Connect "
            "a posts provider (see connect.missing) or supply post "
            "items; 'no posts found' is not claimed.")
    return out


def _post_tiers(env, budget, adapters, person, company, days):
    entries = {e.id: e for e in entries_for("posts")}
    tiers = []

    def tier(provider, tier_label, connected, call):
        entry = entries.get(provider)
        tiers.append((provider, tier_label, connected,
                      entry.connect_url if entry else "",
                      entry.key_env if entry else "", call))

    if "web" in adapters:
        tier("web", "web", True,
             lambda: _call_adapter(adapters["web"], "recent_posts",
                                   person, days=days, company=company))
    else:
        # The stdlib server has no bundled search transport; the
        # agent's own search/scrape lane supplies items instead.
        tier("web", "web", False, lambda: [])

    if "apify" in adapters:
        tier("apify", "apify_direct", True,
             lambda: _call_adapter(adapters["apify"], "recent_posts",
                                   person, days=days))
    else:
        def call_apify():
            from .adapters.apify_posts import ApifyLinkedInPostsAdapter
            return ApifyLinkedInPostsAdapter(
                api_key=env.get("APIFY_API_KEY", "")).recent_posts(
                    person, days=days)
        tier("apify", "apify_direct", bool(env.get("APIFY_API_KEY")),
             call_apify)

    if "firecrawl" in adapters:
        tier("firecrawl", "firecrawl:alexandria/harvestapi", True,
             lambda: _call_adapter(
                 adapters["firecrawl"], "recent_posts",
                 PostsQuery(person_name=person.get("name") or "",
                            linkedin_url=person.get("linkedin_url"),
                            company=company, days=days)))
    else:
        def call_firecrawl():
            from .adapters.firecrawl import FirecrawlAdapter
            return FirecrawlAdapter(budget=budget, env=env).recent_posts(
                PostsQuery(person_name=person.get("name") or "",
                           linkedin_url=person.get("linkedin_url"),
                           company=company, days=days))
        tier("firecrawl", "firecrawl:alexandria/harvestapi",
             bool(env.get("FIRECRAWL_API_KEY")), call_firecrawl)
    return tiers


def _experience_bullets(context: dict, args: dict) -> list:
    bullets = [str(b).strip() for b in _as_list(
        args.get("experience_bullets") or args.get("bullets"))
        if str(b).strip()]
    if bullets:
        return bullets
    profile = _profile(context)
    bullets = [str(b).strip() for b in _as_list(
        profile.get("experience_bullets")) if str(b).strip()]
    if bullets:
        return bullets
    master = str(profile.get("master_resume") or
                 _settings(context).get("master_resume") or "")
    return [line.strip(" -•\t") for line in master.splitlines()
            if line.strip().startswith(("-", "•"))
            and len(line.strip()) > 12][:2]


def draft_outreach(context: dict, args: Optional[dict] = None,
                   env: Optional[dict] = None,
                   adapters: Optional[dict] = None) -> dict:
    """Quote-tied outreach draft. Drafts only: nothing is sent, ever.

    Refuses -- with the checklist showing why -- when the quote,
    its date or its link is missing/unverified, when the item is
    company news, or when the person is do-not-contact. The draft
    is ready only for the user to approve and send themselves.
    """
    args = args or {}
    env = _env(env)
    person = _person_dict(context, args)
    company = str(args.get("company") or person.get("company") or "")
    role_title = str(args.get("role_title") or args.get("role") or "")
    dnc = do_not_contact_list(context, args)
    blocked = bool(person.get("do_not_contact")) or any(
        str(person.get("name", "")).strip().lower() == entry.lower()
        or str(person.get("email") or "").strip().lower() == entry.lower()
        for entry in dnc)
    budget = budget_from_env(env)

    post = None
    attempts: list = []
    tiers_used: list = []
    if isinstance(args.get("post"), dict):
        post = _post_item(args["post"])
        attempts.append(_attempt("supplied", "supplied", "ok",
                                 "quote supplied by the caller", rows=1))
        tiers_used.append("supplied")
    elif args.get("fetch_posts", True):
        research = exec_posts(context, {**args, "person": person},
                              env=env, adapters=adapters)
        attempts = research["attempts"]
        tiers_used = research["tiers_used"]
        for item in research["research"]["recent"]:
            if item.get("quote") and item.get("date") and item.get("url"):
                post = _post_item(item)
                break

    quote_ok = bool(post and post.quote and post.date and post.url
                    and post.kind != "company_news")
    checklist = [
        {"item": "quote_verified", "passed": quote_ok,
         "detail": ("dated, linked quote from the person's own words"
                    if quote_ok else
                    "needs a verbatim quote with date and link from "
                    "the person's own post; company news does not count")},
        {"item": "do_not_contact_clear", "passed": not blocked,
         "detail": ("person is flagged do-not-contact; drafting is "
                    "hard-blocked" if blocked else "not flagged")},
        {"item": "email_verified",
         "passed": bool(person.get("email")
                        and person.get("email_verified")
                        and not blocked),
         "detail": ("verified work email on the exec card"
                    if person.get("email_verified") else
                    "no verified email yet; resolve one through the "
                    "verified-email waterfall before sending")},
        {"item": "drafts_only", "passed": True,
         "detail": "draft only; the user approves and sends it "
                   "themselves. Nothing was sent."},
        {"item": "budget_zero_paid",
         "passed": budget.cap_credits == 0 and budget.cap_cents == 0,
         "detail": ("paid caps are zero; only free/default lanes "
                    "and capped free-tier credits may run"
                    if budget.cap_credits == 0 and budget.cap_cents == 0
                    else "a paid cap is set in the server environment "
                         "by the user; spend is reported per call")},
    ]

    bullets = _experience_bullets(context, args)
    person_obj = coerce_person({**person, "company": company,
                                "do_not_contact": blocked})
    try:
        draft = generate_draft(
            person_obj, post, bullets, role_title=role_title,
            company=company,
            user_name=str(args.get("user_name")
                          or _profile(context).get("name") or ""),
            do_not_contact=blocked)
    except DraftRefused as exc:
        return {
            "status": "refused", "draft": None, "sent": False,
            "drafts_only": True, "reason": str(exc),
            "checklist": checklist, "attempts": attempts,
            "budget": budget.to_dict(),
            "connect": _connect_info(env, "posts"),
            **_pivot_fields(attempts, tiers_used),
        }
    checklist = checklist + [{
        "item": "writing_pass", "passed": True,
        "detail": "humanizer plus unslop ran in code on subject and "
                  "body; U+2014 count zero"}]
    return {
        "status": "draft", "draft": draft.to_dict(), "sent": False,
        "drafts_only": True,
        "ready": False,
        "note": "Draft only. It becomes ready only when the user "
                "approves it explicitly, and ready means ready for "
                "the user to send themselves.",
        "checklist": checklist, "attempts": attempts,
        "budget": budget.to_dict(),
        **_pivot_fields(attempts, tiers_used),
    }


__all__ = [
    "PIVOT_RULE", "budget_from_env", "provider_capabilities",
    "stored_job_row", "profile_titles", "do_not_contact_list",
    "job_table", "salary_benchmark", "find_execs", "exec_posts",
    "draft_outreach",
]
