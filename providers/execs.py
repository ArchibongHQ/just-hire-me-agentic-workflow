"""Exec finder: who owns this hire, and how sure are we?

Given a company, a role, and a candidate people list (from any
people provider), select the two people who own the hire:

1. the **hiring manager** of the team the role sits in, and
2. their **VP / C-level boss** -- or the **founder** at a small
   company, where the founder is the boss.

Every selection carries an ``ownership_confidence`` (0-1) with
plain-language reasons, so the referral lane can show its working
instead of asserting. Recruiters, staffing-agency staff, and
duplicates are skipped. A do-not-contact list is a hard block:
flagged people are excluded from selection, their exec card shows
``outreach_allowed=False`` with the address withheld, and the email
waterfall refuses to spend provider credits on them.

Verified-email waterfall, cheapest adequate tier first:

    firecrawl enrich -> hunter -> apollo

Each step is a callable or an adapter with ``verified_email``.
Not-connected tiers are skipped and recorded (with their connect
link), unverified results are rejected under ``verified_only`` and
the waterfall moves on, and a guessed-pattern address is never
presented as verified -- a provider claiming ``email_verified``
alongside a guessed/pattern/unverified status is downgraded.

Pure logic, standard library only; no network in this module.
"""

from __future__ import annotations

import inspect
import re
from dataclasses import dataclass

try:  # Sibling-owned foundation; fall back to a local mirror.
    from .base import ExecPerson, NotConnected  # type: ignore
except Exception:  # pragma: no cover - exercised until base lands
    @dataclass
    class ExecPerson:  # type: ignore[no-redef]
        name: str = ""
        title: str = ""
        company: str = ""
        linkedin_url: str | None = None
        email: str | None = None
        email_verified: bool = False
        ownership_confidence: float = 0.0
        role_kind: str = "other"
        do_not_contact: bool = False
        provider: str = ""
        tier: str = ""

    class NotConnected(RuntimeError):  # type: ignore[no-redef]
        """Provider has no user key; carries the connect link."""

        def __init__(self, provider, connect_url, unlocks="", env_var=""):
            self.provider = provider
            self.connect_url = connect_url
            self.unlocks = unlocks
            self.env_var = env_var
            super().__init__(
                f"{provider} is not connected. Connect at "
                f"{connect_url}"
                + (f" and set {env_var}." if env_var else ".")
                + (f" Unlocks: {unlocks}" if unlocks else ""))


ROLE_HIRING_MANAGER = "hiring_manager"
ROLE_VP_C_LEVEL = "vp_clevel"  # providers.base RoleKind spelling
ROLE_FOUNDER = "founder"
ROLE_RECRUITER = "recruiter"
ROLE_OTHER = "other"

# At or below this headcount a founder counts as the boss slot.
SMALL_COMPANY_MAX = 50

# Function keywords: role title -> the team that owns it. A candidate
# whose title names the same function is likelier to own the hire.
FUNCTIONS = {
    "product": ("product",),
    "engineering": ("engineer", "engineering", "software",
                    "developer", "technical", "technology", "cto"),
    "data": ("data", "analytics", "machine learning", "ml", "ai"),
    "design": ("design", "ux", "ui", "creative"),
    "marketing": ("marketing", "growth", "brand", "content",
                  "communications"),
    "sales": ("sales", "revenue", "account executive",
              "business development"),
    "operations": ("operations", "ops", "supply", "logistics"),
    "finance": ("finance", "accounting", "fp&a", "controller"),
    "people": ("people", "human resources", "hr", "talent"),
    "support": ("support", "customer success", "customer experience",
                "cx"),
    "legal": ("legal", "counsel", "compliance"),
}

RECRUITER_MARKERS = (
    "recruit", "talent acquisition", "staffing", "headhunt",
    "executive search", "sourcer", "resourcing",
)
STAFFING_COMPANY_MARKERS = (
    "staffing", "recruitment", "recruiting", "headhunting",
    "executive search", "talent agency", "personnel",
)
FOUNDER_MARKERS = ("founder", "co-founder", "cofounder", "owner",
                   "principal")
C_LEVEL_MARKERS = ("chief", "ceo", "cto", "cpo", "coo", "cfo",
                   "cmo", "cro", "president")
VP_MARKERS = ("vice president", "vp ", "vp,", "svp", "evp",
              "head of")
DIRECTOR_MARKERS = ("director",)
MANAGER_MARKERS = ("manager", "lead", "principal", "supervisor")

