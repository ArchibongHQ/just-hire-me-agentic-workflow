"""Apollo direct adapter: people search + people match.

Apollo is the people-database lane: search by company domain and
title/seniority, or match one named person, to get a work email.
It sits behind the cheaper tiers in the verified-email waterfall
(free Firecrawl enrich, then Hunter's free 50/month) because its
free people search is restricted and paid seats start higher; it is
the fallback when the cheaper lanes have nobody.

Fencing, same as every keyed provider in this package:

* **Off without the user's own key.** The key comes from the
  ``APOLLO_API_KEY`` environment variable (populated from the user's
  secret store by the calling code) or an explicit constructor
  argument. It is sent as the ``X-Api-Key`` header, never in a URL,
  never logged.
* **NotConnected, not a crash.** Without a key every network method
  raises :class:`NotConnected` carrying the connect link and what
  connecting unlocks.
* **Verified means verified.** Only ``email_status == "verified"``
  counts. Apollo's locked placeholder addresses
  (``email_not_unlocked@...``), ``unverified`` and pattern-derived
  addresses are never presented as verified; under
  ``verified_only=True`` (the default) the address is withheld.

Transport is injectable: ``transport(method, url, headers, body)``
returning a parsed JSON dict. Tests pass a fake; the default uses
``urllib``. Parsing is pure and fixture-tested offline.
"""

from __future__ import annotations

import inspect
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

try:  # Sibling-owned foundation; fall back to a local mirror.
    from ..base import ExecPerson, NotConnected  # type: ignore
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


PROVIDER_ID = "apollo"
TIER = "apollo_direct"
ENV_VAR = "APOLLO_API_KEY"
CONNECT_URL = "https://app.apollo.io/"
UNLOCKS = ("people search by company/title and verified work-email "
           "matching (fallback lane; free people search is "
           "restricted, paid seats unlock full search)")
BASE_URL = "https://api.apollo.io/v1"

VERIFIED_STATUSES = frozenset({"verified", "valid"})
LOCKED_MARKERS = ("email_not_unlocked", "not_unlocked")


def make_person(**kwargs):
    """Build an ExecPerson, tolerating field drift in base.py."""
    params = inspect.signature(ExecPerson).parameters
    if any(p.kind == inspect.Parameter.VAR_KEYWORD
           for p in params.values()):
        return ExecPerson(**kwargs)
    return ExecPerson(**{k: v for k, v in kwargs.items()
                         if k in params})


def _not_connected():
    message = (f"{PROVIDER_ID} is not connected. Connect at "
               f"{CONNECT_URL} and set {ENV_VAR}. Unlocks: {UNLOCKS}")
    try:  # providers.base signature
        exc = NotConnected(message, provider=PROVIDER_ID, tier=TIER,
                           connect_url=CONNECT_URL, key_env=ENV_VAR)
        exc.unlocks = UNLOCKS
        exc.env_var = ENV_VAR
        return exc
    except TypeError:
        pass
    try:  # local fallback signature
        return NotConnected(PROVIDER_ID, CONNECT_URL, UNLOCKS, ENV_VAR)
    except TypeError:
        exc = NotConnected(
            f"{PROVIDER_ID} is not connected. Connect at "
            f"{CONNECT_URL} and set {ENV_VAR}. Unlocks: {UNLOCKS}")
        exc.provider = PROVIDER_ID  # type: ignore[attr-defined]
        exc.connect_url = CONNECT_URL  # type: ignore[attr-defined]
        exc.unlocks = UNLOCKS  # type: ignore[attr-defined]
        exc.env_var = ENV_VAR  # type: ignore[attr-defined]
        return exc


