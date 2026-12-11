"""People-search provider interface + query type.

Targeting model: for a company + role, find the likely hiring manager
and a VP/C-level owner, each with an ownership-confidence score that is
shown to the user. Verified work email is a separate step. Drafts are
always user-approved; ``do_not_contact`` hard-blocks drafting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol, runtime_checkable

from .base import ExecPerson

# Function keywords -> canonical function label (data, extend freely).
FUNCTION_KEYWORDS: dict = {
    "product": ("product",),
    "engineering": ("engineering", "software", "developer", "platform"),
    "data": ("data", "analytics", "machine learning", "ml", "ai"),
    "design": ("design", "ux", "ui"),
    "marketing": ("marketing", "growth", "brand"),
    "sales": ("sales", "revenue", "account executive"),
    "operations": ("operations", "ops", "supply chain"),
    "finance": ("finance", "accounting"),
    "human_resources": ("people", "human resources", "talent", "recruiting"),
    "customer_success": ("customer success", "support"),
    "legal": ("legal", "counsel"),
    "research": ("research", "science"),
}


def infer_function(role_title: str) -> Optional[str]:
    text = (role_title or "").lower()
    for function, keywords in FUNCTION_KEYWORDS.items():
        if any(keyword in text for keyword in keywords):
            return function
    return None


def infer_role_kind(title: str) -> str:
    """Classify a job title into the targeting model."""
    text = f" {(title or '').lower()} "
    if any(word in text for word in ("founder", "co-founder", "cofounder",
                                     "owner")):
        return "founder"
    if any(word in text for word in (
            "chief", " ceo", " cto", " cpo", " coo", " cfo", " vp ",
            "vice president", "svp", "evp", "head of")):
        return "vp_clevel"
    if any(word in text for word in ("director", "manager", "lead",
                                     "principal")):
        return "hiring_manager"
    return "other"


@dataclass
class PeopleQuery:
    company: str = ""
    company_domain: Optional[str] = None
    role_title: str = ""                 # the role being hired for
    function: Optional[str] = None       # inferred from role_title if unset
    titles: tuple = field(default_factory=tuple)   # explicit title filters
    seniority: tuple = field(default_factory=tuple)
    limit: int = 10
    do_not_contact: tuple = field(default_factory=tuple)  # names/emails/urls

    def __post_init__(self):
        if isinstance(self.titles, str):
            self.titles = (self.titles,)
        if isinstance(self.seniority, str):
            self.seniority = (self.seniority,)
        if isinstance(self.do_not_contact, str):
            self.do_not_contact = (self.do_not_contact,)
        self.limit = max(1, min(int(self.limit or 10), 100))
        if not self.function:
            self.function = infer_function(self.role_title)


def apply_do_not_contact(people: list, blocked) -> list:
    """Flag (never silently drop) people on the do-not-contact list."""
    blocked_set = {str(b).strip().lower() for b in (blocked or ()) if b}
    for person in people:
        keys = {str(v).strip().lower() for v in
                (person.name, person.email, person.linkedin_url) if v}
        if keys & blocked_set:
            person.do_not_contact = True
    return people


@runtime_checkable
class PeopleProvider(Protocol):
    """Adapter contract for exec finding + verified email."""

    provider_id: str
    tier: str
    cost_rank: int

    def find_execs(self, query: PeopleQuery) -> list:  # list[ExecPerson]
        ...

    def verified_email(self, person: ExecPerson) -> ExecPerson:
        """Return the person with email + verification state filled in.
        ``email_verified`` is True only when the provider verified the
        address as deliverable."""
        ...
