"""Selected employer-board adapters, written for this project.

Each adapter reads one employer's own public board surface: the JSON,
XML feed, or server-rendered list the board serves to anonymous
visitors. No login, no key, no registry data, no copied code. Config
names the board exactly (slug, portal, host, or ids from the
employer's own careers link); a wrong value fetches the wrong board,
so seeds are verified before saving, never guessed here.

Slug and host values land in request URLs, so they are validated
before any request: a slug is one host label, a host is a public
hostname with no credentials, port tricks, or private address.
Failures raise and are recorded by source health as degraded; an
empty board is a successful fetch with zero jobs.
"""

from __future__ import annotations

import ipaddress
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlencode

from .canonical import make_job, normalise_workplace, strip_html
from .fetch import fetch_json, fetch_text

SELECTED_SOURCE_IDS = (
    "bamboohr", "jazzhr", "teamtailor", "pinpoint", "rippling",
    "icims", "successfactors", "oracle_hcm", "adp", "phenom",
    "eightfold",
)

_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_HOST_RE = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$")


def _require(config, key, source_id):
    value = (config or {}).get(key)
    if not value or not str(value).strip():
        raise ValueError(f"{source_id} config requires {key!r}")
    return str(value).strip()


def _label(config, key, source_id):
    value = _require(config, key, source_id)
    if not _LABEL_RE.match(value):
        raise ValueError(
            f"{source_id} {key} must be one host label, got {value!r}")
    return value


def _host(config, key, source_id):
    value = _require(config, key, source_id).lower()
    if "://" in value:
        value = value.split("://", 1)[1].split("/", 1)[0]
    if "@" in value or ":" in value or not _HOST_RE.match(value):
        raise ValueError(f"{source_id} {key} must be a public hostname")
    if value == "localhost" or value.endswith(".local"):
        raise ValueError(f"{source_id} {key} must be a public hostname")
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return value
    if not ip.is_global:
        raise ValueError(f"{source_id} {key} must be a public hostname")
    return value


def _payload(payload):
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode("utf-8", errors="replace")
    if isinstance(payload, str):
        text = payload.strip()
        if text.startswith(("{", "[")):
            return json.loads(text)
        return text
    return payload


def _join(*parts):
    cleaned = [str(p).strip() for p in parts if p and str(p).strip()]
    return ", ".join(cleaned) or None


def _label_of(value):
    if isinstance(value, dict):
        return value.get("name") or value.get("label") \
            or value.get("shortName")
    return value


# ---------------------------------------------------------------- BambooHR

def build_bamboohr_url(config):
    slug = _label(config, "company_slug", "bamboohr")
    return f"https://{slug}.bamboohr.com/careers/list"


def parse_bamboohr(payload, *, company="", company_slug="", **_ctx):
    data = _payload(payload)
    jobs = []
    for item in (data or {}).get("result") or []:
        location = item.get("location") or {}
        place = _join(location.get("city"), location.get("state"),
                      location.get("country")) \
            if isinstance(location, dict) else location
        if item.get("isRemote") and place \
                and "remote" not in str(place).lower():
            place = _join("Remote", place)
        job_id = item.get("id")
        jobs.append(make_job(
            source="bamboohr", source_family="official",
            company=company or company_slug,
            title=item.get("jobOpeningName") or item.get("title") or "",
            location=place,
            workplace_type="remote" if item.get("isRemote") else None,
            department=item.get("departmentLabel"),
            employment_type=item.get("employmentStatusLabel"),
            description=item.get("description") or "",
            job_url=(f"https://{company_slug}.bamboohr.com/careers/"
                     f"{job_id}" if company_slug and job_id else ""),
            external_id=job_id,
            date_posted=item.get("datePosted"),
            date_source="date_posted",
            provenance={"company_slug": company_slug or None}))
    return jobs


# ------------------------------------------------------------------ JazzHR

def build_jazzhr_url(config):
    slug = _label(config, "company_slug", "jazzhr")
    return f"https://app.jazz.co/feeds/export/jobs/{quote(slug, safe='')}"