# Statuses that mean "this address was derived, not verified".
GUESSED_STATUSES = frozenset({
    "guessed", "pattern", "pattern_guessed", "inferred",
    "unverified", "unknown", "accept_all", "risky", "invalid",
    "disposable", "webmail", "unavailable", "locked",
})


def _get(person, key, default=None):
    if isinstance(person, dict):
        return person.get(key, default)
    return getattr(person, key, default)


def make_person(**kwargs):
    params = inspect.signature(ExecPerson).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        return ExecPerson(**kwargs)
    return ExecPerson(**{k: v for k, v in kwargs.items()
                         if k in params})


def coerce_person(person, **overrides):
    """Normalise a dict/ExecPerson into an ExecPerson copy."""
    values = {
        "name": str(_get(person, "name", "") or "").strip(),
        "title": str(_get(person, "title", "") or "").strip(),
        "company": str(_get(person, "company", "") or "").strip(),
        "linkedin_url": _get(person, "linkedin_url") or None,
        "email": (_get(person, "email") or None),
        "email_verified": bool(_get(person, "email_verified", False)),
        "ownership_confidence": float(
            _get(person, "ownership_confidence", 0.0) or 0.0),
        "role_kind": str(_get(person, "role_kind", ROLE_OTHER)
                         or ROLE_OTHER),
        "do_not_contact": bool(_get(person, "do_not_contact", False)),
        "provider": str(_get(person, "provider", "") or ""),
        "tier": str(_get(person, "tier", "") or ""),
    }
    if values["email"]:
        values["email"] = str(values["email"]).strip().lower() or None
    values.update(overrides)
    return make_person(**values)


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ",
                  str(text or "").lower()).strip()


def _norm_linkedin(url):
    text = str(url or "").strip().lower()
    text = re.sub(r"^https?://(www\.)?", "", text)
    return text.rstrip("/")


def role_function(role):
    """The function a role title belongs to, or None."""
    text = f" {_norm(role)} "
    for function, markers in FUNCTIONS.items():
        for marker in markers:
            if f" {_norm(marker)} " in text or \
                    _norm(marker) in _norm(role):
                return function
    return None


def title_function(title):
    return role_function(title)


def is_recruiter_title(title):
    text = _norm(title)
    return any(_norm(marker) in text for marker in RECRUITER_MARKERS)


def is_staffing_company(company, target_company=""):
    text = _norm(company)
    if not text or text == _norm(target_company):
        return False
    return any(_norm(marker) in text
               for marker in STAFFING_COMPANY_MARKERS)


def seniority(title):
    """0 individual, 1 manager/lead, 2 director, 3 VP/head,
    4 C-level/founder."""
    text = f" {_norm(title)} "
    if any(f" {_norm(m)} " in text or _norm(m) in _norm(title)
           for m in FOUNDER_MARKERS + C_LEVEL_MARKERS):
        return 4
    if any(_norm(m) in _norm(title) for m in VP_MARKERS):
        return 3
    if any(_norm(m) in _norm(title) for m in DIRECTOR_MARKERS):
        return 2
    if any(_norm(m) in _norm(title) for m in MANAGER_MARKERS):
        return 1
    return 0


def classify_role_kind(person, role="", company_size=None):
    """hiring_manager / vp_clevel / founder / recruiter / other."""
    title = str(_get(person, "title", "") or "")
    if is_recruiter_title(title):
        return ROLE_RECRUITER
    text = _norm(title)
    if any(_norm(m) in text for m in FOUNDER_MARKERS):
        return ROLE_FOUNDER
    level = seniority(title)
    function = role_function(role) if role else None
    same_function = function is not None and \
        title_function(title) == function
    if level >= 3:
        return ROLE_VP_C_LEVEL
    if level in (1, 2) and (same_function or function is None):
        return ROLE_HIRING_MANAGER
    if level == 2:
        return ROLE_HIRING_MANAGER
    return ROLE_OTHER


