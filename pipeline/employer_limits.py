"""Per-employer application limits, set by the user in config.

Some employers cap how many open applications one person may hold,
and pause new applications after a rejection. The user records
those rules once, for any employer, and every path that would move
a role forward checks them: auto approve, tailoring, and sending.

Config shape, stored under the ``employer_application_limits``
setting (a list, or an object holding that list):

    [{"employer": "Checkr", "max_open": 3, "window_days": 30,
      "rejection_pause_days": 30}]

That example reads: at most 3 open applications to that employer
inside a rolling 30 day window, and a 30 day pause after any
rejection from that employer. Open means receipted (a confirmation
receipt is recorded) and not rejected and not withdrawn. The
receipt date places an application inside or outside the window.

A blocked role is queued, never dropped. The decision carries a
plain label naming the employer, the open count, and the date the
role can move again. No config means no change in behaviour: the
guard only ever adds a block the user configured, and it never
loosens any other gate.

Pure functions over plain dicts. No network, no state.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

SETTING_KEY = "employer_application_limits"

# Legal suffixes stripped before comparing employer names, so
# "Checkr, Inc." and "Checkr" are the same employer.
_LEGAL_SUFFIXES = {
    "inc", "llc", "ltd", "limited", "corp", "corporation", "co",
    "company", "plc", "gmbh", "bv", "pty", "sarl", "sas",
}
_RULE_KEYS = {"employer", "max_open", "window_days",
              "rejection_pause_days"}
_REJECTED_WORDS = {"rejected", "rejection"}
_WITHDRAWN_WORDS = {"withdrawn", "withdrawal"}


@dataclass
class EmployerLimit:
    """One user configured rule for one employer."""

    employer: str
    max_open: int
    window_days: int
    rejection_pause_days: int

    def to_dict(self) -> dict:
        """Return the rule in its stored config shape."""
        return {"employer": self.employer, "max_open": self.max_open,
                "window_days": self.window_days,
                "rejection_pause_days": self.rejection_pause_days}


@dataclass
class EmployerLimitDecision:
    """Whether one role may move forward under the configured rules.

    ``allowed`` false always means queued with ``label``: the role
    stays where it is, with the employer, the open count, and the
    opening date named, until the window or the pause opens.
    """

    allowed: bool
    queued: bool = False
    employer: str = ""
    open_count: int = 0
    max_open: int | None = None
    window_days: int | None = None
    opens_on: str | None = None
    reasons: list = field(default_factory=list)
    label: str = ""

    def to_dict(self) -> dict:
        """Return the decision as plain data for logs and tools."""
        return {"allowed": self.allowed, "queued": self.queued,
                "employer": self.employer,
                "open_count": self.open_count,
                "max_open": self.max_open,
                "window_days": self.window_days,
                "opens_on": self.opens_on,
                "reasons": list(self.reasons), "label": self.label}


def _whole_number(value, name, minimum):
    """Validate one config number. Booleans are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"employer limit {name} must be a whole number, "
            f"got {value!r}")
    if value < minimum:
        raise ValueError(
            f"employer limit {name} must be at least {minimum}, "
            f"got {value}")
    return value


def parse_limits(config) -> list:
    """Parse and validate employer limit config.

    Accepts None, an empty list or object (no rules), a list of
    rules, or an object holding the list under
    ``employer_application_limits``. Anything else, and any rule
    with a blank employer, a negative count, a window under one
    day, or an unknown key, raises ValueError so a bad rule is
    refused at save time instead of silently never matching.
    """
    if config is None:
        return []
    if isinstance(config, dict):
        config = config.get(SETTING_KEY)
        if config is None:
            return []
    if not isinstance(config, (list, tuple)):
        raise ValueError(
            "employer_application_limits must be a list of rules")
    rules = []
    for entry in config:
        if not isinstance(entry, dict):
            raise ValueError(
                "each employer limit rule must be an object with "
                "employer, max_open, window_days and "
                "rejection_pause_days")
        unknown = sorted(set(entry) - _RULE_KEYS)
        if unknown:
            raise ValueError(
                f"unknown employer limit keys: {unknown}")
        employer = str(entry.get("employer") or "").strip()
        if not employer:
            raise ValueError("employer limit employer must not be blank")
        rules.append(EmployerLimit(
            employer=employer,
            max_open=_whole_number(entry.get("max_open"), "max_open", 0),
            window_days=_whole_number(
                entry.get("window_days"), "window_days", 1),
            rejection_pause_days=_whole_number(
                entry.get("rejection_pause_days"),
                "rejection_pause_days", 0),
        ))
    return rules