def _default_transport(method, url, headers, body):
    data = None
    final_headers = {"Accept": "application/json",
                     "Cache-Control": "no-cache"}
    final_headers.update(headers or {})
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        final_headers.setdefault("Content-Type", "application/json")
    request = urllib.request.Request(
        url, data=data, headers=final_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = response.read(5 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"Apollo API returned HTTP {exc.code}") from None
    return json.loads(payload.decode("utf-8", errors="replace"))


def is_locked_email(email):
    text = str(email or "").strip().lower()
    return bool(text) and any(marker in text
                              for marker in LOCKED_MARKERS)


def email_status_of(person):
    status = (person or {}).get("email_status") or ""
    return str(status).strip().lower()


def is_verified_status(status):
    return str(status or "").strip().lower() in VERIFIED_STATUSES


def parse_person(item, *, company="", verified_only=True):
    """One Apollo person dict -> ExecPerson (or None if nameless)."""
    item = item or {}
    name = (item.get("name") or " ".join(
        p for p in [item.get("first_name"), item.get("last_name")]
        if p)).strip()
    if not name:
        return None
    organisation = item.get("organization") or {}
    raw_email = (item.get("email") or "").strip() or None
    status = email_status_of(item)
    verified = bool(raw_email) and not is_locked_email(raw_email) \
        and is_verified_status(status)
    email = raw_email
    if is_locked_email(raw_email):
        email = None
    elif verified_only and not verified:
        email = None
    return make_person(
        name=name,
        title=item.get("title") or "",
        company=organisation.get("name") or company or "",
        linkedin_url=item.get("linkedin_url") or None,
        email=email,
        email_verified=verified,
        ownership_confidence=0.0,
        role_kind="other",
        do_not_contact=False,
        provider=PROVIDER_ID,
        tier=TIER,
    )


def parse_search(payload, *, company="", verified_only=True):
    """Parse a mixed_people/search response into ExecPerson list."""
    payload = payload or {}
    people = []
    for item in payload.get("people") or payload.get("contacts") or []:
        person = parse_person(item, company=company,
                              verified_only=verified_only)
        if person is not None:
            people.append(person)
    return people


def parse_match(payload, *, company="", verified_only=True):
    """Parse a people/match response into one ExecPerson or None."""
    person = (payload or {}).get("person")
    if not person:
        return None
    return parse_person(person, company=company,
                        verified_only=verified_only)


class ApolloAdapter:
    """Apollo people search/match. Key from env unless passed in."""

    provider = PROVIDER_ID
    tier = TIER
    env_var = ENV_VAR
    connect_url = CONNECT_URL
    unlocks = UNLOCKS
    free_tier = "restricted free credits; paid seat for full search"

    def __init__(self, api_key=None, *, transport=None, env=None):
        environ = os.environ if env is None else env
        self._api_key = (api_key or environ.get(ENV_VAR) or "").strip() \
            or None
        self._transport = transport or _default_transport

    @property
    def connected(self):
        return bool(self._api_key)

    def capability(self):
        return {
            "provider": PROVIDER_ID,
            "tier": TIER,
            "connected": self.connected,
            "env_var": ENV_VAR,
            "connect_url": CONNECT_URL,
            "unlocks": UNLOCKS,
            "free_tier": self.free_tier,
            "capabilities": ["people_search", "people_match",
                             "verified_email"],
        }

    def require_connected(self):
        if not self.connected:
            raise _not_connected()

    def _post(self, path, body):
        self.require_connected()
        headers = {"X-Api-Key": self._api_key}
        return self._transport("POST", f"{BASE_URL}{path}",
                               headers, body)

    def search_people(self, *, domain="", company="", titles=None,
                      seniorities=None, limit=10,
                      verified_only=True):
        """Search people at a company/domain, optionally by title."""
        body = {"page": 1, "per_page": int(limit)}
        if domain:
            body["q_organization_domains_list"] = [str(domain).strip()]
        if company:
            body["q_organization_name"] = str(company).strip()
        if titles:
            body["person_titles"] = [str(t) for t in titles]
        if seniorities:
            body["person_seniorities"] = [str(s) for s in seniorities]
        if not (domain or company):
            raise ValueError(
                "apollo search_people requires a domain or company")
        payload = self._post("/mixed_people/search", body)
        return parse_search(payload, company=company,
                            verified_only=verified_only)

    def match_person(self, *, name="", first_name="", last_name="",
                     domain="", company="", linkedin_url="",
                     verified_only=True):
        """Match one named person. ExecPerson or None."""
        if name and not (first_name or last_name):
            parts = [p for p in str(name).strip().split() if p]
            first_name = parts[0] if parts else ""
            last_name = " ".join(parts[1:]) if len(parts) > 1 else ""
        body = {"reveal_personal_emails": False}
        if first_name:
            body["first_name"] = first_name
        if last_name:
            body["last_name"] = last_name
        if domain:
            body["domain"] = str(domain).strip()
        if company:
            body["organization_name"] = str(company).strip()
        if linkedin_url:
            body["linkedin_url"] = str(linkedin_url).strip()
        if not (first_name or linkedin_url):
            raise ValueError(
                "apollo match_person requires a name or linkedin_url")
        payload = self._post("/people/match", body)
        return parse_match(payload, company=company,
                           verified_only=verified_only)

    def verified_email(self, person=None, *, name="", domain="",
                       company="", linkedin_url="",
                       verified_only=True):
        """Waterfall interface: verified email dict or None.

        Raises NotConnected without a key; returns None when Apollo
        has no (verified) address for the person.
        """
        self.require_connected()
        if person is not None:
            get = (person.get if isinstance(person, dict)
                   else lambda k, d=None: getattr(person, k, d))
            name = name or get("name", "") or ""
            company = company or get("company", "") or ""
            domain = domain or get("domain", "") or ""
            linkedin_url = linkedin_url or get("linkedin_url", "") or ""
        if not (name or linkedin_url):
            return None
        matched = self.match_person(
            name=name, domain=domain, company=company,
            linkedin_url=linkedin_url, verified_only=verified_only)
        if matched is None or not getattr(matched, "email", None):
            return None
        return {
            "email": matched.email,
            "email_verified": bool(matched.email_verified),
            "verification_status": (
                "verified" if matched.email_verified else "unverified"),
            "provider": PROVIDER_ID,
            "tier": TIER,
            "name": matched.name,
            "title": matched.title,
            "company": matched.company,
            "linkedin_url": matched.linkedin_url,
        }


# --- Fixtures (offline, fictional) -------------------------------------

FIXTURE_SEARCH = {
    "people": [
        {"name": "Alex Example", "first_name": "Alex",
         "last_name": "Example", "title": "VP of Product",
         "linkedin_url": "https://www.linkedin.com/in/alex-example",
         "email": "alex.example@example.com",
         "email_status": "verified",
         "organization": {"name": "Example Ltd",
                          "primary_domain": "example.com"}},
        {"name": "Sam Sample", "first_name": "Sam",
         "last_name": "Sample", "title": "Product Manager",
         "linkedin_url": None,
         "email": "email_not_unlocked@example.com",
         "email_status": "unavailable",
         "organization": {"name": "Example Ltd",
                          "primary_domain": "example.com"}},
    ],
    "pagination": {"page": 1, "per_page": 10, "total_entries": 2},
}

FIXTURE_MATCH_VERIFIED = {
    "person": {
        "name": "Alex Example", "first_name": "Alex",
        "last_name": "Example", "title": "VP of Product",
        "linkedin_url": "https://www.linkedin.com/in/alex-example",
        "email": "alex.example@example.com",
        "email_status": "verified",
        "organization": {"name": "Example Ltd",
                         "primary_domain": "example.com"},
    }
}

FIXTURE_MATCH_UNVERIFIED = {
    "person": {
        "name": "Alex Example", "first_name": "Alex",
        "last_name": "Example", "title": "VP of Product",
        "linkedin_url": "https://www.linkedin.com/in/alex-example",
        "email": "alex.example@example.com",
        "email_status": "unverified",
        "organization": {"name": "Example Ltd",
                         "primary_domain": "example.com"},
    }
}

__all__ = [
    "ApolloAdapter", "ExecPerson", "NotConnected", "PROVIDER_ID",
    "TIER", "ENV_VAR", "CONNECT_URL", "UNLOCKS", "parse_person",
    "parse_search", "parse_match", "is_locked_email",
    "is_verified_status", "FIXTURE_SEARCH", "FIXTURE_MATCH_VERIFIED",
    "FIXTURE_MATCH_UNVERIFIED",
]
