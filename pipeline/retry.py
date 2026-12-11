"""Retry policy: at most once, and only for transient failures.

Never retried: CAPTCHA, login/account gates, LinkedIn, checklist or
consent refusals, duplicates, unknown/sensitive questions, and any
outcome that needs the user. Retrying those cannot help and can harm
(rate caps, duplicate applications, account flags).
"""

from __future__ import annotations

from dataclasses import dataclass

MAX_RETRIES = 1

_RETRYABLE_OUTCOMES = {"failed"}
_RETRYABLE_HINTS = ("timeout", "timed out", "network", "connection",
                    "temporarily", "503", "502", "rate_cap",
                    "no result", "deadline")
_NEVER_HINTS = ("captcha", "login", "sign in", "linkedin", "checklist",
                "consent", "duplicate", "sensitive", "unknown question",
                "needs_user", "handoff")


@dataclass
class RetryDecision:
    should_retry: bool
    reason: str
    backoff_seconds: int = 0
    retries_used: int = 0
    max_retries: int = MAX_RETRIES

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def decide_retry(outcome, *, blocked_reason="", retries_used=0,
                 max_retries=MAX_RETRIES) -> RetryDecision:
    max_retries = min(int(max_retries), MAX_RETRIES)
    text = f"{outcome} {blocked_reason}".casefold()
    if retries_used >= max_retries:
        return RetryDecision(False, "retry budget exhausted (once only)",
                             retries_used=retries_used,
                             max_retries=max_retries)
    if any(hint in text for hint in _NEVER_HINTS):
        return RetryDecision(False, "outcome needs the user or is a hard "
                                    "gate; never retried",
                             retries_used=retries_used,
                             max_retries=max_retries)
    if outcome == "blocked_rate_cap":
        return RetryDecision(True, "rate cap: one retry after backoff",
                             backoff_seconds=3600,
                             retries_used=retries_used,
                             max_retries=max_retries)
    if outcome in _RETRYABLE_OUTCOMES and any(
            hint in text for hint in _RETRYABLE_HINTS):
        return RetryDecision(True, "transient failure: one retry allowed",
                             backoff_seconds=300,
                             retries_used=retries_used,
                             max_retries=max_retries)
    return RetryDecision(False, "not a transient failure; no retry",
                         retries_used=retries_used, max_retries=max_retries)