def parse_jazzhr(payload, *, company="", company_slug="", **_ctx):
    text = _payload(payload)
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    jobs = []
    for item in root.iter("job"):
        def field(tag):
            element = item.find(tag)
            return element.text.strip() \
                if element is not None and element.text else None
        place = _join(field("city"), field("state"), field("country"))
        jobs.append(make_job(
            source="jazzhr", source_family="official",
            company=company or company_slug,
            title=field("title") or "",
            location=place,
            department=field("department"),
            employment_type=field("type"),
            description=field("description") or "",
            job_url=field("url") or "",
            external_id=field("id"),
            provenance={"company_slug": company_slug or None}))
    return jobs


# -------------------------------------------------------------- Teamtailor

def build_teamtailor_url(config):
    slug = _label(config, "company_slug", "teamtailor")
    return f"https://{slug}.teamtailor.com/jobs.json"


def parse_teamtailor(payload, *, company="", company_slug="", **_ctx):
    data = _payload(payload)
    jobs = []
    for item in (data or {}).get("items") or []:
        posting = item.get("_jobposting") or {}
        if isinstance(posting, list):
            posting = posting[0] if posting else {}
        locations = posting.get("jobLocation") or {}
        if isinstance(locations, list):
            locations = locations[0] if locations else {}
        address = locations.get("address") or {}
        place = _join(address.get("addressLocality"),
                      address.get("addressRegion"),
                      address.get("addressCountry"))
        jobs.append(make_job(
            source="teamtailor", source_family="official",
            company=company or company_slug,
            title=item.get("title") or "",
            location=place,
            employment_type=posting.get("employmentType"),
            description=item.get("content_html")
            or item.get("content_text") or "",
            job_url=item.get("url") or item.get("external_url") or "",
            external_id=item.get("id"),
            date_posted=item.get("date_published"),
            date_source="date_published",
            provenance={"company_slug": company_slug or None}))
    return jobs


# ---------------------------------------------------------------- Pinpoint

def build_pinpoint_url(config):
    slug = _label(config, "company_slug", "pinpoint")
    return f"https://{slug}.pinpointhq.com/postings.json"


def parse_pinpoint(payload, *, company="", company_slug="", **_ctx):
    data = _payload(payload)
    rows = (data or {}).get("data") if isinstance(data, dict) else data
    jobs = []
    for item in rows or []:
        location = item.get("location") or {}
        place = _join(location.get("city"), location.get("province"),
                      location.get("country")) \
            if isinstance(location, dict) else location
        job = item.get("job") or {}
        department = _label_of(job.get("department")) \
            or _label_of(item.get("department"))
        description = " ".join(
            str(item.get(key) or "") for key in (
                "description", "responsibilities", "requirements"))
        jobs.append(make_job(
            source="pinpoint", source_family="official",
            company=company or company_slug,
            title=item.get("title") or "",
            location=place,
            workplace_type=normalise_workplace(
                item.get("workplace_type"), place),
            department=department,
            employment_type=item.get("employment_type"),
            description=description,
            job_url=item.get("url") or "",
            external_id=item.get("id"),
            provenance={"company_slug": company_slug or None}))
    return jobs


# ---------------------------------------------------------------- Rippling

def build_rippling_url(config, *, page=0, page_size=200):
    slug = _require(config, "board_slug", "rippling")
    if not _LABEL_RE.match(slug):
        raise ValueError("rippling board_slug must be one safe token")
    query = urlencode({"groupJobsByLocation": "true",
                       "page": int(page), "pageSize": int(page_size)})
    return (f"https://api.rippling.com/platform/api/ats/v2/board/"
            f"{quote(slug, safe='')}/jobs?{query}")


def parse_rippling(payload, *, company="", board_slug="", **_ctx):
    data = _payload(payload)
    rows = (data or {}).get("items") if isinstance(data, dict) else data
    jobs, seen = [], set()
    for item in rows or []:
        job_id = item.get("id") or item.get("uuid")
        if job_id and job_id in seen:
            continue
        seen.add(job_id)
        locations = item.get("locations") or item.get("workLocations") \
            or []
        places = [_label_of(place) for place in locations]
        place = "; ".join(str(p) for p in places if p) or _label_of(
            item.get("workLocation"))
        jobs.append(make_job(
            source="rippling", source_family="official",
            company=company or board_slug,
            title=item.get("name") or item.get("title") or "",
            location=place,
            department=_label_of(item.get("department")),
            employment_type=_label_of(item.get("employmentType")),
            description=item.get("description") or "",
            job_url=item.get("url") or (
                f"https://ats.rippling.com/{board_slug}/jobs/{job_id}"
                if board_slug and job_id else ""),
            external_id=job_id,
            date_posted=item.get("createdOn") or item.get("created_at"),
            date_source="created_on",
            provenance={"board_slug": board_slug or None}))
    return jobs


