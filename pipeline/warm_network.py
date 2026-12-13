"""Monthly warm-network drafts. Draft only, user approves and sends.

Contacts enter only when verified or supplied by the user. A guessed
contact never gets a draft. There is no send function here on
purpose: sending is the user's act, outside this module.
"""
from datetime import date


def _eligible(contact):
    return bool(contact.get("verified")
                or contact.get("source") == "user_supplied")


def monthly_drafts(contacts, profile=None):
    profile = profile or {}
    sender = profile.get("name") or "I"
    drafts = []
    for contact in contacts or []:
        if not _eligible(contact) or not contact.get("name"):
            continue
        first = str(contact["name"]).split()[0]
        company = contact.get("company") or "your team"
        drafts.append({
            "contact": contact["name"],
            "company": contact.get("company"),
            "group": contact.get("group"),
            "status": "draft_awaiting_user",
            "sent": False,
            "subject": f"Catching up, and a question about {company}",
            "body": (
                f"Hi {first},\n\n"
                f"It has been a while. {sender} here. I am exploring "
                f"my next product role and {company} is on my list. "
                "Would you be open to a short chat about the team "
                "and where product help is most needed? No ask "
                "beyond that.\n\nThanks either way."),
        })
    return drafts


def warm_network_due(last_run, today=None):
    """True once per calendar month."""
    today = today or date.today()
    if not last_run:
        return True
    try:
        last = date.fromisoformat(str(last_run)[:10])
    except ValueError:
        return True
    return (last.year, last.month) != (today.year, today.month)
