"""Hunter direct adapter: domain email finder + verifier.

Hunter is the domain-first people provider: given a company domain
(and ideally a person's name) it finds a work email and reports a
verification status for it. Free tier is 50 credits/month with API
access included, which makes it the cheapest direct verified-email
lane when the company domain is known.

Fencing, same as every keyed provider in this package:

* **Off without the user's own key.** The key comes from the
  ``HUNTER_API_KEY`` environment variable (populated from the user's
  secret store by the calling code) or an explicit constructor
  argument. No key is bundled, read from a file, or logged. Hunter's
  API takes the key as a query parameter, so URLs built here are
  never put into error messages or records.
* **NotConnected, not a crash.** Without a key every network method
  raises :class:`NotConnected` carrying the connect link and what
  connecting unlocks, so setup can show it and the hunt can carry on
  with the tiers that are available.
* **Verified means verified.** ``verified_only=True`` (the default)
  returns an email only when Hunter's verification status is
  ``valid``. ``accept_all`` / ``unknown`` / pattern-derived results
  are reported with ``email_verified=False`` and, under
  ``verified_only``, with the address withheld -- a guessed pattern
  is never presented as a verified email.

Transport is injectable: ``transport(method, url, headers, body)``
returning a parsed JSON dict. Tests pass a fake; the default uses
``urllib``. Parsing is pure and fixture-tested offline.
"""

from __future__ import annotations

import inspect
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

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


PROVIDER_ID = "hunter"
TIER = "hunter_free"  # free 50 credits/month, API included
ENV_VAR = "HUNTER_API_KEY"
CONNECT_URL = "https://hunter.io/users/sign_up"
UNLOCKS = ("verified work-email finding and verification by company "
           "domain (free 50 credits/month)")
BASE_URL = "https://api.hunter.io/v2"

# Hunter verification statuses that count as verified. Everything
# else (accept_all, unknown, invalid, disposable, webmail) does not.
VERIFIED_STATUSES = frozenset({"valid"})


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
    final_headers = {"Accept": "application/json"}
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
        # Never include the URL: it carries the API key.
        raise RuntimeError(
            f"Hunter API returned HTTP {exc.code}") from None
    return json.loads(payload.decode("utf-8", errors="replace"))


def split_name(name):
    parts = [p for p in str(name or "").strip().split() if p]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], " ".join(parts[1:])


def verification_status(data):
    """Normalised verification status string from a Hunter payload."""
    data = data or {}
    verification = data.get("verification") or {}
    status = (verification.get("status") or data.get("status")
              or data.get("result") or "")
    return str(status).strip().lower()


def is_verified_status(status):
    return str(status or "").strip().lower() in VERIFIED_STATUSES


def parse_finder(payload, *, verified_only=True):
    """Parse an email-finder response into a result dict or None.

    Under ``verified_only`` an unverified address is withheld
    (``email=None``) but the status/score are still reported, so the
    waterfall can record why this tier did not serve.
    """
    data = (payload or {}).get("data") or {}
    email = (data.get("email") or "").strip() or None
    if not email:
        return None
    status = verification_status(data)
    verified = is_verified_status(status)
    return {
        "email": email if (verified or not verified_only) else None,
        "email_verified": verified,
        "verification_status": status or "unknown",
        "score": data.get("score"),
        "provider": PROVIDER_ID,
        "tier": TIER,
        "first_name": data.get("first_name"),
        "last_name": data.get("last_name"),
        "position": data.get("position"),
        "company": data.get("company"),
        "linkedin_url": data.get("linkedin_url") or data.get("linkedin"),
        "domain": data.get("domain"),
        "sources": len(data.get("sources") or []),
    }


def parse_verifier(payload):
    """Parse an email-verifier response into a result dict."""
    data = (payload or {}).get("data") or {}
    status = verification_status(data)
    return {
        "email": (data.get("email") or "").strip() or None,
        "email_verified": is_verified_status(status),
        "verification_status": status or "unknown",
        "score": data.get("score"),
        "provider": PROVIDER_ID,
        "tier": TIER,
        "accept_all": bool(data.get("accept_all")),
        "disposable": bool(data.get("disposable")),
        "webmail": bool(data.get("webmail")),
    }


def parse_domain_search(payload, *, company="", verified_only=True):
    """Parse a domain-search response into a list of ExecPerson."""
    data = (payload or {}).get("data") or {}
    organisation = data.get("organization") or company or ""
    people = []
    for item in data.get("emails") or []:
        email = (item.get("value") or "").strip() or None
        if not email:
            continue
        status = verification_status(item)
        verified = is_verified_status(status)
        name = " ".join(p for p in [item.get("first_name"),
                                    item.get("last_name")] if p).strip()
        people.append(make_person(
            name=name,
            title=item.get("position") or "",
            company=organisation,
            linkedin_url=item.get("linkedin") or None,
            email=email if (verified or not verified_only) else None,
            email_verified=verified,
            ownership_confidence=0.0,
            role_kind="other",
            do_not_contact=False,
            provider=PROVIDER_ID,
            tier=TIER,
        ))
    return people