# ------------------------------------------------------------------- iCIMS

_ICIMS_LINK_RE = re.compile(
    r'href="(?P<path>/jobs/(?P<id>\d+)/[^"]*?/job[^"]*)"[^>]*>'
    r"(?P<body>.*?)</a>", re.IGNORECASE | re.DOTALL)


def build_icims_url(config, *, page=0):
    portal = _label(config, "portal", "icims")
    return (f"https://{portal}.icims.com/jobs/search"
            f"?ss=1&in_iframe=1&pr={int(page)}")


def parse_icims(payload, *, company="", portal="", **_ctx):
    """Parse the server-rendered public list (one page per sweep).

    Some portals answer a bot shell instead of the list. That parses
    to zero jobs and source health records the sweep; the caller must
    never treat zero here as proof every role closed.
    """
    text = _payload(payload)
    if not isinstance(text, str):
        return []
    jobs, seen = [], set()
    for match in _ICIMS_LINK_RE.finditer(text):
        job_id = match.group("id")
        if job_id in seen:
            continue
        seen.add(job_id)
        title = strip_html(match.group("body"))
        if not title:
            slug = match.group("path").split("/")[3]
            title = slug.replace("-", " ").strip().title()
        path = match.group("path").split("?")[0]
        jobs.append(make_job(
            source="icims", source_family="official",
            company=company or portal,
            title=title,
            job_url=f"https://{portal}.icims.com{path}"
            if portal else path,
            external_id=job_id,
            provenance={"portal": portal or None,
                        "surface": "server_rendered_list"}))
    return jobs


# ----------------------------------------------------------- SuccessFactors

def build_successfactors_url(config):
    host = _host(config, "host", "successfactors")
    return f"https://{host}/sitemal.xml"


def parse_successfactors(payload, *, company="", host="", **_ctx):
    text = _payload(payload)
    if not isinstance(text, str) or not text.strip():
        return []
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    jobs = []
    for item in root.iter("item"):
        fields = {}
        for child in item:
            tag = child.tag.rsplit("}", 1)[-1]
            fields[tag] = (child.text or "").strip()
        title = fields.get("title") or ""
        place = fields.get("location") or None
        if place and title.endswith(f"({place})"):
            title = title[:-(len(place) + 2)].strip()
        jobs.append(make_job(
            source="successfactors", source_family="official",
            company=company or fields.get("employer") or host,
            title=title,
            location=place,
            department=fields.get("job_function"),
            description=fields.get("description") or "",
            job_url=fields.get("link") or "",
            external_id=fields.get("id"),
            provenance={"host": host or None,
                        "employer": fields.get("employer")}))
    return jobs


# --------------------------------------------------------------- Oracle HCM

def build_oracle_hcm_url(config, *, limit=100, offset=0):
    host = _host(config, "host", "oracle_hcm")
    site = _require(config, "site_number", "oracle_hcm")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", site):
        raise ValueError("oracle_hcm site_number must be one safe token")
    finder = (f"findReqs;siteNumber={site},limit={int(limit)},"
              f"offset={int(offset)},sortBy=POSTING_DATES_DESC")
    query = ("onlyData=true"
             "&expand=requisitionList.secondaryLocations"
             f"&finder={quote(finder, safe=';=,')}")
    return (f"https://{host}/hcmRestApi/resources/latest/"
            f"recruitingCEJobRequisitions?{query}")


def parse_oracle_hcm(payload, *, company="", host="",
                     site_number="", **_ctx):
    data = _payload(payload)
    items = (data or {}).get("items") or []
    rows = items[0].get("requisitionList") if items else []
    jobs = []
    for item in rows or []:
        job_id = item.get("Id") or item.get("id")
        secondary = item.get("secondaryLocations") or []
        places = [item.get("PrimaryLocation")] + [
            _label_of(place.get("Name") if isinstance(place, dict)
                      else place) for place in secondary]
        place = "; ".join(str(p) for p in places if p) or None
        jobs.append(make_job(
            source="oracle_hcm", source_family="official",
            company=company or item.get("EmployerName") or host,
            title=item.get("Title") or "",
            location=place,
            department=item.get("Department") or item.get("Category"),
            employment_type=item.get("JobType") or item.get("WorkType"),
            description=item.get("ShortDescriptionStr")
            or item.get("ExternalDescriptionStr") or "",
            job_url=item.get("ExternalUrl") or (
                f"https://{host}/hcmUI/CandidateExperience/en/sites/"
                f"{site_number}/job/{job_id}"
                if host and site_number and job_id else ""),
            external_id=job_id,
            date_posted=item.get("PostedDate"),
            date_source="posted_date",
            provenance={"host": host or None,
                        "site_number": site_number or None}))
    return jobs


