"""Extra MCP tool handlers: pure functions over job/profile dicts.

Integrator wiring (do not edit this module into the server by copying):
import ``TOOL_DEFINITIONS`` for ``tools/list`` entries and call
``dispatch(name, args, context)`` from ``tools/call``, where ``context``
is a plain dict: {"jobs": [...], "packets": [...], "profile": {...}}.
Every handler is read-only: none approves, sends, or mutates state, so
none is user-only. Approval stays with the existing user-only tools.

Job dict fields read (all optional, aliases accepted): id, title/role,
company, description, location, work_mode, url/apply_url, source, ring,
status/workflow_stage, fit_score, posted_at/date_posted, discovered_at,
salary/pay fields, eligibility.
Profile dict fields read: skills, target_roles/titles, whitelist,
blacklist, home_country/country, locations, master_resume/resume_text,
min_fit/fit_threshold, comp_floor.
"""
from __future__ import annotations

import importlib
import re
from datetime import datetime, timezone

# ---------------------------------------------------------------- helpers

def _first(d, *keys, default=None):
    if not isinstance(d, dict):
        return default
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return default


def _text(job):
    parts = [_first(job, "title", "role", "job_title", default=""),
             _first(job, "company", "company_name", default=""),
             _first(job, "description", "jd", "body", default=""),
             _first(job, "location", default="")]
    return " ".join(str(p) for p in parts)


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [s.strip() for s in re.split(r"[,;\n]", str(value)) if s.strip()]


def _parse_dt(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _age_days(job, now=None):
    posted = _parse_dt(_first(job, "posted_at", "date_posted", "published_at"))
    if posted is None:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - posted).total_seconds() / 86400.0)


def _contains(haystack, needle):
    return re.search(r"(?<![a-z0-9])" + re.escape(needle.lower()) +
                     r"(?![a-z0-9])", haystack.lower()) is not None


def stage_of(job):
    if str(job.get("status") or "") == "discarded" or \
            job.get("discarded_at"):
        return "discarded"
    stage = str(job.get("workflow_stage") or "")
    if stage:
        return stage
    status = str(job.get("status") or "pending")
    if status == "pending":
        return ("manual_browse" if job.get("ring") in ("ring3", "unknown")
                else "awaiting_approval")
    return status


# ---------------------------------------------------------------- scoring

