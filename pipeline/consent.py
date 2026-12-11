"""Guarded auto-apply consent model and autonomy ladder.

Standing rules enforced here:

- Automation never approves silently. The default is L1 (approve-each)
  with auto-apply disabled.
- L2 and L3 exist only after explicit user opt-in, recorded with a
  confirmation timestamp and a user token. Only the token hash is kept.
- The pre-submission checklist is default-deny: a missing, partial, or
  failed checklist blocks any auto-apply, whatever the level.
- LinkedIn is hunt-only: an apply URL on linkedin.com is always denied.
- Every decision carries its approval basis so an audit trail can show
  exactly whose authority a submission relied on. Automation is never
  recorded as the approver.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from urllib.parse import urlparse

DEFAULT_MIN_FIT = 80
DEFAULT_DAILY_LIMIT = 5
MIN_DAILY_LIMIT = 1
MAX_DAILY_LIMIT = 20

# The 16 pre-submission checklist items (short names; see the rulebook
# for the full wording). Default-deny means every one must be present
# and passed.
CHECKLIST_ITEMS = (
    "role_approved_or_opted_in",
    "packet_approved_or_auto_mode",
    "resume_add_only_proof",
    "writing_plain",
    "cover_letter_correct_company_role",
    "contact_details_match_profile",
    "external_apply_page_only",
    "no_duplicate_application",
    "posting_still_open",
    "rate_caps_respected",
    "ats_basics_parseable",
    "eligibility_tag_present",
    "knockout_questions_checked",
    "salary_answer_from_rule",
    "anti_sameness_passed",
    "requirement_evidence_map_present",
)


class AutonomyLevel(str, Enum):
    """L1 approve-each (default), L2 auto-submit approved roles,
    L3 auto-apply within an explicit, bounded user opt-in."""

    L1 = "L1"
    L2 = "L2"
    L3 = "L3"

    @property
    def description(self) -> str:
        return {
            "L1": "Approve-each: the user approves every role and packet. "
                  "Automation never submits on its own.",
            "L2": "Auto-submit: automation may submit only roles the user "
                  "already approved individually, within the daily limit.",
            "L3": "Auto-apply: automation may apply to roles at or above "
                  "the minimum fit, within the daily limit, under the "
                  "user's recorded opt-in. The opt-in is the approval; "
                  "it is never inferred.",
        }[self.value]


def hash_token(token: str) -> str:
    """Hash a user token for storage. Plaintext tokens are never kept."""
    if not token or not str(token).strip():
        raise ValueError("token must be a non-empty string")
    return hashlib.sha256(str(token).encode("utf-8")).hexdigest()


def verify_token(token, expected_hash) -> bool:
    if not token or not expected_hash:
        return False
    return hmac.compare_digest(hash_token(str(token)), str(expected_hash))


def generate_user_token() -> str:
    """Generate a token to show the user once; store only its hash."""
    return secrets.token_urlsafe(32)


def _parse_dt(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def is_linkedin_url(url) -> bool:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


@dataclass
class AutoApplyConsent:
    """Consent record. Disabled and L1 until the user opts in."""

    enabled: bool = False
    level: AutonomyLevel = AutonomyLevel.L1
    min_fit: float = DEFAULT_MIN_FIT
    daily_limit: int = DEFAULT_DAILY_LIMIT
    confirmation_timestamp: str | None = None
    token_hash: str | None = None
    expires_at: str | None = None
    scope_note: str = ""

    def __post_init__(self):
        self.level = AutonomyLevel(self.level)
        if not 0 <= float(self.min_fit) <= 100:
            raise ValueError("min_fit must be between 0 and 100")
        if not MIN_DAILY_LIMIT <= int(self.daily_limit) <= MAX_DAILY_LIMIT:
            raise ValueError(
                f"daily_limit must be between {MIN_DAILY_LIMIT} and "
                f"{MAX_DAILY_LIMIT}")
        self.daily_limit = int(self.daily_limit)
        self.min_fit = float(self.min_fit)

    @classmethod
    def opt_in(cls, *, level, token, confirmation_timestamp,
               explicit_user_opt_in=False, min_fit=DEFAULT_MIN_FIT,
               daily_limit=DEFAULT_DAILY_LIMIT, expires_at=None,
               scope_note=""):
        """Record an explicit user opt-in to L2 or L3.

        Refuses (ValueError) without an explicit opt-in flag, a token,
        and a confirmation timestamp. There is no silent path here.
        """
        level = AutonomyLevel(level)
        if level is AutonomyLevel.L1:
            raise ValueError("L1 is the default and needs no opt-in; "
                             "auto-apply stays disabled")
        if explicit_user_opt_in is not True:
            raise ValueError("L2/L3 require explicit user opt-in")
        if not token or len(str(token)) < 8:
            raise ValueError("L2/L3 require a user token (min 8 chars)")
        confirmed = _parse_dt(confirmation_timestamp)
        if confirmed is None:
            raise ValueError("L2/L3 require a confirmation timestamp")
        if confirmed > datetime.now(timezone.utc):
            raise ValueError("confirmation timestamp is in the future")
        return cls(
            enabled=True, level=level, min_fit=min_fit,
            daily_limit=daily_limit,
            confirmation_timestamp=confirmed.isoformat(),
            token_hash=hash_token(str(token)),
            expires_at=_parse_dt(expires_at).isoformat() if expires_at else None,
            scope_note=scope_note,
        )

    def revoke(self) -> "AutoApplyConsent":
        """Return a disabled L1 consent. Revocation needs no token:
        turning automation off is always allowed."""
        return AutoApplyConsent(min_fit=self.min_fit,
                                daily_limit=self.daily_limit)

    def to_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "level": self.level.value,
            "level_description": self.level.description,
            "min_fit": self.min_fit,
            "daily_limit": self.daily_limit,
            "confirmation_timestamp": self.confirmation_timestamp,
            "token_hash": self.token_hash,
            "expires_at": self.expires_at,
            "scope_note": self.scope_note,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "AutoApplyConsent":
        data = dict(data or {})
        data.pop("level_description", None)
        return cls(**data)


def checklist_verdict(checklist) -> tuple[bool, list[str]]:
    """Default-deny checklist check.

    Accepts {item: bool}, {"items": [{"item"/"name", "passed"}]}, or a
    list of such dicts / (name, passed) pairs. Anything missing,
    unknown-shaped, or failed denies.
    """
    seen: dict[str, bool] = {}
    if isinstance(checklist, dict) and "items" in checklist:
        checklist = checklist["items"]
    if isinstance(checklist, dict):
        seen = {str(k): v is True for k, v in checklist.items()}
    elif isinstance(checklist, (list, tuple)):
        for entry in checklist:
            if isinstance(entry, dict):
                name = entry.get("item") or entry.get("name")
                passed = entry.get("passed")
                if passed is None and entry.get("status") is not None:
                    passed = str(entry["status"]).lower() in (
                        "pass", "passed", "ok", "true")
                if name is not None:
                    seen[str(name)] = passed is True
            elif isinstance(entry, (list, tuple)) and len(entry) == 2:
                seen[str(entry[0])] = entry[1] is True
    reasons = []
    for item in CHECKLIST_ITEMS:
        if item not in seen:
            reasons.append(f"checklist_missing:{item}")
        elif not seen[item]:
            reasons.append(f"checklist_failed:{item}")
    return (not reasons), reasons


@dataclass
class AutoApplyDecision:
    allowed: bool
    level: str
    reasons: list[str] = field(default_factory=list)
    approval_basis: str = "none"
    decided_by: str = "automation_gate"
    requires_user_action: bool = True

    def to_dict(self) -> dict:
        return {
            "allowed": self.allowed,
            "level": self.level,
            "reasons": list(self.reasons),
            "approval_basis": self.approval_basis,
            "decided_by": self.decided_by,
            "requires_user_action": self.requires_user_action,
        }


def evaluate_auto_apply(consent: AutoApplyConsent, candidate: dict,
                        checklist, *, presented_token=None,
                        submissions_today: int = 0, now=None
                        ) -> AutoApplyDecision:
    """Decide whether automation may submit ``candidate`` right now.

    ``candidate`` keys: fit_score, apply_url, user_approved (bool),
    duplicate (bool). Every failed condition adds a named reason; the
    decision is allowed only with zero reasons. An allowed decision
    names its approval basis (``user_approved_role`` for L2,
    ``user_opt_in`` for L3) — never "automation".
    """
    now_dt = _parse_dt(now) or datetime.now(timezone.utc)
    candidate = candidate or {}
    reasons: list[str] = []

    if is_linkedin_url(candidate.get("apply_url")):
        reasons.append("linkedin_hunt_only")
    if candidate.get("duplicate"):
        reasons.append("duplicate_application")

    ok, checklist_reasons = checklist_verdict(checklist)
    if not ok:
        reasons.extend(checklist_reasons)

    if consent is None or not consent.enabled:
        reasons.append("auto_apply_disabled")
        level = AutonomyLevel.L1
    else:
        level = consent.level
        if level is AutonomyLevel.L1:
            reasons.append("level_l1_approve_each")
        if not consent.confirmation_timestamp:
            reasons.append("missing_confirmation_timestamp")
        if consent.expires_at and _parse_dt(consent.expires_at) <= now_dt:
            reasons.append("consent_expired")
        if not verify_token(presented_token, consent.token_hash):
            reasons.append("user_token_missing_or_invalid")
        fit = candidate.get("fit_score")
        if fit is None:
            reasons.append("fit_score_missing")
        elif float(fit) < consent.min_fit:
            reasons.append(
                f"fit_below_minimum:{float(fit):g}<{consent.min_fit:g}")
        if int(submissions_today) >= consent.daily_limit:
            reasons.append("daily_limit_reached")
        if level is AutonomyLevel.L2 and not candidate.get("user_approved"):
            reasons.append("l2_requires_user_approved_role")

    allowed = not reasons
    basis = "none"
    if allowed:
        basis = ("user_approved_role" if level is AutonomyLevel.L2
                 else "user_opt_in")
    return AutoApplyDecision(
        allowed=allowed, level=level.value, reasons=reasons,
        approval_basis=basis,
        decided_by="user" if allowed else "automation_gate",
        requires_user_action=not allowed,
    )