# --------------------------------------------------------------------- ADP

def build_adp_url(config, *, top=50, skip=0):
    cid = _require(config, "cid", "adp")
    cc_id = _require(config, "cc_id", "adp")
    lang = str((config or {}).get("lang") or "en_US").strip()
    query = urlencode({"cid": cid, "ccId": cc_id, "lang": lang,
                       "locale": lang, "$top": int(top),
                       "$skip": int(skip)})
    return ("https://workforcenow.adp.com/mascsr/default/careercenter/"
            f"public/events/staffing/v1/job-requisitions?{query}")


def parse_adp(payload, *, company="", cid="", cc_id="", lang="en_US",
              **_ctx):
    data = _payload(payload)
    jobs = []
    for item in (data or {}).get("jobRequisitions") or []:
        places = []
        for place in item.get("requisitionLocations") or []:
            if isinstance(place, dict):
                places.append(_label_of(place.get("nameCode"))
                              or place.get("shortName"))
            else:
                places.append(place)
        jobs.append(make_job(
            source="adp", source_family="official",
            company=company,
            title=item.get("requisitionTitle") or item.get("title") or "",
            location="; ".join(str(p) for p in places if p) or None,
            department=_label_of(item.get("organizationalUnits")),
            description=item.get("requisitionDescription") or "",
            job_url=(
                "https://workforcenow.adp.com/mascsr/default/mdf/"
                "recruitment/recruitment.html?"
                + urlencode({"cid": cid, "ccId": cc_id, "lang": lang,
                             "jobId": item.get("itemID") or ""})
                if cid and cc_id else ""),
            external_id=item.get("itemID"),
            date_posted=item.get("postingDate") or item.get("postDate"),
            date_source="posting_date",
            provenance={"cid": cid or None, "cc_id": cc_id or None}))
    return jobs


# ------------------------------------------------------------------ Phenom

def build_phenom_request(config, *, size=200):
    host = _host(config, "host", "phenom")
    body = {
        "lang": "en_global", "deviceType": "desktop",
        "country": "global", "pageName": "search-results",
        "ddoKey": "refineSearch", "sortBy": "", "subsearch": "",
        "from": 0, "jobs": True, "counts": True,
        "all_fields": ["category", "country", "state", "city",
                       "type", "level"],
        "size": int(size), "clearAll": False,
        "jdsource": "facets", "isSliderEnable": False,
        "pageId": "page20", "siteType": "external",
        "keywords": "", "global": True, "selected_fields": {},
        "locationData": {},
    }
    return f"https://{host}/widgets", body


def parse_phenom(payload, *, company="", host="", **_ctx):
    data = _payload(payload)
    rows = (((data or {}).get("refineSearch") or {}).get("data") or {}) \
        .get("jobs") or []
    jobs = []
    for item in rows:
        job_id = item.get("jobId") or item.get("id")
        jobs.append(make_job(
            source="phenom", source_family="official",
            company=company or host,
            title=item.get("title") or "",
            location=item.get("location") or _join(
                item.get("city"), item.get("state"),
                item.get("country")),
            department=item.get("category") or item.get("department"),
            employment_type=item.get("type"),
            description=item.get("descriptionTeaser")
            or item.get("description") or "",
            job_url=item.get("applyUrl") or (
                f"https://{host}/us/en/job/{job_id}"
                if host and job_id else ""),
            external_id=job_id,
            date_posted=item.get("postedDate") or item.get("dateCreated"),
            date_source="posted_date",
            provenance={"host": host or None,
                        "level": item.get("jobLevel")}))
    return jobs


# --------------------------------------------------------------- Eightfold

