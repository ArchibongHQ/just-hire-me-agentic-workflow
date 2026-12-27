"""Automatic applications toggle and preset parameters (v0.4.6).

One Settings toggle, DEFAULT OFF. Nobody enables it for the user:
only the user's own action in Settings (or the user-only MCP tool)
turns it on, and turning it off is always allowed.

- OFF: the manual approval guard is unchanged. Automation approves
  nothing, tailors nothing unapproved, submits nothing unapproved.
- ON: a role that fits every preset parameter the user set (fit
  threshold, rings, eligibility, whitelist/blacklist, salary floor,
  country rules) is auto-tailored and applied without per-role
  approval. The preset is the approval, recorded when the user
  turned the toggle on. It is never inferred from behaviour.

What the toggle never waives, ON or OFF: the per-site hourly pace
(5 starts per hour per site; there is no daily application cap or
ceiling), the 16-item pre-submission
checklist, LinkedIn hunt-only, no duplicates, the CAPTCHA stop (a
handoff outcome, which discards the role), country-restricted
eligibility, and the discarded-role guard.

Every auto-approval carries an audit record with the parameter
match proof: each parameter, what the preset required, what the
role showed, and that it passed. An approval without that proof
does not exist.

Pure functions over plain dicts. No network, no state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .consent import checklist_verdict, is_linkedin_url
from .employer_limits import evaluate as _employer_limit_evaluate
from .employer_limits import parse_limits as _parse_employer_limits
from .handoff_discard import is_discarded
from .yc_exception import LABEL as YC_NO_DATE_LABEL
from .yc_exception import exception_for as _yc_exception_for
from .yc_exception import recorded_exception as _yc_recorded

SETTING_KEY = "automatic_applications"

RINGS = ("ring1", "ring2", "ring3", "unknown", "stale")
ELIGIBILITY_TAGS = (
    "home_country", "region", "nigeria", "emea_africa", "worldwide",
    "relocation_sponsorship", "country_restricted", "unclear",
)
# Eligibility tags an automatic application may use by default.
# unclear is a default: it means the posting shows no restriction
# evidence, not that a restriction exists. country_restricted is
# never a default and still hard-fails the checklist, so naming it
# changes nothing at send time.
DEFAULT_ELIGIBILITY = (
    "home_country", "region", "nigeria", "emea_africa", "worldwide",
    "relocation_sponsorship", "unclear",
)
# Unknown-date roles auto-apply too once the preset is on: the
# closed-posting check and the checklist still gate the send.
DEFAULT_RINGS = ("ring1", "ring2", "unknown")
DEFAULT_FIT_THRESHOLD = 60.0
HOST_CAP_PER_HOUR = 5


def _str_list(value, name):
    if value is None:
        return []
    if isinstance(value, str):
        value = [part for part in
                 (p.strip() for p in value.replace("\n", ",").split(","))
                 if part]
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{name} must be a list of strings")
    return [str(v).strip() for v in value if str(v).strip()]


@dataclass
class AutomaticApplications:
    """The preset. Disabled until the user turns it on."""

    enabled: bool = False
    fit_threshold: float = DEFAULT_FIT_THRESHOLD
    rings: tuple = DEFAULT_RINGS
    allowed_eligibility: tuple = DEFAULT_ELIGIBILITY
    excluded_eligibility: tuple = ()
    require_whitelist_match: bool = False
    whitelist: tuple = ()
    blacklist: tuple = ()
    salary_floor_amount: float | None = None
    salary_floor_currency: str = ""
    salary_floor_period: str = ""
    allowed_countries: tuple = ()
    blocked_countries: tuple = ()
    enabled_at: str | None = None
    enabled_by: str | None = None

    def __post_init__(self):
        self.enabled = self.enabled is True
        self.fit_threshold = float(self.fit_threshold)
        if not 0 <= self.fit_threshold <= 100:
            raise ValueError("fit_threshold must be between 0 and 100")
        self.rings = tuple(r.lower() for r in _str_list(self.rings, "rings"))
        bad = [r for r in self.rings if r not in RINGS]
        if bad:
            raise ValueError(f"unknown rings: {bad} (expected {RINGS})")
        if self.enabled and not self.rings:
            raise ValueError("automatic applications need at least one ring")
        self.allowed_eligibility = tuple(
            t.lower().replace("-", "_").replace(" ", "_")
            for t in _str_list(self.allowed_eligibility,
                               "allowed_eligibility"))
        bad = [t for t in self.allowed_eligibility
               if t not in ELIGIBILITY_TAGS]
        if bad:
            raise ValueError(f"unknown eligibility tags: {bad}")
        self.excluded_eligibility = tuple(
            t.lower().replace("-", "_").replace(" ", "_")
            for t in _str_list(self.excluded_eligibility,
                               "excluded_eligibility"))
        bad = [t for t in self.excluded_eligibility
               if t not in ELIGIBILITY_TAGS]
        if bad:
            raise ValueError(f"unknown excluded eligibility tags: {bad}")
        self.require_whitelist_match = self.require_whitelist_match is True
        self.whitelist = tuple(_str_list(self.whitelist, "whitelist"))
        self.blacklist = tuple(_str_list(self.blacklist, "blacklist"))
        if self.salary_floor_amount is not None:
            self.salary_floor_amount = float(self.salary_floor_amount)
            if self.salary_floor_amount < 0:
                raise ValueError("salary_floor_amount cannot be negative")
            if self.salary_floor_amount == 0:
                self.salary_floor_amount = None
        self.salary_floor_currency = str(
            self.salary_floor_currency or "").strip().upper()
        self.salary_floor_period = str(
            self.salary_floor_period or "").strip().lower()
        if self.salary_floor_amount is not None and (
                not self.salary_floor_currency
                or not self.salary_floor_period):
            raise ValueError(
                "a salary floor needs its currency and period, so it "
                "is never compared against the wrong money")
        self.allowed_countries = tuple(
            c for c in _str_list(self.allowed_countries, "allowed_countries"))
        self.blocked_countries = tuple(
            c for c in _str_list(self.blocked_countries, "blocked_countries"))

    @classmethod
    def from_dict(cls, data) -> "AutomaticApplications":
        """Build from stored settings. Missing data means OFF."""
        data = dict(data or {})
        # Legacy key: there is no daily application cap. A stored
        # daily_limit from an older version is dropped, never enforced.
        data.pop("daily_limit", None)
        aliases = {
            "fit_min": "fit_threshold", "min_fit": "fit_threshold",
            "eligibility": "allowed_eligibility",
            "salary_floor": "salary_floor_amount",
        }
        for old, new in aliases.items():
            if old in data and new not in data:
                data[new] = data.pop(old)
            else:
                data.pop(old, None)
        known = set(cls.__dataclass_fields__)
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(
                f"unknown automatic-applications settings: {unknown}")
        return cls(**data)

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "fit_threshold": self.fit_threshold,
            "rings": list(self.rings),
            "allowed_eligibility": list(self.allowed_eligibility),
            "excluded_eligibility": list(self.excluded_eligibility),
            "require_whitelist_match": self.require_whitelist_match,
            "whitelist": list(self.whitelist),
            "blacklist": list(self.blacklist),
            "salary_floor_amount": self.salary_floor_amount,
            "salary_floor_currency": self.salary_floor_currency,
            "salary_floor_period": self.salary_floor_period,
            "allowed_countries": list(self.allowed_countries),
            "blocked_countries": list(self.blocked_countries),
            "enabled_at": self.enabled_at,
            "enabled_by": self.enabled_by,
        }

    def turned_on(self, *, at=None) -> "AutomaticApplications":
        """Copy with the toggle ON. Callers gate this on the user."""
        data = self.to_dict()
        data["enabled"] = True
        data["enabled_at"] = at or datetime.now(timezone.utc).isoformat()
        data["enabled_by"] = "user"
        return AutomaticApplications.from_dict(data)

    def turned_off(self) -> "AutomaticApplications":
        data = self.to_dict()
        data["enabled"] = False
        data["enabled_at"] = None
        data["enabled_by"] = None
        return AutomaticApplications.from_dict(data)


def default_settings() -> dict:
    """What a fresh install ships: OFF, with editable preset values."""
    return AutomaticApplications().to_dict()


def _first(job, *keys):
    for key in keys:
        value = job.get(key)
        if value not in (None, ""):
            return value
    return None


def _keyword_hit(job, keywords, kind="blacklist"):
    """Exact-phrase match on word boundaries (v0.6.0).

    Whitelist counts in the title only. Blacklist counts in the
    title, then the description with negated mentions ignored, so
    "no gambling clients" never blacklists a legit role and "sales"
    never matches inside "wholesale".
    """
    title = str(_first(job, "title", "role") or "") + " " + \
        str(_first(job, "company") or "")
    description = str(_first(job, "job_description", "description")
                      or "")

    def matches(text, phrase):
        return list(re.finditer(
            r"(?<![a-z0-9])" + re.escape(phrase.lower()) +
            r"(?![a-z0-9])", text, re.I))

    for keyword in keywords or []:
        kw = str(keyword).strip()
        if kw and matches(title, kw):
            return kw
    if kind == "whitelist":
        return None
    negation = re.compile(
        r"\b(no|not|never|non|without)\b(\s+\w+){0,3}\s*$", re.I)
    for keyword in keywords or []:
        kw = str(keyword).strip()
        if not kw:
            continue
        for match in matches(description, kw):
            before = description[max(0, match.start() - 60):match.start()]
            after = description[match.end():match.end() + 6]
            if negation.search(before) or after.lower().startswith(
                    "-free"):
                continue
            return kw
    return None


@dataclass
class AutoApplyDecision:
    auto_approved: bool
    reasons: list = field(default_factory=list)
    parameter_match: list = field(default_factory=list)
    approval_basis: str = "none"

    def to_dict(self) -> dict:
        return {
            "auto_approved": self.auto_approved,
            "reasons": list(self.reasons),
            "parameter_match": list(self.parameter_match),
            "approval_basis": self.approval_basis,
        }


def evaluate_automatic_application(settings, job, *, checklist=None,
                                   submissions_today=0,
                                   host_starts_last_hour=0,
                                   duplicate=False,
                                   captcha_present=False,
                                   employer_limits=None,
                                   application_history=None,
                                   now=None):
    """Decide whether the preset auto-approves ``job`` right now.

    ``settings`` is an AutomaticApplications or its dict form.
    ``checklist``, when supplied, must pass all 16 items; callers
    that evaluate before tailoring omit it and the send path still
    runs the full checklist. Every parameter checked lands in
    ``parameter_match`` as proof, pass or fail.
    ``submissions_today`` is accepted for older callers and ignored:
    there is no daily application cap or ceiling.
    ``employer_limits`` is the user's per-employer limit config and
    ``application_history`` their application records. When a rule
    matches this employer and the open count or rejection pause
    blocks, the role is not auto-approved; it stays queued with
    the guard label in the proof. No config means no change.
    """
    preset = (settings if isinstance(settings, AutomaticApplications)
              else AutomaticApplications.from_dict(settings))
    job = dict(job or {})
    reasons = []
    proof = []

    def check(parameter, required, actual, passed, reason=None):
        proof.append({"parameter": parameter, "required": required,
                      "actual": actual, "passed": bool(passed)})
        if not passed and reason:
            reasons.append(reason)
        return bool(passed)

    check("toggle", "on", "on" if preset.enabled else "off",
          preset.enabled, "automatic_applications_off")

    if is_discarded(job):
        check("not_discarded", "active record", "discarded", False,
              "discarded_needs_handoff_never_resubmitted")

    fit = _first(job, "fit_score", "fit")
    try:
        fit_value = float(fit) if fit is not None else None
    except (TypeError, ValueError):
        fit_value = None
    check("fit_threshold", f">= {preset.fit_threshold:g}",
          fit_value,
          fit_value is not None and fit_value >= preset.fit_threshold,
          "fit_score_missing" if fit_value is None else
          f"fit_below_threshold:{fit_value:g}<{preset.fit_threshold:g}")

    ring = str(_first(job, "ring") or "unknown").lower()
    # The one named date exception: a Y Combinator role matching the
    # preferred title family with no posting date is not held for
    # the missing date, even when the preset rings exclude unknown.
    # The proof names the exception; every other check is unchanged.
    yc_exception = None
    if ring == "unknown" and ring not in preset.rings:
        yc_exception = _yc_recorded(job) or _yc_exception_for(
            job, profile=job.get("profile") or {},
            whitelist=preset.whitelist or None)
    check("rings", list(preset.rings),
          f"{ring} ({YC_NO_DATE_LABEL})" if yc_exception else ring,
          ring in preset.rings or bool(yc_exception),
          f"ring_not_in_preset:{ring}")

    eligibility = str(_first(job, "eligibility", "eligibility_tag")
                      or "").lower().replace("-", "_").replace(" ", "_")
    # unclear passes the auto gate by logic, not only by listing:
    # existing presets saved without unclear keep working, because
    # unclear is no evidence of a restriction. The user can still
    # exclude it explicitly through excluded_eligibility.
    # country_restricted never passes. The 16-item checklist still
    # gates every send, unclear included.
    eligibility_ok = (
        bool(eligibility)
        and eligibility != "country_restricted"
        and eligibility not in preset.excluded_eligibility
        and (eligibility in preset.allowed_eligibility
             or eligibility == "unclear"))
    check("eligibility",
          {"allowed": list(preset.allowed_eligibility),
           "excluded": list(preset.excluded_eligibility),
           "unclear_passes_unless_excluded": True},
          eligibility or None, eligibility_ok,
          "eligibility_missing" if not eligibility else
          f"eligibility_excluded:{eligibility}"
          if eligibility in preset.excluded_eligibility else
          f"eligibility_not_in_preset:{eligibility}")

    black_hit = _first(job, "blacklist_match", "blacklist_keyword") \
        or _keyword_hit(job, preset.blacklist)
    check("blacklist", "no match", black_hit, not black_hit,
          f"blacklisted:{black_hit}")

    white_hit = _first(job, "whitelist_match", "whitelist_keyword") \
        or _keyword_hit(job, preset.whitelist, kind="whitelist")
    if preset.require_whitelist_match:
        check("whitelist", "match required", white_hit, bool(white_hit),
              "whitelist_match_required")
    else:
        check("whitelist", "match not required", white_hit, True)

    if preset.salary_floor_amount is not None:
        posted_max = _first(job, "salary_max", "salary_min")
        currency = str(_first(job, "salary_currency") or "").upper()
        period = str(_first(job, "salary_period") or "").lower()
        if posted_max is None:
            # No posted range: the salary benchmark picking rule
            # answers, and the floor is checked there. Not a pass
            # invented from nothing; the proof says so.
            check("salary_floor",
                  f">= {preset.salary_floor_amount:g} "
                  f"{preset.salary_floor_currency}/"
                  f"{preset.salary_floor_period}",
                  "not posted; benchmark picking rule applies", True)
        elif currency != preset.salary_floor_currency or \
                period != preset.salary_floor_period:
            check("salary_floor",
                  f"{preset.salary_floor_currency}/"
                  f"{preset.salary_floor_period}",
                  f"{currency or 'unknown'}/{period or 'unknown'}",
                  False, "salary_floor_currency_or_period_mismatch")
        else:
            check("salary_floor",
                  f">= {preset.salary_floor_amount:g} "
                  f"{preset.salary_floor_currency}/"
                  f"{preset.salary_floor_period}",
                  float(posted_max),
                  float(posted_max) >= preset.salary_floor_amount,
                  "posted_salary_below_floor")

    country = str(_first(job, "country", "location_country") or "").strip()
    blocked_hit = next(
        (c for c in preset.blocked_countries
         if country and c.casefold() == country.casefold()), None)
    check("blocked_countries", list(preset.blocked_countries),
          country or None, not blocked_hit,
          f"country_blocked:{blocked_hit}")
    if preset.allowed_countries:
        allowed_hit = next(
            (c for c in preset.allowed_countries
             if country and c.casefold() == country.casefold()), None)
        check("allowed_countries", list(preset.allowed_countries),
              country or None, bool(allowed_hit),
              "country_not_in_preset" if country
              else "country_unknown_preset_requires_country")

    url = _first(job, "apply_url", "external_apply_url", "job_url", "url")
    check("linkedin_hunt_only", "external apply page", url,
          not is_linkedin_url(url), "linkedin_hunt_only")
    check("no_duplicate", "no duplicate application",
          bool(duplicate or job.get("duplicate")),
          not (duplicate or job.get("duplicate")),
          "duplicate_application")
    check("captcha", "no CAPTCHA", bool(captcha_present),
          not captcha_present, "captcha_stop_handoff_discard")
    check("host_cap", f"< {HOST_CAP_PER_HOUR} starts/hour/site",
          int(host_starts_last_hour),
          int(host_starts_last_hour) < HOST_CAP_PER_HOUR,
          "host_cap_reached")

    # Per-employer limits the user configured (open-application cap
    # in a rolling window, pause after a rejection). Invalid stored
    # config fails closed: a rule the user meant to set must never
    # silently stop applying.
    try:
        limit_rules = _parse_employer_limits(employer_limits)
    except ValueError as exc:
        limit_rules = None
        check("employer_application_limit", "valid employer limit config",
              str(exc), False,
              f"employer_limit_config_invalid:{exc}")
    if limit_rules:
        limit_decision = _employer_limit_evaluate(
            employer_limits, job, application_history or [], now=now)
        check("employer_application_limit",
              "under the configured employer limit",
              limit_decision.label or (
                  f"{limit_decision.open_count} open at "
                  f"{limit_decision.employer}"),
              limit_decision.allowed,
              "employer_limit_queued:" + limit_decision.label
              if not limit_decision.allowed else None)

    if checklist is not None:
        ok, checklist_reasons = checklist_verdict(checklist)
        if not ok:
            # The board checklist uses its own item names. Sixteen
            # items, every one passed, satisfies the same rule.
            items = checklist.get("items") if isinstance(
                checklist, dict) else checklist
            if isinstance(items, (list, tuple)) and len(items) == 16 \
                    and all(isinstance(i, dict) and i.get("passed") is True
                            for i in items):
                ok, checklist_reasons = True, []
        check("checklist_16", "all 16 passed",
              "all passed" if ok else checklist_reasons, ok)
        if not ok:
            reasons.extend(checklist_reasons)

    approved = not reasons
    return AutoApplyDecision(
        auto_approved=approved,
        reasons=reasons,
        parameter_match=proof,
        approval_basis="user_preset_automatic_applications"
        if approved else "none",
    )


def build_audit_record(decision, job, settings, *, at=None) -> dict:
    """Audit record for one auto-approval, with parameter proof.

    Refuses to build one for a decision that did not approve: the
    audit log must never show an approval that never happened.
    """
    if isinstance(decision, dict):
        approved = decision.get("auto_approved") is True
        proof = decision.get("parameter_match") or []
        basis = decision.get("approval_basis")
    else:
        approved = decision.auto_approved
        proof = decision.parameter_match
        basis = decision.approval_basis
    if not approved:
        raise ValueError(
            "no audit record for a refused automatic application")
    if not proof or not all(p.get("passed") for p in proof):
        raise ValueError(
            "auto-approval audit needs parameter match proof with "
            "every parameter passed")
    preset = (settings if isinstance(settings, AutomaticApplications)
              else AutomaticApplications.from_dict(settings))
    job = dict(job or {})
    return {
        "type": "automatic_application_approved",
        "job_id": job.get("id"),
        "title": job.get("title") or job.get("role"),
        "company": job.get("company"),
        "approval_basis": basis or "user_preset_automatic_applications",
        "decided_by": "user_preset",
        "preset": preset.to_dict(),
        "parameter_match": list(proof),
        "at": at or datetime.now(timezone.utc).isoformat(),
        "message": (
            f"Auto-approved job {job.get('id')} "
            f"({job.get('title') or job.get('role') or 'role'} at "
            f"{job.get('company') or 'company'}) under the user's "
            "automatic-applications preset. Parameter match proof "
            "recorded."),
    }
