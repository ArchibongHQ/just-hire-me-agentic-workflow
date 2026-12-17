"""Email verification code step during application submission.

When an apply site asks for a code it just sent to the user's
mailbox, the submission agent goes and gets it. It does not stop,
discard the role, or wait for the user to paste the code. The code
itself is a credential in transit:

- Only the current challenge counts: same site, same account, code
  sent after the challenge started, inside the freshness window.
- The code moves through the protected mailbox path straight into
  the form. It is never logged, stored, screenshotted into evidence,
  or reported back. Logs may name the site and the message id only.
- One resend at most. A lock, a rate limit, or a second failure
  stops the attempt with the exact wording recorded.
- When several fresh messages from the same site exist, the newest
  one wins. Older codes are never tried after a newer one lands.
- The browser tab holding the challenge stays alive while the code
  is fetched and while any approval card waits. Closing or
  navigating that tab kills the challenge session.
- A password reset or account recovery code is never fetched or
  entered. Neither is a CAPTCHA. Those stay hard stops.
- Creating a portal account stays refused. A code that verifies the
  email address inside an approved application, or signs in to an
  account the user already holds, is the case this step covers.

This module is pure policy: classification, message selection by id,
the request plan, and the instruction text every dispatch carries.
Reading the mailbox and typing the code belong to the agent harness
and its protected verification-code path, never to this package.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

FRESHNESS_WINDOW = timedelta(minutes=15)
MAX_RESENDS = 1
POLL_SECONDS = (5, 10, 20, 30, 60)

_CAPTCHA = re.compile(
    r"captcha|not a robot|verify (that )?you are (a )?human|"
    r"complete the (security )?check|recaptcha|hcaptcha|turnstile",
    re.IGNORECASE)
_PASSWORD_RESET = re.compile(
    r"reset (your )?password|forgot (your )?password|"
    r"password recovery|recover (your )?account", re.IGNORECASE)
_EMAIL_CODE = re.compile(
    r"(verification|security|one[- ]time|sign[- ]in|access|"
    r"confirmation) code|code (we |was )?(sent|emailed)|"
    r"enter the code", re.IGNORECASE)


def classify_challenge(page_text):
    """Name the gate on the page: email_code is the only fetchable one."""
    text = str(page_text or "")
    if _CAPTCHA.search(text):
        return "captcha"
    if _PASSWORD_RESET.search(text):
        return "password_reset"
    if _EMAIL_CODE.search(text):
        return "email_code"
    return "none"


def _parse_dt(value):
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(
                str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _sender_domain(message):
    sender = str(message.get("from") or message.get("sender") or "")
    match = re.search(r"@([\w.-]+)", sender)
    return match.group(1).casefold().removeprefix("www.") if match else ""


def _site_matches(sender_domain, site):
    site = str(site or "").casefold().removeprefix("www.")
    if not site or not sender_domain:
        return False
    # Sender may be a subdomain of the site, or the site a subdomain
    # of the sender's registered domain (careers.oracle.com sends
    # from oracle.com). A lookalike domain never matches.
    return (sender_domain == site
            or sender_domain.endswith("." + site)
            or site.endswith("." + sender_domain))


def select_code_message(messages, *, site, challenge_started_at,
                        account_email=None, now=None):
    """Pick the newest fresh code message for this challenge, by id.

    Fresh means: same site sender (subdomains count, lookalikes do
    not), sent at or after the challenge started (2 minute clock
    skew allowed), and no more than 15 minutes old at entry time
    (``now``). Without ``now`` the window is challenge start plus
    15 minutes, the pre-entry planning case. The code is never read
    or returned here; only the message id travels.
    """
    started = _parse_dt(challenge_started_at)
    if started is None:
        return {"status": "not_found",
                "reason": "challenge start time unknown"}
    entry = _parse_dt(now) if now is not None else None
    fresh = []
    for message in messages or []:
        received = _parse_dt(message.get("received_at")
                             or message.get("date"))
        if received is None:
            continue
        if received < started - timedelta(minutes=2):
            continue  # sent before this challenge: stale
        if entry is not None:
            if received > entry + timedelta(minutes=2):
                continue  # future dated beyond clock skew
            if entry - received > FRESHNESS_WINDOW:
                continue  # older than 15 minutes at entry
        elif received > started + FRESHNESS_WINDOW:
            continue
        if not _site_matches(_sender_domain(message), site):
            continue
        subject = str(message.get("subject") or "")
        if classify_challenge(subject) != "email_code" and \
                "code" not in subject.casefold():
            continue
        if account_email:
            to = str(message.get("to") or "").casefold()
            if to and account_email.casefold() not in to:
                continue
        fresh.append((received, message))
    if not fresh:
        return {"status": "not_found",
                "reason": "no fresh code message from this site"}
    fresh.sort(key=lambda item: item[0])
    received, message = fresh[-1]  # newest same-site code wins
    return {"status": "found", "message_id": message.get("id"),
            "received_at": received.isoformat(),
            "candidates": len(fresh)}


def retry_decision(*, polls_made, resends_used, rejections):
    """Bounded entry-leg retries: poll with backoff, resend once, stop.

    Poll waits follow POLL_SECONDS. When polls run out and no resend
    has been used, resend once and poll again. A second rejection,
    or polls running out after the resend, stops the attempt.
    """
    if rejections >= 2:
        return {"action": "stop",
                "reason": "code rejected twice"}
    if polls_made < len(POLL_SECONDS):
        return {"action": "poll",
                "wait_seconds": POLL_SECONDS[polls_made],
                "polls_left": len(POLL_SECONDS) - polls_made}
    if resends_used < MAX_RESENDS:
        return {"action": "resend", "wait_seconds": 0,
                "reason": "no fresh code arrived; resend once, "
                          "then poll for the newest message"}
    return {"action": "stop",
            "reason": "poll budget spent after the one resend"}


def code_request_plan(*, site, account_email, challenge_started_at):
    """The bounded plan the submission agent follows for one challenge."""
    started = _parse_dt(challenge_started_at)
    return {
        "site": site,
        "account_email": account_email,
        "challenge_started_at": started.isoformat() if started else None,
        "freshness_window_minutes": int(
            FRESHNESS_WINDOW.total_seconds() // 60),
        "poll_seconds": list(POLL_SECONDS),
        "max_resends": MAX_RESENDS,
        "max_polls_per_round": len(POLL_SECONDS),
        "max_rejections": 2,
        "newest_same_site_wins": True,
        "keep_tab_alive": True,
        "wait_for_approval": True,
        "store_code": False,
        "log_code": False,
        "stop_conditions": [
            "account lock or locked wording on the page",
            "rate limit or too many attempts wording",
            "code rejected twice",
            "password reset or account recovery wording",
            "CAPTCHA appears",
            "mailbox not connected for the account email",
        ],
    }


_CODE_VALUE = re.compile(
    r"(?i)\b(verification code|security code|one[- ]time code|otp|pin|code)"
    r"(\s*(?:is|:|=)?\s*)[A-Za-z0-9]{3,}(?:-[A-Za-z0-9]{3,})?\b")
_CODE_KEYS = {"code", "otp", "pin", "verification_code",
              "security_code", "one_time_code", "email_code_value"}


def redact_codes(text):
    """Strip anything code-shaped before text reaches a log or report."""
    cleaned = _CODE_VALUE.sub(r"\1\2[code redacted]", str(text or ""))
    return re.sub(r"\b\d{4,8}\b", "[code redacted]", cleaned)


def redact_mapping(value):
    """Deep-redact a stored payload: code fields dropped, text scrubbed.

    Server side guard for evidence, dispatch attempts and reasons, so
    a code an agent pasted into a report never reaches storage.
    """
    if isinstance(value, dict):
        return {key: redact_mapping(item)
                for key, item in value.items()
                if str(key).casefold() not in _CODE_KEYS}
    if isinstance(value, (list, tuple)):
        return [redact_mapping(item) for item in value]
    if isinstance(value, str):
        # Contextual only: evidence legitimately holds salaries, ids
        # and dates. Scrub strings that talk about a code; code-named
        # fields above are dropped whatever they hold.
        if re.search(r"(?i)\b(code|otp|pin|verification)\b", value):
            return redact_codes(value)
        return value
    return value


def submission_agent_instruction(site=None, account_email=None):
    """The mailbox step every submission dispatch carries, verbatim."""
    where = f" from {site}" if site else ""
    account = f" for {account_email}" if account_email else ""
    return (
        "Email verification code step: if the apply site asks for a "
        f"verification, security or one-time code{where} sent to the "
        f"user's email{account}, always go check the mailbox and "
        "acquire the code yourself. Do not stop, discard the role, "
        "or ask the user to paste it. Keep the same browser tab "
        "alive and on the challenge page while you fetch the code "
        "and while any approval card waits; never close, reload or "
        "navigate that tab, and never resend while approval is "
        "pending. Use only the newest fresh code for this exact "
        "site, account and challenge: same-site sender, sent after "
        "the challenge started, and no more than 15 minutes old "
        "when you type it. Read it through the protected "
        "verification-code path and type it straight into the form. "
        "Never log the code, never store it, never put it in "
        "evidence, screenshots or reports; name the site and message "
        "id only. Poll the mailbox with backoff (5, 10, 20, 30, "
        "60 seconds). If no fresh message arrives, use resend at "
        "most once, then poll again for the newest message. Stop "
        "at once on an account lock, a "
        "rate limit, a second rejection, a CAPTCHA, or any password "
        "reset or account recovery wording: those are never fetched "
        "or entered. Creating a portal account stays refused. If "
        "the mailbox for the account email is not connected, record "
        "that exact blocker and tell the user which mailbox to "
        "connect; do not guess a code from another account.")