def score_job_fit(job, profile=None, now=None):
    """Explainable fit score 0-100 with a per-factor breakdown.

    Bands: strong >= 70, stretch >= 50, manual_review >= 35, else skip.
    A blacklist hit or a country restriction the profile cannot meet caps
    the score and forces skip/manual_review; the reason is always stated.
    Nothing here approves a role; it only informs the user's decision.
    """
    profile = profile or {}
    job = job or {}
    text = _text(job)
    title = str(_first(job, "title", "role", "job_title", default=""))
    factors = []

    def add(name, points, maximum, detail):
        factors.append({"factor": name, "points": round(points, 1),
                        "max": maximum, "detail": detail})
        return points

    score = 0.0
    # Skills overlap (35): profile skills, else master-resume evidence.
    skills = _as_list(profile.get("skills"))
    if skills:
        hit = [s for s in skills if _contains(text, s)]
        score += add("skills_overlap", 35.0 * len(hit) / len(skills), 35,
                     f"{len(hit)}/{len(skills)} profile skills in posting: "
                     + (", ".join(hit[:8]) or "none"))
    else:
        master = str(_first(profile, "master_resume", "resume_text",
                             default="") or "")
        words = {w for w in re.findall(r"[a-z][a-z0-9+#.-]{2,}",
                                       master.lower())}
        jd_words = {w for w in re.findall(r"[a-z][a-z0-9+#.-]{2,}",
                                          text.lower())}
        overlap = len(words & jd_words)
        pts = min(35.0, overlap * 1.5) if master else 0.0
        score += add("skills_overlap", pts, 35,
                     f"{overlap} shared terms with master resume"
                     if master else "no skills or master resume in profile")
    # Target role match (25).
    targets = _as_list(_first(profile, "target_roles", "titles",
                               "target_titles", default=[]))
    if targets:
        # Title only: a sales role mentioning product managers in
        # the description is not a target match. Variants count.
        try:
            from scoring.filters import title_matches_target
            hit = [t for t in targets if title_matches_target(title, t)]
        except Exception:
            hit = [t for t in targets if _contains(title, t)]
        score += add("target_role", 25.0 if hit else 0.0, 25,
                     "matches target: " + ", ".join(hit) if hit
                     else "no target role match")
    else:
        score += add("target_role", 12.5, 25, "no target roles configured")
    # Whitelist (15).
    white = _as_list(profile.get("whitelist"))
    if white:
        hit = [w for w in white if _contains(title, w)]
        score += add("whitelist", 15.0 if hit else 0.0, 15,
                     "whitelist hit: " + ", ".join(hit) if hit
                     else "no whitelist hit")
    else:
        score += add("whitelist", 7.5, 15, "no whitelist configured")
    # Location / eligibility (15).
    eligibility = str(job.get("eligibility") or "unclear")
    home = str(_first(profile, "home_country", "country", default="") or "")
    locations = _as_list(profile.get("locations"))
    loc = str(job.get("location") or "")
    if eligibility in ("worldwide", "home_country", "region",
                       "relocation_sponsorship"):
        pts, detail = 15.0, f"eligibility: {eligibility}"
    elif home and _contains(loc, home):
        pts, detail = 15.0, "location matches home country"
    elif locations and any(_contains(loc, place) for place in locations):
        pts, detail = 15.0, "location matches profile locations"
    elif eligibility == "country_restricted":
        pts, detail = 0.0, "country-restricted and no profile match"
    else:
        pts, detail = 7.5, "eligibility unclear"
    score += add("location_eligibility", pts, 15, detail)
    # Freshness (10).
    age = _age_days(job, now)
    if age is None:
        score += add("freshness", 3.0, 10, "posting date unknown")
    elif age <= 1:
        score += add("freshness", 10.0, 10, f"posted {age:.1f} days ago")
    elif age <= 7:
        score += add("freshness", 7.0, 10, f"posted {age:.1f} days ago")
    elif age <= 30:
        score += add("freshness", 3.0, 10, f"posted {age:.1f} days ago")
    else:
        score += add("freshness", 0.0, 10, f"stale: {age:.0f} days old")

    caps = []
    try:
        from scoring.filters import eligibility_evidence, keyword_match
        _black_hit = keyword_match(
            title, str(_first(job, "description", "job_description",
                              default="") or ""),
            _as_list(profile.get("blacklist")), kind="blacklist")
        black = [_black_hit] if _black_hit else []
        _evidence = eligibility_evidence(
            text, home_country=home,
            regions=_as_list(profile.get("regions")),
            location=loc)
    except Exception:
        black = [b for b in _as_list(profile.get("blacklist"))
                 if _contains(title, b)]
        _evidence = {"tag": eligibility, "restricted_evidence": []}
    if black:
        caps.append({"cap": 0, "reason": "blacklist hit: " + ", ".join(black)})
    if _evidence.get("tag") == "country_restricted" and \
            _evidence.get("restricted_evidence"):
        caps.append({"cap": 34,
                     "reason": "explicit restriction evidence: " +
                     "; ".join(_evidence["restricted_evidence"])})
    elif eligibility == "country_restricted":
        # Stored tag with no restriction evidence in the text:
        # unclear, never a hard cap on its own.
        factors.append({"factor": "eligibility_evidence", "points": 0,
                        "max": 0,
                        "detail": "stored country_restricted tag has "
                        "no restriction evidence; treated as unclear"})
    if age is not None and age > 30:
        caps.append({"cap": 34, "reason": "posting over 30 days old"})
    for cap in caps:
        score = min(score, float(cap["cap"]))

    score = round(max(0.0, min(100.0, score)), 1)
    band = ("strong" if score >= 70 else "stretch" if score >= 50
            else "manual_review" if score >= 35 else "skip")
    min_fit = _first(profile, "min_fit", "fit_threshold")
    return {
        "job_id": job.get("id"), "fit_score": score, "band": band,
        "factors": factors, "caps_applied": caps,
        "meets_min_fit": (None if min_fit is None
                          else score >= float(min_fit)),
        "note": "Advisory only. Approval is the user's decision.",
    }


# ------------------------------------------------------------- lead quality

_SCAM_PHRASES = ("wire transfer", "gift card", "pay a fee", "training fee",
                 "send money", "crypto payment", "bank details to start",
                 "no interview", "earn from home fast", "whatsapp only")
_RED_FLAGS = ("rockstar", "ninja", "wear many hats", "fast-paced startup"
              " family", "unpaid trial", "equity only", "commission only")


