"""Firecrawl adapter: jobs/people tools + Alexandria provider routes.

One key (or one hosted MCP connection) reaches several capabilities:

- ``jobs_search``, normalised job rows (title/company/location/remote/
  posted date/apply link/status), ``max_credits`` capped.
- ``people_company_search`` / ``people_company_enrich``, exec finding
  and verified work email via Firecrawl's provider waterfall.
- ``alexandria_library_read``, raw provider routes: Hirebase and
  BlitzAPI job search, Hirebase salary benchmark, Apollo people match
  (fallback), HarvestAPI LinkedIn posts. ``alexandria_library_search``
  (the catalogue) is free; provider calls bill Firecrawl credits per
  provider rate (for example Hirebase jobs 2 credits/job returned,
  Hirebase salary benchmark 168 credits/report, HarvestAPI profile
  posts 4 credits/call, rates read from the Alexandria contracts).

Transport, in order: an injected callable (tests), the hosted-MCP
subprocess client when present on disk, else direct HTTPS JSON-RPC to
the hosted MCP endpoint with ``FIRECRAWL_API_KEY`` from the environment.
No key is ever read from a file in this package or logged.

Every credit-spending call is budget-guarded and passes an explicit
``max_credits`` cap where the tool supports one. The default guard cap
is zero, so nothing spends until a free-tier credit cap (reported) or a
paid cap is set. Results name their tier, e.g. ``firecrawl:jobs_search``
or ``firecrawl:alexandria/hirebase``, never a silent downgrade.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from ..base import (AuthFailed, BudgetExceeded, BudgetGuard, ExecPerson,
                    JobRow, NotConnected, OutOfCredits, PostItem,
                    ProviderError, SalaryBenchmark)
from ..jobs import JobQuery
from ..people import PeopleQuery, apply_do_not_contact, infer_role_kind
from ..posts import PostsQuery, within_window
from ..salary import SalaryQuery

PROVIDER_ID = "firecrawl"
CONNECT_URL = "https://alexandria.firecrawl.dev/go/jobtools"
KEY_ENV = "FIRECRAWL_API_KEY"
MCP_ENDPOINT = "https://mcp.firecrawl.dev/v2/mcp"
DEFAULT_CLIENT_PATH = os.path.expanduser(
    "~/workspace/custom-connectors/custom.firecrawl/bin/client.py")
OBJECTIVE = "Find fitting open roles and the people who own hiring for them"

# Alexandria capability addresses, verified against the live catalogue
# (alexandria_library_search, free) on 2026-12-11.
ALEXANDRIA_CAPS = {
    ("hirebase", "jobs"): "jobs/search",
    ("hirebase", "salary"): "insights/salary-benchmark",
    ("blitzapi", "jobs"): "jobs/search",
    ("blitzapi", "people"): "people/search",
    ("blitzapi", "email"): "people/email",
    ("apollo", "people_search"): "people/search",
    ("apollo", "people_match"): "people/match",
    ("harvestapi", "profile_posts"): "linkedin/profile-posts",
    ("harvestapi", "company_posts"): "linkedin/company-posts",
    ("hunter", "email_find"): "people/email-find",
    ("hunter", "email_verify"): "people/email-verify",
}

RECRUITER_MARKERS = ("staffing", "recruiting", "recruitment agency",
                     "talent agency", "headhunt", "executive search",
                     "personnel services")


# --------------------------------------------------------------------------
# Defensive payload helpers (provider shapes vary; never crash on a row)
# --------------------------------------------------------------------------

def unwrap(payload) -> dict:
    """MCP result -> the JSON object inside it (structuredContent wins,
    else the first text block parsed as JSON, else the payload itself)."""
    if not isinstance(payload, dict):
        return {"data": payload}
    structured = payload.get("structuredContent")
    if isinstance(structured, dict) and structured:
        return structured
    for block in payload.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            try:
                parsed = json.loads(block.get("text") or "")
            except (ValueError, TypeError):
                continue
            if isinstance(parsed, dict):
                return parsed
            return {"data": parsed}
    return payload


def find_list(payload: dict, keys) -> list:
    """First list found under any of ``keys``, searching one level of
    nesting (``data``/``results`` wrappers, Alexandria ``calls``)."""
    if not isinstance(payload, dict):
        return []
    for key in keys:
        value = payload.get(key)
        if isinstance(value, list):
            return value
    for wrapper in ("data", "result", "results", "output"):
        inner = payload.get(wrapper)
        if isinstance(inner, list):
            return inner
        if isinstance(inner, dict):
            found = find_list(inner, keys)
            if found:
                return found
    calls = payload.get("calls") or payload.get("call_results")
    if isinstance(calls, list):
        for call in calls:
            if isinstance(call, dict):
                found = find_list(unwrap(call), keys)
                if found:
                    return found
    return []


def first(row: dict, *keys):
    for key in keys:
        value = row.get(key) if isinstance(row, dict) else None
        if value not in (None, "", [], {}):
            return value
    return None


def as_number(value) -> Optional[float]:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        cleaned = re.sub(r"[^0-9.\-]", "", value.replace(",", ""))
        try:
            return float(cleaned) if cleaned not in ("", "-", ".") else None
        except ValueError:
            return None
    return None


def credits_used(payload: dict) -> Optional[int]:
    for key in ("credits_used", "creditsUsed", "credits_charged",
                "creditsCharged", "credits"):
        value = payload.get(key) if isinstance(payload, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return int(value)
    usage = payload.get("usage") if isinstance(payload, dict) else None
    if isinstance(usage, dict):
        return credits_used(usage)
    return None


def parse_salary(row: dict):
    """(min, max, currency) from the shapes providers actually send."""
    salary = first(row, "salary", "salary_range", "salary_annual",
                   "compensation", "pay")
    if isinstance(salary, dict):
        return (as_number(first(salary, "min", "minimum", "low", "from")),
                as_number(first(salary, "max", "maximum", "high", "to")),
                first(salary, "currency", "currency_code"))
    if isinstance(salary, str) and salary.strip():
        # e.g. "$120,000 - $150,000 a year", "120K-150K USD"
        amounts = []
        for amount, suffix in re.findall(
                r"([0-9][0-9,]*(?:\.[0-9]+)?)\s*([kK])?", salary):
            value = as_number(amount)
            if value is not None:
                amounts.append(value * 1000 if suffix else value)
        currency = next((code for code in
                         ("USD", "EUR", "GBP", "NGN", "INR", "CAD", "AUD")
                         if code in salary.upper()), None)
        if amounts:
            return (min(amounts), max(amounts), currency)
    return (as_number(first(row, "salary_min", "min_salary", "salary_from")),
            as_number(first(row, "salary_max", "max_salary", "salary_to")),
            first(row, "salary_currency", "currency"))


def parse_job(row, tier: str) -> Optional[JobRow]:
    if not isinstance(row, dict):
        return None
    title = first(row, "title", "job_title", "name", "position") or ""
    company = first(row, "company", "company_name", "employer",
                    "organization", "organisation") or ""
    if isinstance(company, dict):
        company = first(company, "name", "company_name") or ""
    if not title and not company:
        return None
    salary_min, salary_max, currency = parse_salary(row)
    location = first(row, "location", "job_location", "city")
    if isinstance(location, dict):
        location = ", ".join(str(v) for v in (
            location.get("city"), location.get("region"),
            location.get("country")) if v) or None
    if not location and isinstance(row.get("locations"), list) and row["locations"]:
        first_loc = row["locations"][0]
        location = (first_loc if isinstance(first_loc, str) else
                    ", ".join(str(v) for v in (
                        first_loc.get("city"), first_loc.get("region"),
                        first_loc.get("country")) if v) or None)
    remote = first(row, "remote", "is_remote", "workplace_type",
                   "location_type", "work_type")
    if isinstance(remote, str):
        remote = remote.strip().lower() in ("remote", "true", "yes")
    elif not isinstance(remote, bool):
        remote = None
    haystack = f"{company} {title}".lower()
    return JobRow(
        title=str(title), company=str(company),
        location=("Remote" if str(location).upper() == "TELECOMMUTE"
                  else str(location)) if location else None, remote=remote,
        salary_min=salary_min, salary_max=salary_max,
        salary_currency=str(currency) if currency else None,
        date_posted=(str(first(row, "date_posted", "posted_at",
                               "posted_date", "published_at", "date"))
                     if first(row, "date_posted", "posted_at", "posted_date",
                              "published_at", "date") else None),
        apply_url=first(row, "apply_url", "application_link", "apply_link",
                        "application_url"),
        source_url=first(row, "source_url", "url", "job_url", "link",
                         "posting_url"),
        provider=PROVIDER_ID, tier=tier,
        is_recruiter=bool(row.get("is_recruiter") or row.get("is_agency")
                          or any(m in haystack for m in RECRUITER_MARKERS)),
        raw=row,
    )


def parse_person(row, tier: str, company: str = "") -> Optional[ExecPerson]:
    if not isinstance(row, dict):
        return None
    # Enrich responses nest values under fields.<name>.value
    fields = row.get("fields") if isinstance(row.get("fields"), dict) else {}

    def field_value(name):
        entry = fields.get(name)
        if isinstance(entry, dict):
            return entry.get("value"), bool(entry.get("verified"))
        return entry, False

    name = first(row, "name", "full_name", "person_name")
    if not name:
        parts = [first(row, "first_name"), first(row, "last_name")]
        name = " ".join(str(p) for p in parts if p) or None
    if not name:
        return None
    title = first(row, "title", "job_title", "headline", "position") or ""
    employer = first(row, "company", "company_name", "organization",
                     "current_company") or company
    if isinstance(employer, dict):
        employer = first(employer, "name") or company
    email, verified = field_value("work_email")
    if not email:
        email, verified = field_value("email")
    if not email:
        email = first(row, "email", "work_email", "email_address")
        verified = bool(first(row, "email_verified", "verified",
                              "email_status") in (True, "verified", "valid"))
    linkedin = first(row, "linkedin_url", "linkedin", "profile_url",
                     "linkedin_link")
    confidence = as_number(first(row, "ownership_confidence", "confidence",
                                 "score"))
    if confidence is not None and confidence > 1:
        confidence = confidence / 100.0
    return ExecPerson(
        name=str(name), title=str(title), company=str(employer or ""),
        linkedin_url=str(linkedin) if linkedin else None,
        email=str(email) if email else None,
        email_verified=bool(email and verified),
        ownership_confidence=confidence,
        role_kind=infer_role_kind(str(title)),
        provider=PROVIDER_ID, tier=tier,
    )


def parse_post(row, tier: str, kind: str = "linkedin") -> Optional[PostItem]:
    if not isinstance(row, dict):
        return None
    url = first(row, "url", "post_url", "link", "permalink") or ""
    text = first(row, "text", "content", "quote", "excerpt", "body") or ""
    title = first(row, "title", "headline") or str(text)[:120]
    if not url and not title:
        return None
    date = first(row, "date", "posted_at", "published_at", "created_at",
                 "timestamp")
    return PostItem(
        kind=first(row, "kind") or kind, title=str(title), url=str(url),
        date=str(date) if date else None, quote=str(text)[:500],
        provider=PROVIDER_ID, tier=tier,
    )


def parse_benchmark(payload: dict, tier: str) -> SalaryBenchmark:
    market = payload.get("market") if isinstance(payload.get("market"), dict) else {}
    source = {**payload, **market}
    percentiles = source.get("percentiles") or source.get("salary_percentiles") or {}
    if isinstance(percentiles, dict):
        source = {**percentiles, **source}
    confidence = as_number(first(source, "confidence", "confidence_score"))
    if confidence is not None and confidence > 1:
        confidence = confidence / 100.0
    n = first(source, "n", "sample_size", "observations", "count",
              "salary_observations")
    return SalaryBenchmark(
        median=as_number(first(source, "median", "p50", "percentile_50")),
        p25=as_number(first(source, "p25", "percentile_25")),
        p75=as_number(first(source, "p75", "percentile_75")),
        confidence=confidence,
        n=int(as_number(n)) if as_number(n) is not None else None,
        source=PROVIDER_ID, tier=tier,
        currency=first(source, "currency", "salary_currency"),
    )


# --------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------

def subprocess_transport(client_path: str) -> Callable:
    """Call the hosted-MCP subprocess client; map its exit codes
    (2 = out of credits, 3 = auth failed) onto the base error types."""
    def call(tool: str, arguments: dict) -> dict:
        with tempfile.NamedTemporaryFile(
                "w", suffix=".json", delete=False) as handle:
            json.dump(arguments, handle)
            args_path = handle.name
        try:
            proc = subprocess.run(
                [sys.executable, client_path, "call-tool", "--name", tool,
                 "--arguments-file", args_path],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=180)
        finally:
            os.unlink(args_path)
        if proc.returncode == 2:
            raise OutOfCredits(proc.stderr.strip() or "out of credits",
                               provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
        if proc.returncode == 3:
            raise AuthFailed(proc.stderr.strip() or "auth failed",
                             provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
        if proc.returncode != 0:
            raise ProviderError(
                (proc.stderr or proc.stdout or "firecrawl client failed")
                .strip()[:500], provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
        try:
            return json.loads(proc.stdout)
        except ValueError:
            raise ProviderError("firecrawl client returned non-JSON output",
                                provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
    return call


def https_transport(api_key: str) -> Callable:
    """Direct HTTPS JSON-RPC to the hosted MCP endpoint (key from env)."""
    def call(tool: str, arguments: dict) -> dict:
        body = json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }).encode()
        request = urllib.request.Request(MCP_ENDPOINT, data=body, headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {api_key}",
        }, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code == 402:
                raise OutOfCredits("Firecrawl credits exhausted (HTTP 402)",
                                   provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
            if exc.code in (401, 403):
                raise AuthFailed(f"Firecrawl rejected the key (HTTP {exc.code})",
                                 provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
            raise ProviderError(f"Firecrawl HTTP {exc.code}",
                                provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
        for line in raw.splitlines():
            if line.startswith("data:"):
                raw = line[5:].strip()
                break
        message = json.loads(raw)
        if "error" in message:
            raise ProviderError(str(message["error"])[:500],
                                provider=PROVIDER_ID, tier=f"firecrawl:{tool}")
        return message.get("result") or {}
    return call


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------

class FirecrawlAdapter:
    """Jobs + salary + people + posts through Firecrawl. Implements the
    four provider protocols; ``cost_rank`` sits after free/direct-free
    tiers in the waterfall."""

    provider_id = PROVIDER_ID
    tier = "firecrawl"
    cost_rank = 3

    def __init__(self, *, transport: Optional[Callable] = None,
                 budget: Optional[BudgetGuard] = None,
                 max_credits: Optional[int] = None,
                 env: Optional[dict] = None,
                 client_path: str = DEFAULT_CLIENT_PATH,
                 objective: str = OBJECTIVE):
        self.budget = budget if budget is not None else BudgetGuard()
        self.max_credits = max_credits
        self.env = os.environ if env is None else env
        self.client_path = client_path
        self.objective = objective
        self._transport = transport
        self.last_credits_unknown = False

    # -- plumbing ------------------------------------------------------
    def _get_transport(self) -> Callable:
        if self._transport is not None:
            return self._transport
        if self.client_path and Path(self.client_path).exists():
            self._transport = subprocess_transport(self.client_path)
        elif self.env.get(KEY_ENV):
            self._transport = https_transport(self.env[KEY_ENV])
        else:
            raise NotConnected(
                "Firecrawl is not connected: no MCP client found and "
                f"{KEY_ENV} is not set. Connect at {CONNECT_URL} and store "
                "the key in secure config.",
                provider=PROVIDER_ID, tier=self.tier,
                connect_url=CONNECT_URL, key_env=KEY_ENV)
        return self._transport

    def _credit_cap(self, tier: str) -> int:
        """Effective per-call cap: the smaller of the adapter cap and the
        budget's remaining credits. Zero remaining = refuse before calling."""
        remaining = self.budget.remaining_credits
        cap = remaining if self.max_credits is None else min(
            self.max_credits, remaining)
        if cap <= 0:
            raise BudgetExceeded(
                "no credit cap available for Firecrawl (default zero paid "
                "spend): set a free-tier credit cap or approve paid spend",
                provider=PROVIDER_ID, tier=tier)
        return int(cap)

    def _call(self, tool: str, arguments: dict, *, tier: str,
              paid: bool = True) -> dict:
        cap = None
        if paid:
            cap = self._credit_cap(tier)
            self.budget.require(credits=cap, provider=PROVIDER_ID, tier=tier)
            arguments = {**arguments, "max_credits": cap}
        arguments.setdefault("objective", self.objective)
        payload = unwrap(self._get_transport()(tool, arguments))
        if payload.get("isError"):
            text = str(payload)[:500]
            lowered = text.lower()
            if "credit" in lowered:
                raise OutOfCredits(text, provider=PROVIDER_ID, tier=tier)
            if "401" in lowered or "unauthorized" in lowered:
                raise AuthFailed(text, provider=PROVIDER_ID, tier=tier)
            raise ProviderError(text, provider=PROVIDER_ID, tier=tier)
        if paid:
            used = credits_used(payload)
            self.last_credits_unknown = used is None
            self.budget.record(credits=used or 0)
        return payload

    def credit_usage(self) -> dict:
        """Remaining/plan credits. Read-only; does not spend."""
        return self._call("firecrawl_credit_usage", {"view": "current"},
                          tier="firecrawl:credit_usage", paid=False)

    def alexandria_catalogue(self, command: str) -> dict:
        """Free Alexandria catalogue read (contracts/pricing discovery)."""
        return self._call("alexandria_library_search",
                          {"command": command},
                          tier="firecrawl:alexandria_catalogue", paid=False)

    def alexandria(self, provider: str, capability: str,
                   options: Optional[dict] = None, *,
                   expected_credits: Optional[int] = None) -> dict:
        """One Alexandria provider call. Note: alexandria_library_read
        has no max_credits argument, so the budget guard refuses up
        front when the remaining cap cannot cover the call's known
        contract rate (``expected_credits``); where the rate is per
        returned record and unknown in advance, a positive cap is
        required and actual spend is recorded/reported after."""
        tier = f"firecrawl:alexandria/{provider}"
        self._credit_cap(tier)  # raises on zero cap
        if expected_credits is not None:
            self.budget.require(credits=int(expected_credits),
                                provider=PROVIDER_ID, tier=tier)
        payload = unwrap(self._get_transport()("alexandria_library_read", {
            "calls": [{"provider": provider, "capability": capability,
                       "options": options or {}}],
            "objective": self.objective,
        }))
        used = credits_used(payload)
        self.last_credits_unknown = used is None
        self.budget.record(credits=used or 0)
        return payload

    # -- jobs ----------------------------------------------------------
    def search(self, query: JobQuery) -> list:
        tier = "firecrawl:jobs_search"
        rows, seen = [], set()
        for title in (query.titles or ("",)):
            arguments = {"limit": query.limit, "posted_within_days": query.days}
            if title:
                arguments["query"] = title
            if query.keywords:
                arguments["query"] = (arguments.get("query", "") + " "
                                      + " ".join(query.keywords)).strip()
            if query.location_text:
                arguments["location"] = query.location_text
            if query.remote is not None:
                arguments["remote"] = bool(query.remote)
            if query.company:
                arguments["company"] = query.company
            if query.boards_only:
                arguments["boards_only"] = True
            payload = self._call("jobs_search", arguments, tier=tier)
            for raw in find_list(payload, ("jobs", "results", "rows", "data")):
                row = parse_job(raw, tier)
                if row is None:
                    continue
                key = (row.apply_url or row.source_url
                       or f"{row.company}|{row.title}").lower()
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
        if query.sort == "salary":
            rows.sort(key=lambda r: (r.salary_max or r.salary_min or 0),
                      reverse=True)
        elif query.sort == "date":
            rows.sort(key=lambda r: r.date_posted or "", reverse=True)
        return rows[:query.limit] if len(query.titles) <= 1 else rows

    def search_via_alexandria(self, query: JobQuery,
                              provider: str = "hirebase") -> list:
        """Raw Hirebase/BlitzAPI job search through Alexandria."""
        tier = f"firecrawl:alexandria/{provider}"
        capability = ALEXANDRIA_CAPS[(provider, "jobs")]
        if provider == "hirebase":
            options = {"limit": query.limit, "days_ago": query.days,
                       "sort_by": {"salary": "salary", "date": "date_posted"}
                       .get(query.sort, "relevance")}
            if query.titles:
                options["job_titles"] = list(query.titles)
            if query.keywords:
                options["keywords"] = list(query.keywords)
            if query.remote:
                options["location_types"] = ["Remote"]
            if query.normalized_city or query.country_code:
                options["geo_locations"] = [{
                    "city": query.normalized_city or "",
                    "country": query.country_code or ""}]
            if query.company:
                options["company_name"] = query.company
        else:  # blitzapi: billed per returned posting, page capped at 10
            options = {"max_results": min(query.limit, 10)}
            if query.titles:
                options["job_titles"] = list(query.titles)
            if query.normalized_city:
                options["location"] = query.normalized_city
        payload = self.alexandria(provider, capability, options,
            expected_credits=(2 * query.limit if provider == "hirebase" else None))
        rows = [parse_job(raw, tier)
                for raw in find_list(payload, ("jobs", "results", "rows"))]
        return [row for row in rows if row is not None]

    # -- salary --------------------------------------------------------
    def benchmark(self, query: SalaryQuery) -> SalaryBenchmark:
        """Hirebase salary benchmark via Alexandria (168 credits/report
        at contract rate, the budget cap must cover it, so this never
        runs by accident on a small free-tier cap)."""
        tier = "firecrawl:alexandria/hirebase"
        options = {}
        if query.url:
            options["public_url"] = query.url
        if query.title:
            options["job_title"] = query.title
        if query.normalized_city or query.country_code:
            options["geo_locations"] = [{
                "city": query.normalized_city or "",
                "country": query.country_code or ""}]
        if query.remote:
            options["location_types"] = ["Remote"]
        payload = self.alexandria(
            "hirebase", ALEXANDRIA_CAPS[("hirebase", "salary")], options,
            expected_credits=168)
        inner = find_list(payload, ("results", "data"))
        return parse_benchmark(inner[0] if inner else payload, tier)

    # -- people --------------------------------------------------------
    def find_execs(self, query: PeopleQuery) -> list:
        tier = "firecrawl:people_company_search"
        filters = {}
        if query.titles:
            filters["titles"] = list(query.titles)
        if query.seniority:
            filters["seniority"] = list(query.seniority)
        if query.function:
            filters["functions"] = [query.function]
        if query.company_domain:
            filters["company_domains"] = [query.company_domain]
        arguments = {"entity": "person", "limit": query.limit}
        if filters:
            arguments["filters"] = filters
        if query.company and not query.company_domain:
            arguments["query"] = query.company
        payload = self._call("people_company_search", arguments, tier=tier)
        people = [parse_person(raw, tier, query.company)
                  for raw in find_list(payload, ("people", "results", "rows"))]
        people = [p for p in people if p is not None]
        for person in people:
            if person.ownership_confidence is None:
                # Transparent heuristic, shown to the user: seniority of
                # the title relative to the hire. Not a provider score.
                person.ownership_confidence = {
                    "hiring_manager": 0.7, "vp_clevel": 0.6,
                    "founder": 0.5, "other": 0.3}[person.role_kind]
        return apply_do_not_contact(people, query.do_not_contact)

    def verified_email(self, person: ExecPerson, *,
                       apollo_fallback: bool = True) -> ExecPerson:
        """Verified work email: people_company_enrich waterfall first,
        Apollo via Alexandria as the named fallback tier."""
        tier = "firecrawl:people_company_enrich"
        identity = ({"linkedin_url": person.linkedin_url}
                    if person.linkedin_url else
                    {"name": person.name, "company": person.company})
        payload = self._call("people_company_enrich", {
            "people": [identity], "contact_fields": ["work_email"],
            "verified_only": True,
        }, tier=tier)
        rows = find_list(payload, ("people", "results", "rows"))
        enriched = parse_person(rows[0], tier, person.company) if rows else None
        if enriched and enriched.email:
            person.email = enriched.email
            person.email_verified = enriched.email_verified
            person.tier = tier
            return person
        if not apollo_fallback:
            person.tier = tier
            return person
        apollo_tier = "firecrawl:alexandria/apollo"
        options = {}
        if person.linkedin_url:
            options["linkedin_url"] = person.linkedin_url
        else:
            options = {"name": person.name, "company": person.company}
        payload = self.alexandria(
            "apollo", ALEXANDRIA_CAPS[("apollo", "people_match")], options)
        rows = find_list(payload, ("people", "results", "rows"))
        single = payload.get("person") if isinstance(payload.get("person"), dict) else None
        match = parse_person(rows[0] if rows else single, apollo_tier,
                             person.company)
        if match and match.email:
            person.email = match.email
            person.email_verified = match.email_verified
        person.tier = apollo_tier
        return person

    # -- posts ---------------------------------------------------------
    def recent_posts(self, query: PostsQuery) -> list:
        """HarvestAPI LinkedIn posts via Alexandria (4 credits/call at
        contract rate). Public posts only; no user session involved."""
        tier = "firecrawl:alexandria/harvestapi"
        if query.linkedin_url:
            provider_cap = ALEXANDRIA_CAPS[("harvestapi", "profile_posts")]
            options = {"profile_url": query.linkedin_url,
                       "limit": query.limit}
            kind = "linkedin"
        elif query.company:
            provider_cap = ALEXANDRIA_CAPS[("harvestapi", "company_posts")]
            options = {"company": query.company, "limit": query.limit}
            kind = "company_news"
        else:
            raise ProviderError(
                "HarvestAPI posts need a LinkedIn profile URL or a company",
                provider=PROVIDER_ID, tier=tier)
        payload = self.alexandria("harvestapi", provider_cap, options,
                                  expected_credits=4)
        items = [parse_post(raw, tier, kind)
                 for raw in find_list(payload, ("posts", "results", "items"))]
        items = [item for item in items if item is not None]
        return within_window(items, query.days)[:query.limit]
