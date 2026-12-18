"""Tiered submission: clean / conditional / handoff, plus handoff packets.

- clean: a known, form-friendly ATS shape (Greenhouse, Lever, Ashby,
  Workable: all public apply forms). Automation may submit an
  approved packet after preflight passes. Workable was parked as a
  manual handoff tier until v0.4.6; that was wrong, it routes like
  the other clean ATSs, with caps, CAPTCHA and account walls still
  stopping the run; that handoff outcome discards the role.
- conditional: known but fiddly (multi-step, account walls, custom
  widgets). Automation may try only with the user watching, and any
  preflight blocker upgrades it to handoff.
- handoff: a human would have to submit by hand. Unknown sites,
  CAPTCHA/auth/vision-only pages, and anything with a preflight
  blocker land here. A handoff submission outcome discards the role
  (see handoff_discard): out of every active queue, reason kept in
  the tracker and digest, never resubmitted, never parked. The
  handoff packet below is the kept record, not a manual queue.
  LinkedIn stays hunt-only: the hunt looks for the external apply
  page; nothing is ever submitted inside LinkedIn.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlparse

from .audit import strip_secrets
from .consent import is_linkedin_url
from .greenhouse_allowlist import greenhouse_verdict, looks_like_greenhouse

# Registrable host suffix -> (ATS name, tier). A host matches only
# when it equals the suffix or ends with "." + suffix, so a lookalike
# such as lever.co.evil.example or evil-lever.co never counts as the
# ATS it imitates (row 51, generalised past Greenhouse). Personio,
# SuccessFactors and Indeed run on regional domains, so their
# entries carry the known regional suffixes explicitly.
TIER_TABLE = (
    ("greenhouse.io", "Greenhouse", "clean"),
    ("lever.co", "Lever", "clean"),
    ("ashbyhq.com", "Ashby", "clean"),
    ("workable.com", "Workable", "clean"),
    ("smartrecruiters.com", "SmartRecruiters", "conditional"),
    ("recruitee.com", "Recruitee", "conditional"),
    ("personio.com", "Personio", "conditional"),
    ("personio.de", "Personio", "conditional"),
    ("breezy.hr", "Breezy", "conditional"),
    ("myworkdayjobs.com", "Workday", "conditional"),
    ("workday.com", "Workday", "conditional"),
    ("icims.com", "iCIMS", "conditional"),
    ("taleo.net", "Taleo", "conditional"),
    ("successfactors.com", "SuccessFactors", "conditional"),
    ("successfactors.eu", "SuccessFactors", "conditional"),
    ("indeed.com", "Indeed", "handoff"),
    ("indeed.co.uk", "Indeed", "handoff"),
    ("indeed.ca", "Indeed", "handoff"),
    ("indeed.com.au", "Indeed", "handoff"),
    ("linkedin.com", "LinkedIn", "handoff"),
)


def _host_matches(host, suffix):
    return host == suffix or host.endswith("." + suffix)

TIERS = ("clean", "conditional", "handoff")


@dataclass
class TierDecision:
    tier: str
    ats: str | None
    reasons: list[str] = field(default_factory=list)
    requires_user: bool = False

    def to_dict(self) -> dict:
        return {"tier": self.tier, "ats": self.ats,
                "reasons": list(self.reasons),
                "requires_user": self.requires_user}


def classify_submission(apply_url, *, ats_name=None,
                        preflight_blockers=None, company=None,
                        embedded_hosts=None) -> TierDecision:
    host = (urlparse(str(apply_url or "")).hostname or "").casefold()
    reasons: list[str] = []
    tier, ats = "handoff", ats_name
    if is_linkedin_url(apply_url):
        return TierDecision("handoff", "LinkedIn",
                            ["linkedin_hunt_only"], requires_user=True)
    # Exact-host allowlist before the fragment table: a host that
    # merely contains "greenhouse" is a lookalike, never clean.
    verdict = greenhouse_verdict(apply_url, company=company,
                                 embedded_hosts=embedded_hosts)
    if verdict["allowed"]:
        tier, ats = "clean", "Greenhouse"
        reasons.append("known_ats:Greenhouse")
        reasons.append("greenhouse_exact_host_allowed")
    elif looks_like_greenhouse(apply_url):
        return TierDecision(
            "handoff", "Greenhouse",
            ["greenhouse_lookalike_refused", verdict["reason"]],
            requires_user=True)
    for suffix, name, table_tier in (() if tier == "clean" else TIER_TABLE):
        if _host_matches(host, suffix):
            ats, tier = name, table_tier
            reasons.append(f"known_ats:{name}")
            break
    else:
        if tier == "clean":
            pass
        elif ats_name:
            tier = "conditional"
            reasons.append(f"named_ats_unknown_host:{ats_name}")
        else:
            reasons.append("unknown_site_default_handoff")
    blockers = [b.get("code", str(b)) if isinstance(b, dict) else str(b)
                for b in (preflight_blockers or [])]
    if blockers:
        tier = "handoff"
        reasons.extend(f"preflight_blocker:{code}" for code in blockers)
    return TierDecision(tier, ats, reasons,
                        requires_user=tier != "clean")


def build_handoff_packet(job: dict, *, packet_files=None, answers=None,
                         unknown_questions=None, checklist=None,
                         blockers=None, tier_decision=None) -> dict:
    """The kept record for a discarded needs-handoff role.

    Known answers are listed verbatim; unknown questions are named as
    unknown. Secrets are stripped. Returns {"packet": dict,
    "markdown": str}.
    """
    job = strip_secrets(job or {})
    packet = {
        "job_id": job.get("id", job.get("job_id")),
        "title": job.get("title"), "company": job.get("company"),
        "apply_url": job.get("apply_url") or job.get("job_url"),
        "tier": (tier_decision.tier if tier_decision else "handoff"),
        "packet_files": dict(packet_files or {}),
        "known_answers": dict(answers or {}),
        "unknown_questions": list(unknown_questions or []),
        "checklist": checklist,
        "blockers": list(blockers or []),
        "requires_user": True,
    }
    lines = [
        f"# Handoff: {packet['title'] or 'Role'} at "
        f"{packet['company'] or 'company'}",
        "",
        f"- Apply page: {packet['apply_url'] or 'not recorded'}",
        f"- Tier: {packet['tier']} (needs handoff; role discarded, "
        "record kept, never resubmitted)",
        "",
        "## Files to upload",
    ]
    if packet["packet_files"]:
        lines += [f"- {kind}: {path}"
                  for kind, path in packet["packet_files"].items()]
    else:
        lines.append("- None recorded.")
    lines += ["", "## Approved answers (use verbatim)"]
    if packet["known_answers"]:
        lines += [f"- {q} -> {a}" for q, a in packet["known_answers"].items()]
    else:
        lines.append("- None recorded.")
    lines += ["", "## Questions only you can answer"]
    if packet["unknown_questions"]:
        lines += [f"- {q}" for q in packet["unknown_questions"]]
    else:
        lines.append("- None recorded.")
    if packet["blockers"]:
        lines += ["", "## Why automation stopped"]
        for blocker in packet["blockers"]:
            if isinstance(blocker, dict):
                lines.append(f"- {blocker.get('code')}: "
                             f"{blocker.get('detail', '')}")
            else:
                lines.append(f"- {blocker}")
    lines += [
        "", "## Steps",
        "1. Open the apply page and confirm it is the right role.",
        "2. Upload the files above; paste answers verbatim.",
        "3. Answer the open questions yourself; never guess eligibility.",
        "4. Submit, then record the exact confirmation wording.",
        "",
        "LinkedIn is hunt-only: if this link opens LinkedIn, find the "
        "employer's external apply page instead.",
    ]
    return {"packet": packet, "markdown": "\n".join(lines) + "\n"}