def evaluate_lead_quality(job, profile=None, now=None):
    """Deterministic lead-quality / ghost-risk check, 0-100 (100 = clean).

    Verdict: good >= 75, review >= 50, poor < 50. Every deduction is
    listed so the user can see why; ambiguity stays reviewable.
    """
    job = job or {}
    text = _text(job)
    desc = str(_first(job, "description", "jd", "body", default="") or "")
    issues = []
    score = 100.0

    def deduct(points, code, detail):
        nonlocal score
        score -= points
        issues.append({"code": code, "points": -points, "detail": detail})

    if not _first(job, "company", "company_name"):
        deduct(25, "missing_company", "no company named")
    if not _first(job, "title", "role", "job_title"):
        deduct(20, "missing_title", "no role title")
    if not _first(job, "url", "apply_url", "canonical_url", "link"):
        deduct(15, "missing_url", "no posting/apply URL to verify")
    if len(desc.strip()) < 200:
        deduct(20, "thin_content",
               f"description is {len(desc.strip())} chars (< 200)")
    elif len(desc.strip()) < 600:
        deduct(8, "short_content",
               f"description is {len(desc.strip())} chars (< 600)")
    age = _age_days(job, now)
    if age is None:
        deduct(10, "unknown_age", "no posting date; true age unverified")
    elif age > 30:
        deduct(25, "stale", f"posted {age:.0f} days ago (> 30)")
    elif age > 14:
        deduct(10, "ageing", f"posted {age:.0f} days ago (> 14)")
    if not _first(job, "salary", "pay", "compensation", "salary_min",
                  "salary_text"):
        deduct(5, "no_pay_stated", "no pay range stated")
    low = text.lower()
    for phrase in _SCAM_PHRASES:
        if phrase in low:
            deduct(30, "scam_signal", f"contains '{phrase}'")
    for phrase in _RED_FLAGS:
        if phrase in low:
            deduct(5, "red_flag", f"contains '{phrase.strip()}'")
    if job.get("duplicate_of") or job.get("is_duplicate"):
        deduct(20, "duplicate", "marked as a duplicate of another lead")
    if job.get("url_status") in ("dead", "404", "gone"):
        deduct(40, "dead_url", "posting URL reported dead")
    score = round(max(0.0, score), 1)
    verdict = "good" if score >= 75 else "review" if score >= 50 else "poor"
    return {"job_id": job.get("id"), "quality_score": score,
            "ghost_risk": round(100.0 - score, 1), "verdict": verdict,
            "issues": issues,
            "note": "Deterministic screen only; verify before applying."}


# -------------------------------------------------------------- lead intel

_SALARY_RE = re.compile(
    r"(?P<cur>USD|EUR|GBP|NGN|KES|ZAR|GHS|INR|CAD|AUD|[$€£])\s?"
    r"(?P<lo>\d{2,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?\s?k|\d{4,})"
    r"(?:\s*(?:-|\u2013|to)\s*(?:USD|EUR|GBP|NGN|KES|ZAR|GHS|INR|CAD|AUD|[$€£])?"
    r"\s?(?P<hi>\d{2,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?\s?k|\d{4,}))?"
    r"(?:\s*(?:per|/)\s*(?P<per>year|annum|month|hour|hr|yr|mo))?",
    re.IGNORECASE)
_CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP"}


def _amount(raw):
    raw = raw.strip().lower().replace(",", "")
    if raw.endswith("k"):
        return float(raw[:-1].strip()) * 1000
    return float(raw)