class HunterAdapter:
    """Hunter email finder/verifier. Key from env unless passed in."""

    provider = PROVIDER_ID
    tier = TIER
    env_var = ENV_VAR
    connect_url = CONNECT_URL
    unlocks = UNLOCKS
    free_tier = "50 credits/month, API included"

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
            "capabilities": ["verified_email", "email_verify",
                             "domain_search"],
        }

    def require_connected(self):
        if not self.connected:
            raise _not_connected()

    def _get(self, path, params):
        self.require_connected()
        query = dict(params)
        query["api_key"] = self._api_key
        url = f"{BASE_URL}{path}?{urllib.parse.urlencode(query)}"
        return self._transport("GET", url, {}, None)

    def find_email(self, *, domain, name="", first_name="",
                   last_name="", company="", verified_only=True):
        """Find one person's work email at a domain. Dict or None."""
        if not str(domain or "").strip():
            raise ValueError("hunter find_email requires a domain")
        if name and not (first_name or last_name):
            first_name, last_name = split_name(name)
        params = {"domain": str(domain).strip()}
        if first_name:
            params["first_name"] = first_name
        if last_name:
            params["last_name"] = last_name
        if company and not first_name:
            params["company"] = company
        payload = self._get("/email-finder", params)
        return parse_finder(payload, verified_only=verified_only)

    def verify_email(self, email):
        """Verify one address. Returns the verifier result dict."""
        if not str(email or "").strip():
            raise ValueError("hunter verify_email requires an email")
        payload = self._get("/email-verifier",
                            {"email": str(email).strip()})
        return parse_verifier(payload)

    def domain_search(self, domain, *, limit=10, company="",
                      verified_only=True):
        """People Hunter knows at a domain, as ExecPerson list."""
        if not str(domain or "").strip():
            raise ValueError("hunter domain_search requires a domain")
        payload = self._get("/domain-search", {
            "domain": str(domain).strip(),
            "limit": int(limit),
        })
        return parse_domain_search(
            payload, company=company, verified_only=verified_only)

    def verified_email(self, person=None, *, name="", domain="",
                       company="", verified_only=True):
        """Waterfall interface: verified email dict or None.

        Accepts an ExecPerson/dict or explicit name+domain. Returns
        None when Hunter has nothing (or nothing verified, under
        ``verified_only``); raises NotConnected without a key.
        """
        self.require_connected()
        if person is not None:
            get = (person.get if isinstance(person, dict)
                   else lambda k, d=None: getattr(person, k, d))
            name = name or get("name", "") or ""
            company = company or get("company", "") or ""
            domain = domain or get("domain", "") or ""
        if not domain:
            return None
        result = self.find_email(
            domain=domain, name=name, company=company,
            verified_only=verified_only)
        if not result or not result.get("email"):
            return None
        return result


# --- Fixtures (offline, fictional) -------------------------------------

FIXTURE_FINDER_VERIFIED = {
    "data": {
        "first_name": "Alex", "last_name": "Example",
        "email": "alex.example@example.com", "score": 97,
        "domain": "example.com", "position": "VP of Product",
        "company": "Example Ltd",
        "linkedin_url": "https://www.linkedin.com/in/alex-example",
        "verification": {"status": "valid", "date": "2026-12-01"},
        "sources": [{"domain": "example.com"}],
    }
}

FIXTURE_FINDER_ACCEPT_ALL = {
    "data": {
        "first_name": "Alex", "last_name": "Example",
        "email": "alex.example@example.com", "score": 62,
        "domain": "example.com", "position": "VP of Product",
        "company": "Example Ltd",
        "verification": {"status": "accept_all", "date": "2026-12-01"},
        "sources": [],
    }
}

FIXTURE_VERIFIER = {
    "data": {
        "email": "alex.example@example.com", "score": 98,
        "result": "deliverable", "status": "valid",
        "accept_all": False, "disposable": False, "webmail": False,
    }
}

FIXTURE_DOMAIN_SEARCH = {
    "data": {
        "domain": "example.com", "organization": "Example Ltd",
        "emails": [
            {"value": "alex.example@example.com", "type": "personal",
             "confidence": 97, "first_name": "Alex",
             "last_name": "Example", "position": "VP of Product",
             "linkedin": "https://www.linkedin.com/in/alex-example",
             "verification": {"status": "valid"}},
            {"value": "sam.sample@example.com", "type": "personal",
             "confidence": 55, "first_name": "Sam",
             "last_name": "Sample", "position": "Product Manager",
             "linkedin": None,
             "verification": {"status": "accept_all"}},
        ],
    }
}

__all__ = [
    "HunterAdapter", "ExecPerson", "NotConnected", "PROVIDER_ID",
    "TIER", "ENV_VAR", "CONNECT_URL", "UNLOCKS", "parse_finder",
    "parse_verifier", "parse_domain_search", "is_verified_status",
    "FIXTURE_FINDER_VERIFIED", "FIXTURE_FINDER_ACCEPT_ALL",
    "FIXTURE_VERIFIER", "FIXTURE_DOMAIN_SEARCH",
]
