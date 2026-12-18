"""ATS public-endpoint adapters: URL builders + response parsers.

Official-board adapters -- Greenhouse, Lever, Ashby, Workday,
SmartRecruiters, Workable, Recruitee, Personio, Breezy -- each with:

* ``build_<ats>_url(config)`` (Workday: ``build_workday_request``,
  returning ``(url, body)`` because its public endpoint is a POST), and
* ``parse_<ats>(payload, company=..., now=...)`` returning canonical
  job dicts (see ``canonical.py``), pure and fixture-testable.

Plus generic dispatchers ``build_url(source_id, config)`` /
``parse(source_id, payload, **context)`` / ``fetch(source_id, config,
opener=None)`` satisfying the registry contract.

Every endpoint here is the public, unauthenticated one the board
itself serves to anonymous visitors. No rendered pages are scraped,
no login is used, and applying always happens on the employer's own
page. Fetching goes through ``fetch.py`` (real browser User-Agent by
default -- several of these endpoints 403 the default urllib agent;
see that module's docstring).

Date rule: first publication wins. Greenhouse ``first_published`` is
preferred over ``updated_at``; Ashby ``publishedAt`` over any update
field; Workable ``published_on`` over ``created_at``; feeds likewise.
Workday only states relative wording ("Posted 3 Days Ago"), so the
hint is kept verbatim and resolved against the caller's ``now``.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import quote, urlencode

from .canonical import (
    make_job,
    normalise_workplace,
    parse_datetime,
    resolve_relative_hint,
    strip_html,
)
from .fetch import fetch_json, fetch_text
from .registry import ATS_SOURCE_IDS

__all__ = [
    "ATS_SOURCE_IDS", "build_url", "build_request", "parse", "fetch",
    "build_greenhouse_url", "parse_greenhouse",
    "build_lever_url", "parse_lever",
    "build_ashby_url", "parse_ashby",
    "build_workday_request", "build_workday_detail_url", "parse_workday",
    "build_smartrecruiters_url", "parse_smartrecruiters",
    "build_workable_url", "parse_workable",
    "build_recruitee_url", "parse_recruitee",
    "build_personio_url", "parse_personio",
    "build_breezy_url", "parse_breezy",
]


def _require(config, key, source_id):
    value = (config or {}).get(key)
    if not value:
        raise ValueError(f"{source_id} config requires {key!r}")
    return str(value).strip()


def _as_payload(payload):
    """Accept dict/list/str/bytes; decode JSON text when needed."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        text = payload.strip()
        if text.startswith(("{", "[")):
            return json.loads(text)
        return text
    return payload


def _join_location(*parts):
    cleaned = [str(p).strip() for p in parts if p and str(p).strip()]
    return ", ".join(cleaned) or None


def _label(value):
    """SmartRecruiters/Breezy wrap labels as {'label'/'name': ...}."""
    if isinstance(value, dict):
        return value.get("label") or value.get("name")
    return value


# ---------------------------------------------------------------- Greenhouse

def build_greenhouse_url(config):
    token = quote(_require(config, "board_token", "greenhouse"), safe="")
    return (f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
            "?content=true")


def parse_greenhouse(payload, *, company="", board_token="", **_context):
    data = _as_payload(payload)
    jobs = []
    for item in (data or {}).get("jobs", []):
        departments = item.get("departments") or []
        department = departments[0].get("name") if departments else None
        location = (item.get("location") or {}).get("name")
        jobs.append(make_job(
            source="greenhouse", source_family="official",
            company=company or board_token,
            title=item.get("title", ""),
            location=location,
            department=department,
            description=item.get("content", ""),
            job_url=item.get("absolute_url", ""),
            external_id=item.get("id"),
            # first_published is the true posting date; updated_at is
            # only an edit stamp and must never pose as the age.
            date_posted=item.get("first_published"),
            date_updated=item.get("updated_at"),
            date_source="first_published",
            provenance={"board_token": board_token or None,
                        "requisition_id": item.get("requisition_id")},
        ))
    return jobs


# --------------------------------------------------------------------- Lever