def extract_lead_intel(job, profile=None):
    """Pull structured facts out of a posting. Missing facts stay None;
    nothing is inferred beyond what the text states."""
    job = job or {}
    profile = profile or {}
    desc = str(_first(job, "description", "jd", "body", default="") or "")
    text = _text(job)
    low = text.lower()

    salary = None
    m = _SALARY_RE.search(desc) or _SALARY_RE.search(text)
    if m:
        cur = m.group("cur").upper()
        salary = {"currency": _CURRENCY.get(cur, cur),
                  "min": _amount(m.group("lo")),
                  "max": _amount(m.group("hi")) if m.group("hi") else None,
                  "per": (m.group("per") or "year").lower(),
                  "raw": m.group(0).strip()}
    work_mode = str(job.get("work_mode") or "").lower() or None
    if not work_mode:
        for mode, needles in (("remote", ("fully remote", "remote-first",
                                          "work from anywhere")),
                              ("hybrid", ("hybrid",)),
                              ("onsite", ("on-site", "onsite", "in office",
                                          "in-office"))):
            if any(n in low for n in needles):
                work_mode = mode
                break
    deadline = None
    dm = re.search(r"(?:deadline|apply by|closes?(?: on)?)[:\s]+"
                   r"(\d{4}-\d{2}-\d{2}|\d{1,2}\s+\w+\s+\d{4}|"
                   r"\w+\s+\d{1,2},?\s+\d{4})", desc, re.IGNORECASE)
    if dm:
        deadline = dm.group(1)
    requirements = []
    for line in desc.splitlines():
        line = line.strip(" -*•\t")
        if 15 <= len(line) <= 220 and re.search(
                r"\b(experience|knowledge|skills?|ability|familiar|"
                r"proficient|degree|years?)\b", line, re.IGNORECASE):
            requirements.append(line)
        if len(requirements) >= 12:
            break
    skills = [s for s in _as_list(profile.get("skills"))
              if _contains(text, s)]
    return {
        "job_id": job.get("id"),
        "title": _first(job, "title", "role", "job_title"),
        "company": _first(job, "company", "company_name"),
        "location": job.get("location"),
        "work_mode": work_mode,
        "salary": salary,
        "deadline": deadline,
        "sponsorship_mentioned": bool(re.search(
            r"visa sponsorship|sponsor.{0,20}visa|relocation support", low)),
        "no_sponsorship_stated": bool(re.search(
            r"no (?:visa )?sponsorship|unable to sponsor|"
            r"must (?:already )?be (?:eligible|authorized|authorised)", low)),
        "profile_skills_mentioned": skills,
        "requirements": requirements,
        "contact_emails": sorted(set(re.findall(
            r"[\w.+-]+@[\w-]+\.[\w.]+", desc))),
        "apply_url": _first(job, "apply_url", "url", "canonical_url"),
        "source": job.get("source"),
        "ring": job.get("ring"),
    }


# ------------------------------------------------------- approvals / tracker

def get_pending_approvals(jobs, packets=None, limit=50):
    """Roles awaiting the user's approval plus packets awaiting review."""
    jobs = jobs or []
    packets = packets or []
    roles = [{"job_id": j.get("id"),
              "title": _first(j, "title", "role", "job_title"),
              "company": _first(j, "company", "company_name"),
              "ring": j.get("ring"), "fit_score": j.get("fit_score"),
              "stage": stage_of(j)}
             for j in jobs if stage_of(j) in ("awaiting_approval",
                                              "manual_browse")]
    roles.sort(key=lambda r: (r["fit_score"] is None,
                              -(r["fit_score"] or 0)))
    discarded_ids = {str(j.get("id")) for j in jobs
                     if stage_of(j) == "discarded"}
    review = [{"packet_id": p.get("id"), "job_id": p.get("job_id"),
               "status": p.get("status")}
              for p in packets
              if str(p.get("status") or "") in ("awaiting_review",
                                                "pending_review",
                                                "ready_to_submit")
              and str(p.get("job_id")) not in discarded_ids]
    return {"roles_awaiting_approval": roles[:limit],
            "packets_awaiting_review": review[:limit],
            "counts": {"roles": len(roles), "packets": len(review)},
            "note": "Read-only. Only the user, or the user's "
                    "automatic-applications preset, approves."}


_RESPONSE_STAGES = ("responded", "interview", "offer", "rejected",
                    "assessment")


_DISPLAY_STATUS = {
    "applied": "sent", "awaiting_response": "sent",
    "responded": "sent", "screening": "phone call",
    "interview": "interview", "take_home": "interview",
    "assessment": "interview", "final_interview": "interview",
    "final": "interview", "offer": "offer", "accepted": "offer",
    "rejected": "rejection", "withdrawn": "withdrawn",
    "skipped": "skipped", "filtered": "filtered",
    "discarded": "discarded", "needs_handoff": "discarded",
    "ghosted_presumed_closed": "presumed closed",
}