def normalise_employer(name) -> str:
    """Normalise an employer name for matching.

    Case, punctuation, extra spaces, and legal suffixes (Inc, LLC,
    Ltd, and friends) do not make a different employer. The rest
    must match exactly, so a similar name never matches by prefix.
    """
    words = re.findall(r"[a-z0-9]+", str(name or "").casefold())
    while words and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def _parse_date(value):
    """Parse a date or datetime value to a date, or return None."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _today(now):
    """Resolve the decision date. Tests pass ``now`` explicitly."""
    parsed = _parse_date(now)
    if parsed is not None:
        return parsed
    return datetime.now(timezone.utc).date()


def _first(record, *keys):
    """First non-empty value among ``keys`` in a plain dict record."""
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _status_words(record):
    """Outcome words a record carries, across every field that holds one.

    A real board records a rejection in different places depending
    on how it arrived: workflow stage, display status, or the
    latest word from the employer. All of them count.
    """
    words = set()
    for key in ("status", "workflow_stage", "display_status",
                "submission_outcome", "outcome"):
        value = str(record.get(key) or "").strip().casefold()
        if value:
            words.add(value.replace(" ", "_"))
    latest = str(record.get("latest_word") or "").casefold()
    if "rejection" in latest or "rejected" in latest:
        words.add("rejected")
    if "withdrawn" in latest or "withdrew" in latest:
        words.add("withdrawn")
    return words


def _receipt(record):
    """Return (receipted, receipt date) for one history record.

    Receipted means a confirmation receipt is recorded, on the job
    itself or in its submission evidence. The receipt date is the
    submission date when recorded. A receipt with no date still
    counts as open, because dropping it would undercount against
    the employer's cap; its opening date is then not recorded.
    """
    evidence = record.get("submission_evidence")
    if not isinstance(evidence, dict):
        evidence = {}
    receipt_text = _first(
        record, "confirmation_receipt", "confirmation_text",
        "receipt", "receipt_text") or _first(
        evidence, "confirmation_receipt", "confirmation_text",
        "receipt")
    if not str(receipt_text or "").strip():
        return False, None
    receipt_date = _parse_date(_first(
        record, "submitted_at", "applied_at", "receipt_at",
        "receipt_date") or _first(
        evidence, "submitted_at", "applied_at", "receipt_at"))
    return True, receipt_date


def _rejection_date(record):
    """Date of the recorded rejection, or None when not recorded."""
    return _parse_date(_first(
        record, "rejected_at", "rejection_date", "latest_word_date",
        "responded_at", "updated_at"))


def evaluate(config, job, history, *, now=None):
    """Decide whether ``job`` may move forward under the rules.

    ``config`` is the stored employer limit config (see
    ``parse_limits``). ``history`` is the user's application
    records as plain dicts; the candidate itself never counts.
    ``now`` is the decision date, defaulting to today in UTC.

    Returns an EmployerLimitDecision. No matching rule, including
    no config at all, allows the role with no change. A matching
    rule blocks when the open count inside the rolling window has
    reached ``max_open``, or when the latest rejection is still
    inside its pause. Both blocks queue the role with a label
    naming the employer, the open count, and the opening date.
    Invalid config raises ValueError; callers that must not crash
    on a hand-edited setting should treat that as a block.
    """
    rules = parse_limits(config)
    job = dict(job or {})
    company = str(_first(job, "company", "company_name", "employer")
                  or "")
    rule = next(
        (r for r in rules
         if normalise_employer(r.employer)
         and normalise_employer(r.employer)
         == normalise_employer(company)),
        None)
    if rule is None:
        return EmployerLimitDecision(allowed=True, employer=company)

    today = _today(now)
    window_start = today - timedelta(days=rule.window_days)
    open_dates = []
    undated_open = 0
    latest_rejection = None
    for record in history or []:
        if not isinstance(record, dict):
            continue
        if job.get("id") is not None and \
                str(record.get("id")) == str(job.get("id")):
            continue
        record_company = _first(
            record, "company", "company_name", "employer")
        if normalise_employer(record_company) != \
                normalise_employer(rule.employer):
            continue
        words = _status_words(record)
        if words & _REJECTED_WORDS:
            rejected_on = _rejection_date(record)
            if rejected_on is not None and (
                    latest_rejection is None
                    or rejected_on > latest_rejection):
                latest_rejection = rejected_on
            continue
        if words & _WITHDRAWN_WORDS:
            continue
        receipted, receipt_date = _receipt(record)
        if not receipted:
            continue
        if receipt_date is None:
            undated_open += 1
        elif window_start < receipt_date:
            open_dates.append(receipt_date)

    open_count = len(open_dates) + undated_open
    reasons = []
    openings = []

    if open_count >= rule.max_open:
        reasons.append("employer_limit_reached")
        # The role opens when enough receipts age out of the
        # window: the (open_count - max_open + 1)th oldest receipt
        # plus the window. Undated receipts have no opening date.
        excess = open_count - rule.max_open + 1
        dated = sorted(open_dates)
        if excess <= len(dated):
            openings.append(
                dated[excess - 1] + timedelta(days=rule.window_days))

    pause_end = None
    if rule.rejection_pause_days > 0 and latest_rejection is not None:
        pause_end = latest_rejection + timedelta(
            days=rule.rejection_pause_days)
        if today < pause_end:
            reasons.append("employer_rejection_pause")
            openings.append(pause_end)

    if not reasons:
        return EmployerLimitDecision(
            allowed=True, employer=rule.employer,
            open_count=open_count, max_open=rule.max_open,
            window_days=rule.window_days)

    opens_on = max(openings).isoformat() if openings else None
    opening_text = (f"opens {opens_on}" if opens_on
                    else "opening date not recorded")
    if "employer_rejection_pause" in reasons and \
            "employer_limit_reached" not in reasons:
        label = (
            f"Queued: employer pause for {rule.employer} after a "
            f"rejection on {latest_rejection.isoformat()}, "
            f"{open_count} open applications, {opening_text}")
    else:
        label = (
            f"Queued: employer limit for {rule.employer}, "
            f"{open_count} open applications in {rule.window_days} "
            f"days (max {rule.max_open}), {opening_text}")
        if "employer_rejection_pause" in reasons:
            label += (f"; also paused after a rejection on "
                      f"{latest_rejection.isoformat()}")
    return EmployerLimitDecision(
        allowed=False, queued=True, employer=rule.employer,
        open_count=open_count, max_open=rule.max_open,
        window_days=rule.window_days, opens_on=opens_on,
        reasons=reasons, label=label)