def build_lever_url(config):
    site = quote(_require(config, "site", "lever"), safe="")
    return f"https://api.lever.co/v0/postings/{site}?mode=json"


def parse_lever(payload, *, company="", site="", **_context):
    data = _as_payload(payload)
    jobs = []
    for item in data or []:
        categories = item.get("categories") or {}
        description = item.get("descriptionPlain") or strip_html(
            item.get("description", ""))
        for section in item.get("lists") or []:
            description += "\n\n" + strip_html(
                f"{section.get('text', '')}\n{section.get('content', '')}")
        jobs.append(make_job(
            source="lever", source_family="official",
            company=company or site,
            title=item.get("text", ""),
            location=categories.get("location"),
            workplace_type=normalise_workplace(
                item.get("workplaceType"), categories.get("location")),
            department=categories.get("department") or categories.get("team"),
            employment_type=categories.get("commitment"),
            description=description,
            job_url=item.get("hostedUrl", ""),
            apply_url=item.get("applyUrl"),
            external_id=item.get("id"),
            date_posted=item.get("createdAt"),  # epoch milliseconds
            date_source="created_at",
            provenance={"site": site or None,
                        "team": categories.get("team")},
        ))
    return jobs


# --------------------------------------------------------------------- Ashby

def build_ashby_url(config):
    org = quote(_require(config, "org", "ashby"), safe="")
    return (f"https://api.ashbyhq.com/posting-api/job-board/{org}"
            "?includeCompensation=true")


def parse_ashby(payload, *, company="", org="", **_context):
    data = _as_payload(payload)
    jobs = []
    for item in (data or {}).get("jobs", []):
        if item.get("isListed") is False:
            continue  # unlisted postings are not public listings
        location = item.get("locationName") or _join_location(
            (item.get("address") or {}).get("postalAddress", {})
            .get("addressLocality"),
            (item.get("address") or {}).get("postalAddress", {})
            .get("addressCountry"))
        compensation = item.get("compensation") or {}
        jobs.append(make_job(
            source="ashby", source_family="official",
            company=company or org,
            title=item.get("title", ""),
            location=location,
            workplace_type=normalise_workplace(
                item.get("workplaceType"), location),
            department=item.get("departmentName") or item.get("teamName"),
            employment_type=item.get("employmentType"),
            description=item.get("descriptionHtml")
            or item.get("descriptionPlain", ""),
            job_url=item.get("jobUrl", ""),
            apply_url=item.get("applyUrl"),
            external_id=item.get("id"),
            date_posted=item.get("publishedAt"),
            date_updated=item.get("updatedAt"),
            date_source="published_at",
            provenance={
                "org": org or None,
                "team": item.get("teamName"),
                "compensation_summary":
                    compensation.get("compensationTierSummary")
                    or compensation.get("summary"),
            },
        ))
    return jobs


# ------------------------------------------------------------------- Workday

def build_workday_request(config, *, limit=20, offset=0, search_text=""):
    """Workday's public careers endpoint is a POST returning JSON.

    Config: ``tenant`` (e.g. "acme"), ``site`` (careers site name),
    optional ``wd_host`` (e.g. "wd5"; defaults to "wd1"). Returns
    ``(url, body_dict)``.
    """
    tenant = _require(config, "tenant", "workday")
    site = _require(config, "site", "workday")
    wd_host = str((config or {}).get("wd_host") or "wd1").strip()
    url = (f"https://{tenant}.{wd_host}.myworkdayjobs.com"
           f"/wday/cxs/{quote(tenant, safe='')}/{quote(site, safe='')}/jobs")
    body = {
        "appliedFacets": {},
        "limit": int(limit),
        "offset": int(offset),
        "searchText": search_text or "",
    }
    return url, body


def build_workday_detail_url(config, external_path):
    tenant = _require(config, "tenant", "workday")
    site = _require(config, "site", "workday")
    wd_host = str((config or {}).get("wd_host") or "wd1").strip()
    path = external_path if external_path.startswith("/") \
        else f"/{external_path}"
    return (f"https://{tenant}.{wd_host}.myworkdayjobs.com"
            f"/wday/cxs/{quote(tenant, safe='')}/{quote(site, safe='')}"
            f"{path}")