def get_tracker_summary(jobs, now=None):
    """Funnel counts and response rate over tracker rows (job dicts).

    Also counts the tracker status pills (rejection, sent, phone
    call, pending, interview, offer) and how many rows carry a latest
    word or a SHADE note. Read-only.
    """
    jobs = jobs or []
    by_stage, by_ring, by_source, by_display_status = {}, {}, {}, {}
    with_latest_word = with_shade = 0
    applied = responses = 0
    fits = []
    for job in jobs:
        stage = stage_of(job)
        by_stage[stage] = by_stage.get(stage, 0) + 1
        ring = str(job.get("ring") or "unknown")
        by_ring[ring] = by_ring.get(ring, 0) + 1
        source = str(job.get("source") or "unknown")
        by_source[source] = by_source.get(source, 0) + 1
        if stage in ("applied",) + _RESPONSE_STAGES or job.get("applied_at"):
            applied += 1
        if stage in _RESPONSE_STAGES or job.get("responded_at"):
            responses += 1
        pill = _DISPLAY_STATUS.get(stage, "pending")
        by_display_status[pill] = by_display_status.get(pill, 0) + 1
        if job.get("latest_word"):
            with_latest_word += 1
        if job.get("shade"):
            with_shade += 1
        if isinstance(job.get("fit_score"), (int, float)):
            fits.append(float(job["fit_score"]))
    return {
        "total": len(jobs), "by_stage": by_stage, "by_ring": by_ring,
        "by_display_status": by_display_status,
        "with_latest_word": with_latest_word, "with_shade": with_shade,
        "by_source": by_source, "applied": applied, "responses": responses,
        "response_rate": (round(responses / applied, 3) if applied else None),
        "fit": {"count": len(fits),
                "average": round(sum(fits) / len(fits), 1) if fits else None,
                "max": max(fits) if fits else None},
    }


# ---------------------------------------------------------------- ats_fetch

#: Public, unauthenticated board endpoints (board token is user-supplied).
ATS_ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
    "lever": "https://api.lever.co/v0/postings/{board}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{board}",
    "smartrecruiters":
        "https://api.smartrecruiters.com/v1/companies/{board}/postings",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{board}",
    "recruitee": "https://{board}.recruitee.com/api/offers/",
    "personio": "https://{board}.jobs.personio.com/xml",
    "breezy": "https://{board}.breezy.hr/json",
}
_PARSER_MODULES = ("discovery", "jaw_discovery", "discovery.ats",
                   "discovery.parsers", "ats_parsers")


def _find_parser(provider):
    """Return a discovery-batch parser callable if one is importable."""
    for mod_name in _PARSER_MODULES:
        try:
            mod = importlib.import_module(mod_name)
        except Exception:
            continue
        for attr in (f"parse_{provider}", f"parse_{provider}_jobs",
                     "parse_ats", "parse"):
            fn = getattr(mod, attr, None)
            if callable(fn):
                return fn
    return None


def _generic_parse(provider, payload):
    """Minimal normalisation of common public-board JSON shapes."""
    rows = []
    if isinstance(payload, dict):
        rows = (payload.get("jobs") or payload.get("postings")
                or payload.get("content") or payload.get("offers") or [])
    elif isinstance(payload, list):
        rows = payload
    jobs = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        loc = row.get("location")
        jobs.append({
            "title": _first(row, "title", "name", "text"),
            "company": _first(row, "company", "company_name"),
            "location": loc.get("name") if isinstance(loc, dict) else loc,
            "url": _first(row, "absolute_url", "hostedUrl", "applyUrl",
                          "url", "shortlink"),
            "posted_at": _first(row, "updated_at", "createdAt",
                                "published_at", "releasedDate"),
            "description": _first(row, "content", "description",
                                  "descriptionPlain", default=""),
            "source": f"ats:{provider}",
            "external_id": row.get("id"),
        })
    return jobs