def score_ownership(person, *, company="", role="",
                    company_size=None):
    """(confidence 0-1, reasons) that this person owns the hire."""
    title = str(_get(person, "title", "") or "")
    person_company = str(_get(person, "company", "") or "")
    kind = classify_role_kind(person, role, company_size)
    reasons = []
    score = 0.0

    if kind == ROLE_RECRUITER or is_staffing_company(
            person_company, company):
        return 0.0, ["recruiter/staffing: does not own the hire"]

    if company and _norm(person_company) == _norm(company):
        score += 0.25
        reasons.append(f"works at {company}")
    elif person_company:
        reasons.append(
            f"listed at {person_company}, not {company or 'target'}")
    else:
        score += 0.05
        reasons.append("company not confirmed on profile")

    function = role_function(role) if role else None
    person_function = title_function(title)
    if function and person_function == function:
        score += 0.30
        reasons.append(
            f"same function as the role ({function})")
    elif function and person_function:
        score -= 0.15
        reasons.append(
            f"different function ({person_function} vs {function})")
    elif function:
        reasons.append("function not named in title")

    level = seniority(title)
    if kind == ROLE_FOUNDER:
        if company_size is not None and \
                company_size <= SMALL_COMPANY_MAX:
            score += 0.35
            reasons.append(
                f"founder at a small company ({company_size} people): "
                "the boss for this hire")
        elif company_size is not None:
            score += 0.15
            reasons.append(
                "founder, but company is large enough that the "
                "function VP likelier owns the hire")
        else:
            score += 0.25
            reasons.append("founder: likely final decision-maker")
    elif kind == ROLE_VP_C_LEVEL:
        score += 0.30
        reasons.append("VP/C-level: budget owner for the team")
    elif kind == ROLE_HIRING_MANAGER:
        score += 0.30
        reasons.append(
            "manager/director level: likeliest direct hiring manager")
    elif level == 0:
        score -= 0.10
        reasons.append("individual-contributor title: unlikely to "
                       "own the hire")

    if _get(person, "linkedin_url"):
        score += 0.05
        reasons.append("profile link present to verify identity")
    if _get(person, "email_verified"):
        score += 0.05
        reasons.append("verified work email already held")

    return max(0.0, min(1.0, round(score, 3))), reasons


# --- Do-not-contact: a hard block --------------------------------------

def _dnc_keys(entries):
    """Normalised match keys from str/dict do-not-contact entries."""
    keys = {"name": set(), "email": set(), "linkedin": set()}
    for entry in entries or []:
        if isinstance(entry, dict):
            if entry.get("name"):
                keys["name"].add(_norm(entry["name"]))
            if entry.get("email"):
                keys["email"].add(str(entry["email"]).strip().lower())
            if entry.get("linkedin_url"):
                keys["linkedin"].add(
                    _norm_linkedin(entry["linkedin_url"]))
        elif entry:
            text = str(entry).strip()
            if "@" in text:
                keys["email"].add(text.lower())
            elif "linkedin.com" in text.lower():
                keys["linkedin"].add(_norm_linkedin(text))
            else:
                keys["name"].add(_norm(text))
    return keys


def is_do_not_contact(person, do_not_contact=()):
    if _get(person, "do_not_contact"):
        return True
    keys = _dnc_keys(do_not_contact)
    if _norm(_get(person, "name", "")) in keys["name"] and \
            _norm(_get(person, "name", "")):
        return True
    email = str(_get(person, "email", "") or "").strip().lower()
    if email and email in keys["email"]:
        return True
    linkedin = _norm_linkedin(_get(person, "linkedin_url"))
    return bool(linkedin and linkedin in keys["linkedin"])


def apply_do_not_contact(people, do_not_contact=()):
    """Copies with do_not_contact set where the list matches."""
    return [coerce_person(
        p, do_not_contact=is_do_not_contact(p, do_not_contact))
        for p in people or []]


def outreach_eligible(person, do_not_contact=()):
    """(allowed, reason). Do-not-contact is an absolute block."""
    if is_do_not_contact(person, do_not_contact):
        return False, ("do-not-contact: outreach to this person is "
                       "hard-blocked")
    if classify_role_kind(person) == ROLE_RECRUITER:
        return False, "recruiter/staffing: not an outreach target"
    return True, "clear to draft (user approves and sends)"


# --- Selection ----------------------------------------------------------

def _dedupe_key(person):
    linkedin = _norm_linkedin(_get(person, "linkedin_url"))
    if linkedin:
        return ("linkedin", linkedin)
    email = str(_get(person, "email", "") or "").strip().lower()
    if email:
        return ("email", email)
    return ("name", _norm(_get(person, "name", "")),
            _norm(_get(person, "company", "")))