def parse_workday(payload, *, company="", tenant="", site="",
                  wd_host="wd1", now=None, **_context):
    data = _as_payload(payload)
    now = now or datetime.now(timezone.utc)
    base = f"https://{tenant}.{wd_host}.myworkdayjobs.com"
    jobs = []
    for item in (data or {}).get("jobPostings", []):
        external_path = item.get("externalPath") or ""
        # Human-facing URL: /en-US/{site}{externalPath}
        job_url = f"{base}/en-US/{site}{external_path}" \
            if tenant and site and external_path else ""
        hint = item.get("postedOn")  # e.g. "Posted 3 Days Ago"
        posted = parse_datetime(hint) or resolve_relative_hint(hint, now)
        bullet = item.get("bulletFields") or []
        jobs.append(make_job(
            source="workday", source_family="official",
            company=company or tenant,
            title=item.get("title", ""),
            location=item.get("locationsText"),
            job_url=job_url,
            external_id=bullet[0] if bullet else external_path or None,
            date_posted=posted,
            date_source="relative_hint" if posted else "unknown",
            posted_date_hint=hint if posted else None,
            provenance={"tenant": tenant or None, "site": site or None,
                        "external_path": external_path or None,
                        "total_postings": (data or {}).get("total")},
        ))
    return jobs


# ------------------------------------------------------------ SmartRecruiters

def build_smartrecruiters_url(config, *, limit=100, offset=0):
    company_id = quote(
        _require(config, "company_id", "smartrecruiters"), safe="")
    query = urlencode({"limit": int(limit), "offset": int(offset)})
    return (f"https://api.smartrecruiters.com/v1/companies/"
            f"{company_id}/postings?{query}")


def parse_smartrecruiters(payload, *, company="", company_id="",
                          **_context):
    data = _as_payload(payload)
    jobs = []
    for item in (data or {}).get("content", []):
        item_company = item.get("company") or {}
        identifier = item_company.get("identifier") or company_id
        location_data = item.get("location") or {}
        location = _join_location(
            location_data.get("city"), location_data.get("region"),
            location_data.get("country"))
        if location_data.get("remote"):
            location = _join_location("Remote", location)
        job_url = item.get("applyUrl") or item.get("postingUrl") or (
            f"https://jobs.smartrecruiters.com/{identifier}/{item.get('id')}"
            if identifier and item.get("id") else "")
        jobs.append(make_job(
            source="smartrecruiters", source_family="official",
            company=company or item_company.get("name") or identifier,
            title=item.get("name", ""),
            location=location,
            workplace_type="remote" if location_data.get("remote") else None,
            department=_label(item.get("department")),
            employment_type=_label(item.get("typeOfEmployment")),
            job_url=job_url,
            external_id=item.get("id"),
            date_posted=item.get("releasedDate"),
            date_source="released_date",
            provenance={"company_id": identifier or None,
                        "function": _label(item.get("function")),
                        "ref": item.get("ref")},
        ))
    return jobs


# ------------------------------------------------------------------ Workable

def build_workable_url(config):
    account = quote(_require(config, "account", "workable"), safe="")
    return (f"https://apply.workable.com/api/v1/widget/accounts/"
            f"{account}?details=true")


def parse_workable(payload, *, company="", account="", **_context):
    data = _as_payload(payload)
    jobs = []
    for item in (data or {}).get("jobs", []):
        location_data = item.get("location") or {}
        location = _join_location(
            location_data.get("city"), location_data.get("state"),
            location_data.get("country"))
        remote = bool(item.get("telecommuting")
                      or location_data.get("telecommuting"))
        if remote:
            location = _join_location("Remote", location)
        jobs.append(make_job(
            source="workable", source_family="official",
            company=company or account,
            title=item.get("title", ""),
            location=location,
            workplace_type="remote" if remote else None,
            department=item.get("department"),
            employment_type=item.get("employment_type"),
            description=item.get("description", ""),
            job_url=item.get("url") or item.get("shortlink", ""),
            apply_url=item.get("application_url"),
            external_id=item.get("shortcode") or item.get("code"),
            # published_on is first publication; created_at is when the
            # draft was created and can predate publication.
            date_posted=item.get("published_on") or item.get("created_at"),
            date_updated=item.get("updated_at"),
            date_source="published_on" if item.get("published_on")
            else "created_at",
            provenance={"account": account or None,
                        "shortlink": item.get("shortlink")},
        ))
    return jobs


