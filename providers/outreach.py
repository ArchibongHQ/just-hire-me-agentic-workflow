"""Exec post research aggregation and quote-tied outreach drafts.

Two jobs, both read-only with respect to the outside world:

1. ``aggregate_posts`` applies the 90-day rule to post items from any
   lane: recent items are listed, company news is labelled and kept
   apart from the person's own words, a do-not-contact flag is carried
   through, and when nothing falls inside 90 days that is stated
   plainly with the newest dated item shown instead.
2. ``generate_draft`` writes a short email that ties the user's own
   experience bullets to a dated, linked quote from the exec. It
   refuses -- it does not improvise -- when the quote, its date, or
   its link is missing, when the item is company news rather than the
   person's words, or when the person is flagged do-not-contact.

DRAFTS ONLY. This module has no send function, no mail transport, and
no network code. A draft becomes "ready" only when the user approves
it explicitly, and ready means ready for the user to send themselves.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

try:  # Sibling-owned base module; fall back until it lands.
    from providers.base import ExecPerson, PostItem  # noqa: F401
except Exception:  # pragma: no cover - exercised only pre-base
    try:
        from .base import ExecPerson, PostItem  # noqa: F401
    except Exception:

        @dataclass
        class PostItem:  # local fallback, same field contract
            kind: str
            title: str
            url: str
            date: object = None
            quote: str = ""
            provider: str = ""
            tier: str = ""

        @dataclass
        class ExecPerson:  # local fallback
            name: str
            title: str = ""
            company: str = ""
            linkedin_url: str = ""
            email: str = ""
            do_not_contact: bool = False


WINDOW_DAYS = 90

def _writing_pass(text, kind="prose", master=None):
    """Mandatory humanizer plus unslop pass. U+2014 count ends at zero."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master)

COMPANY_NEWS_LABEL = "company news (not the person's own words)"

# Stock phrases the plain register bans from generated text.
STOCK_PHRASES = (
    "i hope this email finds you well", "hope you're well",
    "i wanted to reach out", "reaching out", "touch base",
    "circle back", "synergy", "leverage", "game-changer",
    "game changer", "passionate about", "excited to", "delighted to",
    "thrilled to", "at the end of the day", "move the needle",
    "low-hanging fruit", "best-in-class", "world-class",
    "cutting-edge", "disruptive", "rockstar", "ninja", "guru",
    "i would love to pick your brain", "quick question",
    "just following up", "per my last email",
)


class DraftRefused(ValueError):
    """A draft was refused rather than fabricated or forced."""


class MissingEvidenceError(DraftRefused):
    """Quote, date, or link is missing; no draft without evidence."""


class DoNotContactError(DraftRefused):
    """The person is flagged do-not-contact; drafting is blocked."""


def _parse_date(value):
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y",
                "%b %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _name_of(person):
    if isinstance(person, str):
        return person.strip()
    for attr in ("name", "full_name", "display_name"):
        value = getattr(person, attr, "")
        if value:
            return str(value).strip()
    return ""


def _flag(person, explicit):
    if explicit is not None:
        return bool(explicit)
    for attr in ("do_not_contact", "do_not_contact_flag", "dnc"):
        if getattr(person, attr, None):
            return True
    return False


def _is_company_news(item, person_name, company):
    if getattr(item, "kind", "") == "company_news":
        return True
    if not company:
        return False
    blob = f"{getattr(item, 'title', '')} {getattr(item, 'quote', '')}"
    return company.lower() in blob.lower() and \
        person_name.lower() not in blob.lower()


def _item_dict(item, label=""):
    when = _parse_date(getattr(item, "date", None))
    return {
        "kind": getattr(item, "kind", ""),
        "title": getattr(item, "title", ""),
        "url": getattr(item, "url", ""),
        "date": when.isoformat() if when else None,
        "quote": getattr(item, "quote", ""),
        "provider": getattr(item, "provider", ""),
        "tier": getattr(item, "tier", ""),
        "label": label,
    }


