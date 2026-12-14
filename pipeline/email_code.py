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
                        account_email=None):
    """Pick the one fresh code message for this challenge, by id only.

    Returns status found with message_id, not_found, or ambiguous.
    The code is never read or returned here. Stale messages, other
    senders, and messages for a different account never count. Two
    fresh candidates mean stop and resend once, never guess.
    """
    started = _parse_dt(challenge_started_at)
    if started is None:
        return {"status": "not_found",
                "reason": "challenge start time unknown"}
    fresh = []
    for message in messages or []:
        received = _parse_dt(message.get("received_at")
                             or message.get("date"))
        if received is None:
            continue
        if received < started - timedelta(minutes=2):
            continue  # sent before this challenge: stale
        if received > started + FRESHNESS_WINDOW:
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
    if len(fresh) > 1:
        return {"status": "ambiguous",
                "reason": f"{len(fresh)} fresh code messages; "
                          "resend once and use only the newest"}
    received, message = fresh[0]
    return {"status": "found", "message_id": message.get("id"),
            "received_at": received.isoformat()}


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


def redact_codes(text):
    """Strip anything code-shaped before text reaches a log or report."""
    return re.sub(r"\b\d{4,8}\b", "[code redacted]", str(text or ""))


def submission_agent_instruction(site=None, account_email=None):
    """The mailbox step every submission dispatch carries, verbatim."""
    where = f" from {site}" if site else ""
    account = f" for {account_email}" if account_email else ""
    return (
        "Email verification code step: if the apply site asks for a "
        f"verification, security or one-time code{where} sent to the "
        f"user's email{account}, always go check the mailbox and "
        "acquire the code yourself. Do not stop, discard the role, "
        "or ask the user to paste it. Use only the fresh code for "
        "this exact site, account and challenge, sent after the "
        "challenge started. Read it through the protected "
        "verification-code path and type it straight into the form. "
        "Never log the code, never store it, never put it in "
        "evidence, screenshots or reports; name the site and message "
        "id only. If no fresh message arrives, use resend at most "
        "once, then check again. Stop at once on an account lock, a "
        "rate limit, a second rejection, a CAPTCHA, or any password "
        "reset or account recovery wording: those are never fetched "
        "or entered. Creating a portal account stays refused. If "
        "the mailbox for the account email is not connected, record "
        "that exact blocker and tell the user which mailbox to "
        "connect; do not guess a code from another account.")