# ----------------------------------------------------------------- Recruitee

def build_recruitee_url(config):
    slug = _require(config, "company_slug", "recruitee")
    return f"https://{quote(slug, safe='')}.recruitee.com/api/offers/"


def parse_recruitee(payload, *, company="", company_slug="", **_context):
    data = _as_payload(payload)
    jobs = []
    for item in (data or {}).get("offers", []):
        if item.get("status") and item["status"] != "published":
            continue
        location = item.get("location") or _join_location(
            item.get("city"), item.get("country"))
        remote = bool(item.get("remote"))
        if remote and location and "remote" not in location.lower():
            location = _join_location("Remote", location)
        jobs.append(make_job(
            source="recruitee", source_family="official",
            company=company or item.get("company_name") or company_slug,
            title=item.get("title", ""),
            location=location,
            workplace_type="remote" if remote else None,
            department=item.get("department"),
            employment_type=item.get("employment_type_code"),
            description=item.get("description", ""),
            job_url=item.get("careers_url", ""),
            apply_url=item.get("careers_apply_url"),
            external_id=item.get("id") or item.get("slug"),
            date_posted=item.get("published_at") or item.get("created_at"),
            date_updated=item.get("updated_at"),
            date_source="published_at" if item.get("published_at")
            else "created_at",
            provenance={"company_slug": company_slug or None,
                        "slug": item.get("slug")},
        ))
    return jobs


# ------------------------------------------------------------------ Personio

def build_personio_url(config, *, language="en"):
    slug = _require(config, "company_slug", "personio")
    domain = str((config or {}).get("domain") or "jobs.personio.com")
    return (f"https://{quote(slug, safe='')}.{domain}/xml"
            f"?language={quote(language, safe='')}")


def parse_personio(payload, *, company="", company_slug="",
                   domain="jobs.personio.com", language="en", **_context):
    """Personio publishes an XML feed (``workzag-jobs/position``)."""
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if not isinstance(payload, str) or not payload.strip():
        return []
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    jobs = []
    for position in root.iter("position"):
        def text_of(tag):
            element = position.find(tag)
            return element.text.strip() \
                if element is not None and element.text else None

        job_id = text_of("id")
        description_parts = []
        descriptions = position.find("jobDescriptions")
        if descriptions is not None:
            for entry in descriptions.findall("jobDescription"):
                name = entry.findtext("name") or ""
                value = entry.findtext("value") or ""
                description_parts.append(f"{name}\n{strip_html(value)}")
        job_url = (
            f"https://{company_slug}.{domain}/job/{job_id}"
            f"?language={language}"
            if company_slug and job_id else "")
        jobs.append(make_job(
            source="personio", source_family="official",
            company=company or company_slug,
            title=text_of("name") or "",
            location=text_of("office"),
            department=text_of("department"),
            employment_type=text_of("employmentType"),
            description="\n\n".join(description_parts),
            job_url=job_url,
            external_id=job_id,
            date_posted=text_of("createdAt"),
            date_source="created_at",
            provenance={"company_slug": company_slug or None,
                        "seniority": text_of("seniority"),
                        "schedule": text_of("schedule"),
                        "occupation": text_of("occupation")},
        ))
    return jobs


# -------------------------------------------------------------------- Breezy

def build_breezy_url(config):
    slug = _require(config, "company_slug", "breezy")
    return f"https://{quote(slug, safe='')}.breezy.hr/json"


