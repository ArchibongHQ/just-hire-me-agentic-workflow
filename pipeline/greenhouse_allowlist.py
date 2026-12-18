"""Greenhouse exact-host allowlist for the submitter (row 51).

Clean-room behaviour port. A Greenhouse apply URL is trusted only when
its host matches one of the six exact Greenhouse hosts below, or an
exact per-company embedded-board host the user registered for that
company. Suffix and substring matches never count, so lookalike hosts
refuse. Non-standard ports and userinfo refuse. Plain http refuses:
an apply page that asks for personal data must be https.

Wire-in: pipeline/tiers.py classify_submission must call
greenhouse_verdict() before the fragment table, and a refused verdict
with a greenhouse-looking host must land in handoff, never clean.
"""
from __future__ import annotations

from urllib.parse import urlparse

#: The six exact Greenhouse hosts. Board hosts serve apply forms,
#: boards-api serves the public board JSON, greenhouse.io is the
#: redirect root. Anything else is not Greenhouse, whatever it contains.
GREENHOUSE_HOSTS = frozenset({
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "boards.eu.greenhouse.io",
    "job-boards.eu.greenhouse.io",
    "boards-api.greenhouse.io",
    "greenhouse.io",
})


def greenhouse_verdict(url, *, company=None, embedded_hosts=None):
    """Return {"allowed", "host", "reason"} for one apply URL.

    embedded_hosts maps a company slug to the exact host its embedded
    Greenhouse board lives on, for example {"stripe": "stripe.com"}.
    The match is exact and per company: another company's registered
    host never allows this company's URL.
    """
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").casefold().rstrip(".")
    if parsed.scheme.casefold() != "https":
        return {"allowed": False, "host": host,
                "reason": "apply URL is not https"}
    if parsed.username or parsed.password:
        return {"allowed": False, "host": host,
                "reason": "apply URL carries userinfo"}
    try:
        port = parsed.port
    except ValueError:
        return {"allowed": False, "host": host,
                "reason": "apply URL port is not a number"}
    if port not in (None, 443):
        return {"allowed": False, "host": host,
                "reason": f"non-standard port {port} on apply URL"}
    if host in GREENHOUSE_HOSTS:
        return {"allowed": True, "host": host, "reason": "allowed"}
    registered = ""
    if company and embedded_hosts:
        registered = str(embedded_hosts.get(
            str(company).casefold()) or "").casefold().rstrip(".")
    if registered and host == registered:
        return {"allowed": True, "host": host,
                "reason": "allowed embedded board host for this company"}
    return {"allowed": False, "host": host,
            "reason": f"host '{host}' is not an allowlisted "
                      "Greenhouse host"}


def looks_like_greenhouse(url):
    """True when a refused URL still claims to be Greenhouse.

    The submitter uses this to force handoff instead of letting a
    lookalike fall through to a generic tier.
    """
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return "greenhouse" in host