def build_eightfold_url(config, *, start=0, query=""):
    host = _host(config, "host", "eightfold")
    domain = _host(config, "domain", "eightfold")
    params = urlencode({"domain": domain, "query": query or "",
                        "location": "", "start": int(start)})
    return f"https://{host}/api/pcsx/search?{params}"


def parse_eightfold(payload, *, company="", host="", domain="",
                    **_ctx):
    data = _payload(payload)
    rows = ((data or {}).get("data") or {}).get("positions") \
        or (data or {}).get("positions") or []
    jobs = []
    for item in rows:
        locations = item.get("locations") \
            or item.get("standardizedLocations") or []
        place = "; ".join(str(p) for p in locations if p) or None
        path = item.get("positionUrl") or item.get("canonicalPositionUrl")
        if path and path.startswith("/") and host:
            path = f"https://{host}{path}"
        jobs.append(make_job(
            source="eightfold", source_family="official",
            company=company or domain or host,
            title=item.get("name") or item.get("title") or "",
            location=place,
            workplace_type=normalise_workplace(
                item.get("workLocationOption"), place),
            department=item.get("department"),
            employment_type=item.get("employmentType"),
            description=item.get("jobDescription")
            or item.get("job_description") or "",
            job_url=path or "",
            external_id=item.get("id") or item.get("displayJobId"),
            date_posted=item.get("postedTs") or item.get("t_create"),
            date_source="posted_ts",
            provenance={"host": host or None,
                        "domain": domain or None}))
    return jobs


# ---------------------------------------------------------------- dispatch

_BUILDERS = {
    "bamboohr": build_bamboohr_url,
    "jazzhr": build_jazzhr_url,
    "teamtailor": build_teamtailor_url,
    "pinpoint": build_pinpoint_url,
    "rippling": build_rippling_url,
    "icims": build_icims_url,
    "successfactors": build_successfactors_url,
    "oracle_hcm": build_oracle_hcm_url,
    "adp": build_adp_url,
    "phenom": lambda config: build_phenom_request(config)[0],
    "eightfold": build_eightfold_url,
}

_PARSERS = {
    "bamboohr": parse_bamboohr,
    "jazzhr": parse_jazzhr,
    "teamtailor": parse_teamtailor,
    "pinpoint": parse_pinpoint,
    "rippling": parse_rippling,
    "icims": parse_icims,
    "successfactors": parse_successfactors,
    "oracle_hcm": parse_oracle_hcm,
    "adp": parse_adp,
    "phenom": parse_phenom,
    "eightfold": parse_eightfold,
}

_CONTEXT_KEYS = {
    "bamboohr": ("company", "company_slug"),
    "jazzhr": ("company", "company_slug"),
    "teamtailor": ("company", "company_slug"),
    "pinpoint": ("company", "company_slug"),
    "rippling": ("company", "board_slug"),
    "icims": ("company", "portal"),
    "successfactors": ("company", "host"),
    "oracle_hcm": ("company", "host", "site_number"),
    "adp": ("company", "cid", "cc_id", "lang"),
    "phenom": ("company", "host"),
    "eightfold": ("company", "host", "domain"),
}

_TEXT_SOURCES = {"jazzhr", "icims", "successfactors"}


def _check(source_id):
    if source_id not in SELECTED_SOURCE_IDS:
        raise KeyError(
            f"unknown selected source {source_id!r}; "
            f"known: {SELECTED_SOURCE_IDS}")


def build_url(source_id, config):
    _check(source_id)
    return _BUILDERS[source_id](config)


def build_request(source_id, config):
    """``(url, body_or_None)``; Phenom search is a POST."""
    _check(source_id)
    if source_id == "phenom":
        return build_phenom_request(config)
    return _BUILDERS[source_id](config), None


def parse(source_id, payload, **context):
    _check(source_id)
    return _PARSERS[source_id](payload, **context)


def fetch(source_id, config, *, opener=None, user_agent=None):
    """Fetch one board and parse it. Live path; tests use a fake."""
    _check(source_id)
    url, body = build_request(source_id, config)
    context = {key: config[key] for key in _CONTEXT_KEYS[source_id]
               if config.get(key)}
    if source_id in _TEXT_SOURCES:
        payload = fetch_text(url, opener=opener,
                             user_agent=user_agent)
    else:
        payload = fetch_json(url, method="POST" if body else "GET",
                             body=body, opener=opener,
                             user_agent=user_agent)
    return parse(source_id, payload, **context)