@dataclass
class ResearchReport:
    """90-day post research for one exec, honestly labelled."""

    person_name: str
    company: str = ""
    window_days: int = WINDOW_DAYS
    recent: list = field(default_factory=list)        # own words, in window
    company_news: list = field(default_factory=list)  # labelled, apart
    newest: object = None                             # newest dated item
    has_recent: bool = False
    statement: str = ""
    do_not_contact: bool = False

    def to_dict(self):
        return {
            "person_name": self.person_name,
            "company": self.company,
            "window_days": self.window_days,
            "has_recent": self.has_recent,
            "statement": self.statement,
            "do_not_contact": self.do_not_contact,
            "recent": [_item_dict(i) for i in self.recent],
            "company_news": [_item_dict(i, COMPANY_NEWS_LABEL)
                             for i in self.company_news],
            "newest": _item_dict(self.newest) if self.newest else None,
        }


def aggregate_posts(person, items, now=None, window_days=WINDOW_DAYS,
                    company="", do_not_contact=None):
    """Apply the 90-day rule; state plainly when nothing is recent."""
    name = _name_of(person)
    company = company or str(getattr(person, "company", "") or "")
    flagged = _flag(person, do_not_contact)
    today = _parse_date(now) or datetime.now(timezone.utc).date()
    since = today - timedelta(days=int(window_days))

    dated, company_news = [], []
    for item in items or []:
        when = _parse_date(getattr(item, "date", None))
        if when is None:
            continue  # undated items prove nothing about recency
        if _is_company_news(item, name, company):
            if when >= since:
                company_news.append(item)
        else:
            dated.append(item)
    dated.sort(key=lambda i: _parse_date(i.date), reverse=True)
    company_news.sort(key=lambda i: _parse_date(i.date), reverse=True)
    recent = [i for i in dated if _parse_date(i.date) >= since]
    newest = dated[0] if dated else None

    if recent:
        statement = (f"{len(recent)} public post(s) from {name} in the "
                     f"last {window_days} days. Newest: "
                     f"{_parse_date(newest.date).isoformat()}.")
    elif newest is not None:
        statement = (f"No public posts from {name} in the last "
                     f"{window_days} days. Newest dated post found: "
                     f"\"{newest.title}\" on "
                     f"{_parse_date(newest.date).isoformat()} "
                     f"({newest.url}).")
    else:
        statement = (f"No public posts from {name} in the last "
                     f"{window_days} days. No dated public post was "
                     f"found at all.")
    if company_news:
        statement += (f" {len(company_news)} item(s) are "
                      f"{COMPANY_NEWS_LABEL}.")
    if flagged:
        statement += " This person is flagged do-not-contact."

    return ResearchReport(
        person_name=name, company=company, window_days=int(window_days),
        recent=recent, company_news=company_news, newest=newest,
        has_recent=bool(recent), statement=statement,
        do_not_contact=flagged)


@dataclass
class Draft:
    """An outreach draft. It cannot send itself; nothing here can."""

    subject: str
    body: str
    person_name: str
    evidence: dict
    company: str = ""
    role_title: str = ""
    status: str = "draft"  # draft -> ready_for_user_to_send
    user_approved: bool = False

    @property
    def ready(self):
        return self.status == "ready_for_user_to_send" \
            and self.user_approved

    def mark_ready(self, user_approved=False):
        """Mark ready only on explicit user approval. Sends nothing."""
        if not user_approved:
            raise DraftRefused(
                "a draft is marked ready only when the user approves "
                "it explicitly; it stays a draft until then")
        self.user_approved = True
        self.status = "ready_for_user_to_send"
        return self

    def to_dict(self):
        return {
            "subject": self.subject,
            "body": self.body,
            "person_name": self.person_name,
            "company": self.company,
            "role_title": self.role_title,
            "evidence": dict(self.evidence),
            "status": self.status,
            "user_approved": self.user_approved,
            "ready": self.ready,
            "drafts_only": True,
        }


def approve_draft(draft, user_approved=False):
    """Functional form of ``Draft.mark_ready``; sends nothing."""
    return draft.mark_ready(user_approved=user_approved)


def _clean_bullet(text):
    text = re.sub(r"\s+", " ", str(text or "")).strip(" -\u2022\t")
    return text.rstrip(".") + "." if text else ""