def select_execs(candidates, *, company="", role="",
                 company_size=None, do_not_contact=(), limit=2):
    """Pick the (up to) two execs who own the hire.

    Returns ``{"selected": [ExecPerson], "cards": [dict],
    "excluded": [{"name", "reason"}], "company", "role"}``.
    Slots: hiring manager first, then VP/C-level (founder counts as
    the boss at a small company, or when no VP/C-level candidate
    exists). Never pads with recruiters, staffing staff, duplicates,
    or do-not-contact people -- fewer than ``limit`` is an honest
    answer.
    """
    excluded = []
    scored = []
    seen = set()
    for raw in candidates or []:
        person = coerce_person(raw)
        if not person.name:
            excluded.append({"name": "", "reason": "no name"})
            continue
        key = _dedupe_key(person)
        if key in seen:
            excluded.append({"name": person.name,
                             "reason": "duplicate"})
            continue
        seen.add(key)
        if is_do_not_contact(person, do_not_contact):
            person = coerce_person(person, do_not_contact=True)
            excluded.append({
                "name": person.name,
                "reason": "do-not-contact: hard-blocked from "
                          "selection and outreach"})
            continue
        kind = classify_role_kind(person, role, company_size)
        if kind == ROLE_RECRUITER or is_staffing_company(
                person.company, company):
            excluded.append({
                "name": person.name,
                "reason": "recruiter/staffing: skipped"})
            continue
        confidence, reasons = score_ownership(
            person, company=company, role=role,
            company_size=company_size)
        person = coerce_person(
            person, role_kind=kind,
            ownership_confidence=confidence)
        scored.append((person, reasons))

    def best(kinds, taken):
        pool = [(p, r) for p, r in scored
                if p.role_kind in kinds and id(p) not in taken]
        if not pool:
            return None
        return max(pool, key=lambda pr: pr[0].ownership_confidence)

    selected, selected_reasons, taken = [], {}, set()
    small = company_size is not None and \
        company_size <= SMALL_COMPANY_MAX
    # At a small company the founder IS the boss slot, ahead of any
    # VP; elsewhere the VP/C-level owns it and founder is fallback.
    boss_slots = ((ROLE_FOUNDER,), (ROLE_VP_C_LEVEL,)) if small \
        else ((ROLE_VP_C_LEVEL,),)
    for kinds in ((ROLE_HIRING_MANAGER,),) + boss_slots:
        if len(selected) >= limit:
            break
        pick = best(kinds, taken)
        if pick:
            selected.append(pick[0])
            selected_reasons[pick[0].name] = pick[1]
            taken.add(id(pick[0]))
    # Founder as boss when no VP/C-level exists (size unknown/large),
    # then any remaining senior candidate. Still never a recruiter.
    for kinds in ((ROLE_FOUNDER,), (ROLE_VP_C_LEVEL, ROLE_FOUNDER,
                                    ROLE_HIRING_MANAGER, ROLE_OTHER)):
        if len(selected) >= limit:
            break
        pick = best(kinds, taken)
        if pick and pick[0].ownership_confidence > 0:
            selected.append(pick[0])
            selected_reasons[pick[0].name] = pick[1]
            taken.add(id(pick[0]))

    return {
        "company": company,
        "role": role,
        "selected": selected,
        "cards": [exec_card(p, reasons=selected_reasons.get(p.name),
                            do_not_contact=do_not_contact)
                  for p in selected],
        "excluded": excluded,
    }


def exec_card(person, *, reasons=None, do_not_contact=()):
    """UI / referral-lane card dict for one exec.

    A do-not-contact person's card withholds the email address and
    sets ``outreach_allowed=False``: the flag is visible, the means
    to ignore it is not handed over.
    """
    person = coerce_person(person)
    blocked = is_do_not_contact(person, do_not_contact)
    allowed, block_reason = outreach_eligible(person, do_not_contact)
    return {
        "name": person.name,
        "title": person.title,
        "company": person.company,
        "linkedin_url": person.linkedin_url,
        "email": None if blocked else person.email,
        "email_verified": bool(person.email_verified) and not blocked,
        "ownership_confidence": person.ownership_confidence,
        "ownership_reasons": list(reasons or []),
        "role_kind": person.role_kind,
        "do_not_contact": blocked,
        "outreach_allowed": allowed,
        "block_reason": None if allowed else block_reason,
        "provider": person.provider,
        "tier": person.tier,
    }


# --- Verified-email waterfall -------------------------------------------

def _is_not_connected(exc):
    return isinstance(exc, NotConnected) or \
        type(exc).__name__ == "NotConnected" or \
        hasattr(exc, "connect_url")


