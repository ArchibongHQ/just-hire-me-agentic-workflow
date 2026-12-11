"""Find application confirmations and replies in a mailbox.

Evidence only: a message counts when it contains genuine confirmation
or reply wording AND names the company (and title, when given) being
checked. Rejection wording is reported as kind "rejection", never as
a confirmation. Nothing is inferred from a subject line alone.
"""

from __future__ import annotations

import re

from .parse import _header, body_text, dedupe_messages, email_date, message_id

_CONFIRMATION_PHRASES = (
    "we have received your application",
    "we received your application",
    "your application has been received",
    "your application was received",
    "application received",
    "thank you for applying",
    "thanks for applying",
    "your application has been submitted",
    "application successfully submitted",
    "successfully submitted your application",
    "we have your application",
)
_INTERVIEW_PHRASES = (
    "invite you to interview",
    "inviting you to interview",
    "schedule an interview",
    "schedule a call with our team",
    "move forward with an interview",
    "next step is an interview",
)
_REJECTION_PHRASES = (
    "not moving forward",
    "decided to pursue other candidates",
    "pursue other candidates",
    "will not be moving forward",
    "application was unsuccessful",
    "not selected for",
    "decided not to move forward",
    "other candidates whose experience",
)


def _norm(text):
    return re.sub(r"\s+", " ", (text or "").lower())


def _snippet(text, phrase):
    """The sentence containing the phrase, trimmed. Verbatim, capped."""
    flat = re.sub(r"\s+", " ", text).strip()
    index = flat.lower().find(phrase)
    if index < 0:
        return flat[:240]
    start = max(flat.rfind(". ", 0, index) + 2, 0)
    end = flat.find(". ", index)
    sentence = flat[start:end + 1] if end >= 0 else flat[start:]
    return sentence.strip()[:240]


def _classify(low_text):
    for kind, phrases in (
        ("rejection", _REJECTION_PHRASES),
        ("confirmation", _CONFIRMATION_PHRASES),
        ("interview_invite", _INTERVIEW_PHRASES),
    ):
        for phrase in phrases:
            if phrase in low_text:
                return kind, phrase
    return None, None


def _normalise_queries(queries):
    """Accept dicts {company, title}, (company, title) pairs, or names."""
    normalised = []
    for query in queries or []:
        if isinstance(query, dict):
            company = query.get("company") or ""
            title = query.get("title") or ""
        elif isinstance(query, (tuple, list)):
            company = query[0] if query else ""
            title = query[1] if len(query) > 1 else ""
        else:
            company, title = str(query), ""
        if company.strip():
            normalised.append((company.strip(), (title or "").strip()))
    return normalised


def check_confirmations_in_messages(messages, queries):
    """Search parsed messages for confirmations/replies to ``queries``.

    Returns evidence dicts:
        {company, title, kind, subject, date, snippet, message_id,
         sender}
    ``kind`` is "confirmation", "interview_invite", or "rejection".
    An empty query list returns [] rather than guessing what to match.
    """
    wanted = _normalise_queries(queries)
    if not wanted:
        return []
    evidence = []
    for msg in dedupe_messages(messages):
        subject = _header(msg, "Subject")
        text = body_text(msg)
        haystack = _norm(subject + "\n" + text + "\n" + _header(msg, "From"))
        kind, phrase = _classify(haystack)
        if kind is None:
            continue
        for company, title in wanted:
            if _norm(company) not in haystack:
                continue
            if title and _norm(title) not in haystack:
                continue
            arrived = email_date(msg)
            evidence.append({
                "company": company,
                "title": title or None,
                "kind": kind,
                "subject": subject,
                "date": arrived.isoformat() if arrived else None,
                "snippet": _snippet(subject + ". " + text, phrase),
                "message_id": message_id(msg),
                "sender": _header(msg, "From"),
            })
            break  # one evidence row per message
    return evidence
