"""Actuator safety guards for any browser-driving code.

Pure functions, no browser import: a runner calls these before it
navigates or clicks, and stops when a guard refuses.

- Dangerous-click guard: labels that delete, withdraw, pay, accept an
  offer, sign, resign, or otherwise commit the user beyond submitting
  the approved application are refused.
- SSRF guard: only http/https, no embedded credentials, no localhost /
  private / reserved / link-local / metadata destinations. Literal IPs
  are always checked; DNS resolution is injectable and opt-in so tests
  and offline runs never touch the network.
- Deadline: a monotonic budget checked between steps.
- DOM-ready check: a snapshot must show a loaded, non-blank document
  before fields are read or filled.
"""

from __future__ import annotations

import ipaddress
import re
import time
from urllib.parse import urlparse

DANGEROUS_CLICK_PATTERNS = (
    r"\bdelete\b", r"\bremove (my )?(account|application|profile)\b",
    r"\bwithdraw\b", r"\bpay(ment)?\b", r"\bpurchase\b", r"\bbuy now\b",
    r"\bsubscribe\b", r"\baccept (the )?offer\b", r"\bsign (the )?"
    r"(contract|agreement|offer)\b", r"\bresign\b", r"\bterminate\b",
    r"\bauthori[sz]e (payment|charge|debit)\b", r"\bclose (my )?account\b",
    r"\bdeactivate\b", r"\bcancel (my )?(account|subscription)\b",
    r"\bconfirm (payment|purchase|order)\b", r"\bplace order\b",
    r"\btransfer\b", r"\bsend money\b",
)
_DANGEROUS = [re.compile(p, re.I) for p in DANGEROUS_CLICK_PATTERNS]

_BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".intranet", ".home")
_METADATA_HOSTS = {"metadata.google.internal"}


class GuardRefused(RuntimeError):
    pass


def dangerous_click_reason(label) -> str | None:
    text = re.sub(r"\s+", " ", str(label or "")).strip()
    for pattern in _DANGEROUS:
        match = pattern.search(text)
        if match:
            return f"dangerous click label: {text!r} (matched {match.group(0)!r})"
    return None


def is_dangerous_click(label) -> bool:
    return dangerous_click_reason(label) is not None


def assert_safe_click(label) -> None:
    reason = dangerous_click_reason(label)
    if reason:
        raise GuardRefused(reason)


def _ip_is_blocked(ip_text: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or ip.is_reserved or ip.is_multicast or ip.is_unspecified)


def ssrf_refusal_reason(url, *, resolver=None) -> str | None:
    """Return a refusal reason, or None if navigation may proceed.

    ``resolver`` (optional) maps a hostname to an iterable of IP
    strings; when supplied, every resolved address must be public.
    """
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https"):
        return f"scheme not allowed: {parsed.scheme!r}"
    if parsed.username or parsed.password:
        return "credentials embedded in URL are not allowed"
    host = (parsed.hostname or "").casefold()
    if not host:
        return "URL has no host"
    if host in ("localhost",) or host.endswith(_BLOCKED_HOST_SUFFIXES):
        return f"local hostname not allowed: {host!r}"
    if host in _METADATA_HOSTS:
        return f"cloud metadata hostname not allowed: {host!r}"
    if _ip_is_blocked(host):
        return f"non-public IP destination: {host!r}"
    if resolver is not None:
        try:
            addresses = list(resolver(host) or [])
        except Exception as exc:
            return f"DNS resolution failed for {host!r}: {exc}"
        if not addresses:
            return f"DNS resolution returned nothing for {host!r}"
        for address in addresses:
            if _ip_is_blocked(str(address)):
                return (f"{host!r} resolves to non-public address "
                        f"{address!r}")
    return None


def assert_safe_url(url, *, resolver=None) -> None:
    reason = ssrf_refusal_reason(url, resolver=resolver)
    if reason:
        raise GuardRefused(reason)


class Deadline:
    """Monotonic time budget for one submission attempt."""

    def __init__(self, seconds, *, clock=time.monotonic):
        if float(seconds) <= 0:
            raise ValueError("deadline must be positive")
        self._clock = clock
        self._end = clock() + float(seconds)
        self.budget_seconds = float(seconds)

    def remaining(self) -> float:
        return max(0.0, self._end - self._clock())

    def expired(self) -> bool:
        return self.remaining() <= 0

    def check(self, step="step") -> None:
        if self.expired():
            raise GuardRefused(
                f"deadline of {self.budget_seconds:g}s exceeded at {step}")


def dom_ready(snapshot: dict) -> tuple[bool, list[str]]:
    """Check a DOM snapshot: loaded document, real content, form present
    when the caller says one is expected."""
    snapshot = snapshot or {}
    reasons = []
    state = str(snapshot.get("ready_state")
                or snapshot.get("readyState") or "").casefold()
    if state not in ("complete", "interactive"):
        reasons.append(f"document not ready (readyState={state or 'unknown'})")
    text_len = snapshot.get("body_text_length")
    if text_len is None:
        text_len = len(str(snapshot.get("body_text") or "").strip())
    if int(text_len) == 0:
        reasons.append("document body is blank")
    if snapshot.get("expect_form") and not snapshot.get("form_present"):
        reasons.append("expected form not present in DOM")
    if snapshot.get("loading_indicator_visible"):
        reasons.append("loading indicator still visible")
    return (not reasons), reasons


def assert_dom_ready(snapshot: dict) -> None:
    ok, reasons = dom_ready(snapshot)
    if not ok:
        raise GuardRefused("; ".join(reasons))
