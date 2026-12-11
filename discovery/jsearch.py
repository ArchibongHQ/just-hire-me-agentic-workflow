"""JSearch keyed aggregator adapter -- optional, off by default.

JSearch republishes listings from many publishers. It is the one
keyed source in this package, and it is fenced accordingly:

* **Off without the user's own key.** No key is bundled, none is read
  from a file, and ``fetch`` refuses to run without one passed in by
  the caller (sourced from the user's secret store / environment by
  the calling code, never logged, never written to health records).
* **Budget-guarded.** Every call passes the paid-source budget guard
  (``budget.py``), whose default limit is zero -- so even with a key,
  nothing runs until the user sets a budget.
* **Publisher labelled.** Every job carries its ``publisher`` exactly
  as the aggregator reports it. A listing published by a hunt-only
  platform is marked ``hunt_only``; the apply link is then a lead for
  the mirror hunt, not an application route.
* **Dates are republication-aware.** ``job_posted_at_datetime_utc``
  is the aggregator's posting timestamp; it is recorded with
  ``date_source="aggregator_posted_at"`` so downstream freshness
  logic knows it may lag or lead the employer's own date. The
  employer's board, when found, wins.

Parsing is pure and fixture-tested; fetching needs a key, a budget,
and a network, in that order.
"""

from __future__ import annotations

import json
from urllib.parse import urlencode

from .budget import BudgetGuard
from .canonical import make_job, normalise_workplace
from .fetch import fetch_json
from .mirror import is_blocked_apply_url

API_HOST = "jsearch.p.rapidapi.com"
BASE_URL = f"https://{API_HOST}/search"

# Assumed price of one search call, in cents, for budget accounting.
# Callers on a different plan pass their real per-call cost; the
# guard's job is to refuse at zero, not to know the price list.
DEFAULT_CALL_COST_CENTS = 1


class JSearchDisabled(RuntimeError):
    """JSearch was asked to run without a user key or budget."""


def build_url(config):
    """Search URL. Config: query (required), page, num_pages,
    date_posted (all/today/3days/week/month), remote_jobs_only,
    employment_types, country."""
    config = config or {}
    query = str(config.get("query") or "").strip()
    if not query:
        raise ValueError("jsearch config requires 'query'")
    params = {
        "query": query,
        "page": str(config.get("page") or 1),
        "num_pages": str(config.get("num_pages") or 1),
        "date_posted": str(config.get("date_posted") or "week"),
    }
    if config.get("remote_jobs_only"):
        params["remote_jobs_only"] = "true"
    if config.get("employment_types"):
        params["employment_types"] = str(config["employment_types"])
    if config.get("country"):
        params["country"] = str(config["country"])
    return f"{BASE_URL}?{urlencode(params)}"


def build_headers(api_key):
    if not api_key:
        raise JSearchDisabled(
            "JSearch is off: no user API key was supplied. It stays "
            "off until the user provides their own key.")
    return {"X-RapidAPI-Key": api_key, "X-RapidAPI-Host": API_HOST}


def _location(item):
    parts = [item.get("job_city"), item.get("job_state"),
             item.get("job_country")]
    location = ", ".join(str(p).strip() for p in parts if p) or None
    if item.get("job_is_remote"):
        location = "Remote" + (f", {location}" if location else "")
    return location


def parse(payload, **_context):
    """Parse a JSearch search response into canonical jobs."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        payload = json.loads(payload) if payload.strip() else {}
    jobs = []
    for item in (payload or {}).get("data") or []:
        publisher = item.get("job_publisher") or None
        apply_link = item.get("job_apply_link") or ""
        hunt_only = bool(apply_link and is_blocked_apply_url(apply_link))
        salary = None
        if item.get("job_min_salary") or item.get("job_max_salary"):
            salary = {
                "min": item.get("job_min_salary"),
                "max": item.get("job_max_salary"),
                "currency": item.get("job_salary_currency"),
                "period": item.get("job_salary_period"),
            }
        jobs.append(make_job(
            source="jsearch", source_family="aggregator",
            publisher=publisher,
            company=item.get("employer_name") or "",
            title=item.get("job_title") or "",
            location=_location(item),
            workplace_type="remote" if item.get("job_is_remote")
            else normalise_workplace(None, _location(item)),
            department=item.get("job_department"),
            employment_type=item.get("job_employment_type"),
            description=item.get("job_description") or "",
            job_url=apply_link,
            apply_url=None if hunt_only else (apply_link or None),
            external_id=item.get("job_id"),
            date_posted=item.get("job_posted_at_datetime_utc"),
            date_source="aggregator_posted_at",
            hunt_only=hunt_only,
            provenance={
                "publisher": publisher,
                "salary": salary,
                "employer_website": item.get("employer_website"),
                "apply_is_direct": item.get("job_apply_is_direct"),
                "offer_expiration": item.get("job_offer_expiration_datetime_utc"),
            },
        ))
    return jobs


def fetch(config, *, api_key=None, budget=None,
          call_cost_cents=DEFAULT_CALL_COST_CENTS, opener=None,
          user_agent=None):
    """Fetch one JSearch search. Refuses without key and budget.

    ``budget`` is a ``budget.BudgetGuard``; when omitted, a fresh
    zero-budget guard is used, which refuses -- paid calls are opt-in
    twice over (key plus budget), never by accident.
    """
    headers = build_headers(api_key)  # raises when no key
    guard = budget if budget is not None else BudgetGuard()
    decision = guard.authorize(call_cost_cents)
    if not decision["allowed"]:
        raise JSearchDisabled(
            f"JSearch call refused by budget guard: {decision['reason']}")
    payload = fetch_json(build_url(config), headers=headers,
                         opener=opener, user_agent=user_agent)
    guard.record(call_cost_cents)
    return parse(payload)