def parse_breezy(payload, *, company="", company_slug="", **_context):
    data = _as_payload(payload)
    jobs = []
    for item in data or []:
        location_data = item.get("location") or {}
        if isinstance(location_data, str):
            location = location_data
            remote = "remote" in location.lower()
        else:
            location = location_data.get("name") or _join_location(
                location_data.get("city"),
                _label(location_data.get("state")),
                _label(location_data.get("country")))
            remote = bool(location_data.get("is_remote"))
        if remote and location and "remote" not in location.lower():
            location = _join_location("Remote", location)
        jobs.append(make_job(
            source="breezy", source_family="official",
            company=company or company_slug,
            title=item.get("name") or item.get("title", ""),
            location=location,
            workplace_type="remote" if remote else None,
            department=_label(item.get("department")),
            employment_type=_label(item.get("type")),
            description=item.get("description", ""),
            job_url=item.get("url", ""),
            apply_url=item.get("apply_url"),
            external_id=item.get("id") or item.get("friendly_id"),
            date_posted=item.get("published_date")
            or item.get("creation_date"),
            date_source="published_date" if item.get("published_date")
            else "creation_date",
            provenance={"company_slug": company_slug or None,
                        "friendly_id": item.get("friendly_id")},
        ))
    return jobs


# ------------------------------------------------------------------ dispatch

_BUILDERS = {
    "greenhouse": build_greenhouse_url,
    "lever": build_lever_url,
    "ashby": build_ashby_url,
    "smartrecruiters": build_smartrecruiters_url,
    "workable": build_workable_url,
    "recruitee": build_recruitee_url,
    "personio": build_personio_url,
    "breezy": build_breezy_url,
}

_PARSERS = {
    "greenhouse": parse_greenhouse,
    "lever": parse_lever,
    "ashby": parse_ashby,
    "workday": parse_workday,
    "smartrecruiters": parse_smartrecruiters,
    "workable": parse_workable,
    "recruitee": parse_recruitee,
    "personio": parse_personio,
    "breezy": parse_breezy,
}

# Context keys each parser accepts, drawn from the source config.
_CONTEXT_KEYS = {
    "greenhouse": ("company", "board_token"),
    "lever": ("company", "site"),
    "ashby": ("company", "org"),
    "workday": ("company", "tenant", "site", "wd_host"),
    "smartrecruiters": ("company", "company_id"),
    "workable": ("company", "account"),
    "recruitee": ("company", "company_slug"),
    "personio": ("company", "company_slug", "domain"),
    "breezy": ("company", "company_slug"),
}


def _check(source_id):
    if source_id not in ATS_SOURCE_IDS:
        raise KeyError(
            f"unknown ATS source {source_id!r}; known: {ATS_SOURCE_IDS}")


def _selected():
    from . import ats_selected
    return ats_selected


def build_url(source_id, config):
    """URL for a GET-endpoint ATS. Workday needs build_request."""
    _check(source_id)
    if source_id in _selected().SELECTED_SOURCE_IDS:
        return _selected().build_url(source_id, config)
    if source_id == "workday":
        raise ValueError(
            "workday is a POST endpoint; use build_request()")
    return _BUILDERS[source_id](config)


def build_request(source_id, config):
    """``(url, body_or_None)`` for any ATS source."""
    _check(source_id)
    if source_id in _selected().SELECTED_SOURCE_IDS:
        return _selected().build_request(source_id, config)
    if source_id == "workday":
        return build_workday_request(config)
    return _BUILDERS[source_id](config), None


def parse(source_id, payload, **context):
    _check(source_id)
    if source_id in _selected().SELECTED_SOURCE_IDS:
        return _selected().parse(source_id, payload, **context)
    return _PARSERS[source_id](payload, **context)


def fetch(source_id, config, *, opener=None, now=None, user_agent=None):
    """Fetch one employer's board and parse it. Live path; not in tests
    except through a fake ``opener``."""
    _check(source_id)
    if source_id in _selected().SELECTED_SOURCE_IDS:
        return _selected().fetch(
            source_id, config, opener=opener, user_agent=user_agent)
    url, body = build_request(source_id, config)
    context = {key: config[key] for key in _CONTEXT_KEYS[source_id]
               if config.get(key)}
    if now is not None:
        context["now"] = now
    if source_id == "personio":
        payload = fetch_text(url, opener=opener, user_agent=user_agent)
    else:
        payload = fetch_json(url, method="POST" if body else "GET",
                             body=body, opener=opener,
                             user_agent=user_agent)
    return parse(source_id, payload, **context)