def _quote_excerpt(quote, limit=240):
    quote = re.sub(r"\s+", " ", str(quote)).strip().strip('"')
    if len(quote) <= limit:
        return quote
    return quote[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."


def check_plain_register(text):
    """Stock phrases present in ``text`` (empty list means clean)."""
    low = f" {str(text).lower()} "
    return [phrase for phrase in STOCK_PHRASES if phrase in low]


def generate_draft(person, post, experience_bullets, role_title="",
                   company="", user_name="", do_not_contact=None):
    """Short email tying user experience to a dated, linked quote.

    Refuses without quote + date + link, on company news, on a
    do-not-contact flag, or with no experience bullets to tie in.
    The result is a draft; the user approves and sends it themselves.
    """
    name = _name_of(person)
    if not name:
        raise DraftRefused("the exec's name is required for a draft")
    if _flag(person, do_not_contact):
        raise DoNotContactError(
            f"{name} is flagged do-not-contact; no draft was made")
    if post is None or getattr(post, "kind", "") == "company_news":
        raise DraftRefused(
            "company news is not the person's own words; a draft "
            "needs a post the person actually wrote or said")
    quote = re.sub(r"\s+", " ", str(getattr(post, "quote", "")
                                     or "")).strip()
    when = _parse_date(getattr(post, "date", None))
    url = str(getattr(post, "url", "") or "").strip()
    missing = [label for label, value in
               (("quote", quote), ("date", when), ("link", url))
               if not value]
    if missing:
        raise MissingEvidenceError(
            "refusing to draft without evidence; missing: "
            + ", ".join(missing))
    if not re.match(r"^https?://\S+$", url):
        raise MissingEvidenceError(
            f"the evidence link is not a usable URL: {url!r}")
    bullets = [_clean_bullet(b) for b in (experience_bullets or [])]
    bullets = [b for b in bullets if b][:2]
    if not bullets:
        raise DraftRefused(
            "at least one experience bullet from the user is required; "
            "experience is never invented")

    company = company or str(getattr(person, "company", "") or "")
    first_name = name.split()[0]
    said_on = when.strftime("%d %B %Y").lstrip("0")
    title = re.sub(r"\s+", " ", str(getattr(post, "title", "")
                                     or "")).strip()
    subject = f"Your {said_on} post" + (f": {title[:60]}" if title else "")

    lines = [
        f"Hi {first_name},",
        "",
        f"On {said_on}, you wrote: \"{_quote_excerpt(quote)}\"",
        "",
        "That point matches work I have done:",
    ]
    lines += [f"- {bullet}" for bullet in bullets]
    lines.append("")
    if role_title and company:
        lines.append(f"I am applying for the {role_title} role at "
                     f"{company}. Your post is one reason I applied.")
    elif role_title:
        lines.append(f"I am applying for the {role_title} role. "
                     f"Your post is one reason I applied.")
    elif company:
        lines.append(f"I am applying to {company}. Your post is one "
                     f"reason I applied.")
    else:
        lines.append("I would value a short reply if the timing fits.")
    lines += [
        "",
        f"Source: {url}",
        "",
        "Thanks,",
        user_name.strip() if user_name else "[Your name]",
    ]
    body = "\n".join(lines)
    # Mandatory writing pass: humanizer plus unslop, U+2014 zero.
    # Quote punctuation is normalised in the draft; the evidence
    # record below keeps the original quote for checking.
    body = _writing_pass(body, kind="prose")["text"]
    subject = _writing_pass(subject, kind="ui")["text"]
    # Generated framing must stay plain; user bullets and the quote
    # are the user's/exec's own words and are not rewritten.
    framing = body
    for bullet in bullets:
        framing = framing.replace(bullet, "")
    framing = framing.replace(_quote_excerpt(quote), "")
    hits = check_plain_register(framing)
    if hits:  # pragma: no cover - template guard
        raise DraftRefused(f"draft failed the plain-register check: {hits}")

    return Draft(
        subject=subject, body=body, person_name=name, company=company,
        role_title=role_title,
        evidence={
            "quote": quote,
            "date": when.isoformat(),
            "url": url,
            "kind": getattr(post, "kind", ""),
            "provider": getattr(post, "provider", ""),
            "tier": getattr(post, "tier", ""),
        })