def ats_fetch(provider, board=None, payload=None, fetcher=None,
              allow_network=False):
    """Fetch/parse one employer's public ATS board.

    Honest by construction: with no payload, no injected ``fetcher`` and
    ``allow_network=False`` (the default) it makes no network call and
    returns status ``unavailable`` with the endpoint it would use.
    ``fetcher(url) -> payload`` is injected by the integrator/tests.
    A discovery parser, when importable, is preferred over the generic
    normaliser. LinkedIn/Indeed are never ATS sources here.
    """
    provider = str(provider or "").strip().lower()
    if provider not in ATS_ENDPOINTS:
        return {"status": "unsupported", "provider": provider, "jobs": [],
                "reason": "supported providers: "
                          + ", ".join(sorted(ATS_ENDPOINTS))}
    url = (ATS_ENDPOINTS[provider].format(board=board)
           if board else None)
    if payload is None and fetcher is not None and url:
        payload = fetcher(url)
    if payload is None and allow_network and url:
        import json as _json
        import urllib.request
        req = urllib.request.Request(
            url, headers={"User-Agent": "job-application-workflow/1.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            raw = resp.read().decode("utf-8", "replace")
        try:
            payload = _json.loads(raw)
        except ValueError:
            payload = raw
    if payload is None:
        return {"status": "unavailable", "provider": provider, "jobs": [],
                "endpoint": url,
                "reason": "no payload supplied and network fetch not "
                          "enabled; pass payload, a fetcher, or "
                          "allow_network=True with a board token"}
    parser = _find_parser(provider)
    if parser is not None:
        try:
            jobs = parser(payload)
            return {"status": "ok", "provider": provider, "jobs": jobs,
                    "parser": f"{parser.__module__}.{parser.__name__}",
                    "count": len(jobs)}
        except Exception as exc:  # fall through to generic, stated plainly
            note = f"discovery parser failed ({exc}); generic parser used"
        else:
            note = ""
    else:
        note = "no discovery parser importable; generic parser used"
    jobs = _generic_parse(provider, payload)
    return {"status": "ok", "provider": provider, "jobs": jobs,
            "parser": "generic", "count": len(jobs), "note": note}


# ------------------------------------------------------------- MCP registry

_OBJ = {"type": "object"}
TOOL_DEFINITIONS = [
    {"name": "score_job_fit",
     "description": "Explainable 0-100 fit score and band for one job "
                    "against the profile. Read-only; never approves.",
     "inputSchema": {"type": "object",
                     "properties": {"job": _OBJ, "job_id": {"type": "integer"},
                                    "profile": _OBJ}}},
    {"name": "evaluate_lead_quality",
     "description": "Deterministic lead-quality / ghost-risk screen with "
                    "every deduction listed. Read-only.",
     "inputSchema": {"type": "object",
                     "properties": {"job": _OBJ,
                                    "job_id": {"type": "integer"}}}},
    {"name": "extract_lead_intel",
     "description": "Structured facts (pay, work mode, deadline, "
                    "requirements, sponsorship) from one posting.",
     "inputSchema": {"type": "object",
                     "properties": {"job": _OBJ,
                                    "job_id": {"type": "integer"}}}},
    {"name": "get_pending_approvals",
     "description": "Roles awaiting user approval and packets awaiting "
                    "review. Read-only.",
     "inputSchema": {"type": "object",
                     "properties": {"limit": {"type": "integer"}}}},
    {"name": "get_tracker_summary",
     "description": "Funnel counts, response rate and fit summary.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "ats_fetch",
     "description": "Parse one employer's public ATS board "
                    "(greenhouse/lever/ashby/smartrecruiters/workable/"
                    "recruitee/personio/breezy). No network call unless "
                    "the integrator enables it.",
     "inputSchema": {"type": "object",
                     "properties": {"provider": {"type": "string"},
                                    "board": {"type": "string"},
                                    "payload": {}},
                     "required": ["provider"]}},
]


def _resolve_job(args, context):
    if isinstance(args.get("job"), dict):
        return args["job"]
    job_id = args.get("job_id")
    for job in context.get("jobs") or []:
        if job.get("id") == job_id:
            return job
    raise ValueError("pass a job dict or a job_id present in context")


def dispatch(name, args=None, context=None):
    """Route one extra-tool call. ``context`` carries jobs/packets/profile."""
    args = args or {}
    context = context or {}
    profile = args.get("profile") or context.get("profile") or {}
    if name == "score_job_fit":
        return score_job_fit(_resolve_job(args, context), profile)
    if name == "evaluate_lead_quality":
        return evaluate_lead_quality(_resolve_job(args, context), profile)
    if name == "extract_lead_intel":
        return extract_lead_intel(_resolve_job(args, context), profile)
    if name == "get_pending_approvals":
        return get_pending_approvals(context.get("jobs") or [],
                                     context.get("packets") or [],
                                     int(args.get("limit") or 50))
    if name == "get_tracker_summary":
        return get_tracker_summary(context.get("jobs") or [])
    if name == "ats_fetch":
        return ats_fetch(args.get("provider"), board=args.get("board"),
                         payload=args.get("payload"),
                         fetcher=context.get("ats_fetcher"),
                         allow_network=bool(context.get("allow_network")))
    raise ValueError(f"unknown extra tool: {name}")