def _normalise_result(result, provider, tier):
    if not result:
        return None
    if not isinstance(result, dict):
        result = {
            "email": _get(result, "email"),
            "email_verified": bool(_get(result, "email_verified",
                                         False)),
            "provider": _get(result, "provider", provider),
            "tier": _get(result, "tier", tier),
        }
    email = str(result.get("email") or "").strip().lower() or None
    if not email or "email_not_unlocked" in email:
        return None
    status = str(result.get("verification_status")
                 or result.get("email_status") or "").strip().lower()
    verified = bool(result.get("email_verified"))
    if status in GUESSED_STATUSES:
        # A guessed/pattern address is never verified, whatever the
        # provider claims alongside it.
        verified = False
    return {
        "email": email,
        "email_verified": verified,
        "verification_status": status or (
            "verified" if verified else "unknown"),
        "provider": result.get("provider") or provider,
        "tier": result.get("tier") or tier,
    }


class VerifiedEmailWaterfall:
    """Cheapest-first verified-email lookup.

    Steps in order: ``firecrawl_enrich``, ``hunter``, ``apollo`` --
    each a callable ``fn(person, company=, domain=, verified_only=)``
    or an adapter exposing ``verified_email``. Any step may be None
    (tier unavailable). ``resolve`` records every attempt so the
    serving tier is always named.
    """

    ORDER = ("firecrawl_enrich", "hunter", "apollo")

    def __init__(self, *, firecrawl_enrich=None, hunter=None,
                 apollo=None):
        self._steps = {
            "firecrawl_enrich": firecrawl_enrich,
            "hunter": hunter,
            "apollo": apollo,
        }

    def _call(self, step, person, *, company, domain, verified_only):
        fn = getattr(step, "verified_email", None) or step
        try:
            return fn(person, company=company, domain=domain,
                      verified_only=verified_only)
        except TypeError:
            return fn(person)

    def resolve(self, person, *, company="", domain="",
                verified_only=True, do_not_contact=()):
        """Verified email dict, or None with attempts recorded.

        Returns ``{"email", "email_verified", "provider", "tier",
        "attempts": [...]}`` on success; on failure the same shape
        with ``email=None``. Do-not-contact short-circuits before
        any provider is called.
        """
        person = coerce_person(person)
        company = company or person.company
        attempts = []
        if is_do_not_contact(person, do_not_contact):
            return {
                "email": None, "email_verified": False,
                "provider": None, "tier": None, "blocked": True,
                "block_reason": "do-not-contact: hard-blocked, no "
                                "provider called",
                "attempts": attempts,
            }
        if person.email and person.email_verified:
            return {
                "email": person.email, "email_verified": True,
                "verification_status": "verified",
                "provider": person.provider or "existing",
                "tier": person.tier or "existing",
                "attempts": [{"provider": "existing",
                              "outcome": "already_verified"}],
            }
        for name in self.ORDER:
            step = self._steps.get(name)
            if step is None:
                attempts.append({"provider": name,
                                 "outcome": "unavailable"})
                continue
            try:
                raw = self._call(step, person, company=company,
                                 domain=domain,
                                 verified_only=verified_only)
            except Exception as exc:  # tier failure never kills hunt
                if _is_not_connected(exc):
                    attempts.append({
                        "provider": name,
                        "outcome": "not_connected",
                        "connect_url": getattr(exc, "connect_url",
                                               None),
                    })
                else:
                    attempts.append({
                        "provider": name, "outcome": "error",
                        "error": type(exc).__name__})
                continue
            result = _normalise_result(
                raw, name, getattr(step, "tier", name))
            if result is None:
                attempts.append({"provider": name,
                                 "outcome": "no_result"})
                continue
            if verified_only and not result["email_verified"]:
                attempts.append({
                    "provider": name,
                    "outcome": "unverified_rejected",
                    "verification_status":
                        result["verification_status"]})
                continue
            attempts.append({"provider": name, "outcome": "served",
                             "tier": result["tier"]})
            result["attempts"] = attempts
            return result
        return {
            "email": None, "email_verified": False,
            "provider": None, "tier": None, "attempts": attempts,
        }


__all__ = [
    "ExecPerson", "NotConnected", "coerce_person", "make_person",
    "classify_role_kind", "score_ownership", "select_execs",
    "exec_card", "is_do_not_contact", "apply_do_not_contact",
    "outreach_eligible", "VerifiedEmailWaterfall",
    "ROLE_HIRING_MANAGER", "ROLE_VP_C_LEVEL", "ROLE_FOUNDER",
    "ROLE_RECRUITER", "ROLE_OTHER", "SMALL_COMPANY_MAX",
]
