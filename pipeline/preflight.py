"""Browser form preflight blocker detection and confirmation proof.

Preflight runs on a plain form snapshot (dicts), so it works with any
browser driver and is testable without one. It answers one question:
may automation proceed, or must a human take over? Blockers are named,
never guessed around:

- LinkedIn apply URL (hunt-only), CAPTCHA, auth/account gates.
- Required fields with no known answer (never guessed).
- Required sensitive questions (identity, health, protected traits,
  government IDs): always the user's to answer. Optional sensitive
  questions are warnings — leave them blank, do not answer them.
- Vision-only forms (canvas/image-only, no accessible fields).
- Missing required uploads, salary fields with no supplied answer.

Confirmation proof is positive-only: exact success wording counts,
absence of an error never does, and negated wording never does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .consent import is_linkedin_url

CAPTCHA_PATTERNS = (
    r"captcha", r"i'?m not a robot", r"verify (that )?you are (a )?human",
    r"complete the (security )?check", r"recaptcha", r"hcaptcha",
    r"turnstile", r"press and hold",
)
AUTH_PATTERNS = (
    r"sign in to (apply|continue)", r"log ?in to (apply|continue)",
    r"create an account", r"register to (apply|continue)",
    r"you must (sign|log) in", r"please (sign|log) in",
    r"password is required",
)
SENSITIVE_PATTERNS = (
    r"\b(disability|disabled|medical condition|health condition)\b",
    r"\b(veteran|military service)\b",
    r"\b(race|ethnicity|ethnic origin|national origin)\b",
    r"\b(gender|sex|sexual orientation|pronouns)\b",
    r"\b(date of birth|age|marital status|religion|religious)\b",
    r"\b(social security|ssn|national insurance|national id|"
    r"passport number|tax id)\b",
    r"\b(criminal|conviction|felony|background check consent)\b",
    r"\b(pregnan\w*|family status)\b",
)
CONFIRMATION_PATTERNS = (
    r"thank you for applying",
    r"thanks for applying",
    r"application (has been |was )?(submitted|received|complete)",
    r"successfully submitted",
    r"we('ve| have) received your application",
    r"your application (has been|was) (submitted|received)",
    r"application submitted successfully",
)
_NEGATION = re.compile(
    r"\b(not|never|failed to|unable to|error|incomplete)\b[^.]{0,40}"
    r"(submitted|received|complete)", re.I)


def _matches(patterns, text) -> str | None:
    low = str(text or "").casefold()
    for pattern in patterns:
        match = re.search(pattern, low)
        if match:
            return match.group(0)
    return None


def is_sensitive_question(label) -> bool:
    return _matches(SENSITIVE_PATTERNS, label) is not None


@dataclass
class PreflightResult:
    ok_to_proceed: bool
    blockers: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)

    @property
    def blocker_codes(self) -> list[str]:
        return [b["code"] for b in self.blockers]

    def to_dict(self) -> dict:
        return {"ok_to_proceed": self.ok_to_proceed,
                "blockers": self.blockers, "warnings": self.warnings}


def preflight_form(snapshot: dict, *, known_answers=None,
                   salary_answer=None, packet_files=None) -> PreflightResult:
    """Inspect a form snapshot before any fill or click.

    Snapshot shape::

        {"url": ..., "page_text": ..., "has_captcha": bool,
         "auth_required": bool, "vision_only": bool,
         "fields": [{"label", "name", "type", "required",
                     "value_present", "options"}]}

    ``known_answers`` maps exact question text to an approved answer.
    A required field is answerable only if it already has a value, its
    label is in ``known_answers``, it is a file field with a matching
    packet file, or it is a salary field with ``salary_answer`` given.
    """
    snapshot = snapshot or {}
    known = {str(k).strip().casefold(): v
             for k, v in (known_answers or {}).items()}
    packet_files = packet_files or {}
    blockers: list[dict] = []
    warnings: list[dict] = []

    def block(code, detail):
        blockers.append({"code": code, "detail": detail})

    url = snapshot.get("url") or snapshot.get("apply_url") or ""
    if is_linkedin_url(url):
        block("linkedin_hunt_only",
              "Apply URL is on linkedin.com; LinkedIn is hunt-only.")
    text = snapshot.get("page_text") or ""
    if snapshot.get("has_captcha") or _matches(CAPTCHA_PATTERNS, text):
        block("captcha", "CAPTCHA gate present; never bypassed.")
    if snapshot.get("auth_required") or _matches(AUTH_PATTERNS, text):
        block("auth_required",
              "Login or account creation gate; credentials are never "
              "entered and accounts are never created by automation.")

    fields = snapshot.get("fields") or []
    if snapshot.get("vision_only") or (not fields and text.strip()):
        block("vision_only",
              "No accessible form fields found (vision/canvas-only or "
              "unreadable page); a human must apply.")

    for entry in fields:
        label = str(entry.get("label") or entry.get("name") or "").strip()
        ftype = str(entry.get("type") or "text").casefold()
        required = bool(entry.get("required"))
        answered = bool(entry.get("value_present")) or \
            label.casefold() in known
        sensitive = entry.get("sensitive")
        if sensitive is None:
            sensitive = is_sensitive_question(label)
        if sensitive:
            if required:
                block("sensitive_question",
                      f"Required sensitive question needs the user: "
                      f"{label!r}")
            else:
                warnings.append({
                    "code": "optional_sensitive_left_blank",
                    "detail": f"Optional sensitive question left "
                              f"blank: {label!r}"})
            continue
        if not required or answered:
            continue
        if ftype == "file":
            wanted = "cover" if "cover" in label.casefold() else "cv"
            if not (packet_files.get(wanted) or packet_files.get("resume")):
                block("missing_upload",
                      f"Required upload has no packet file: {label!r}")
            continue
        if "salary" in label.casefold() or "compensation" in label.casefold():
            if not salary_answer:
                block("salary_unanswered",
                      f"Salary field with no supplied answer: {label!r}")
            continue
        if ftype in ("checkbox", "radio") and re.search(
                r"agree|consent|certify|authori[sz]e|terms", label, re.I):
            block("consent_checkbox",
                  f"Agreement/certification checkbox needs the user: "
                  f"{label!r}")
            continue
        block("required_unanswered",
              f"Required question with no known answer: {label!r}")

    return PreflightResult(ok_to_proceed=not blockers,
                           blockers=blockers, warnings=warnings)


def verify_confirmation(page_text, url=None) -> dict | None:
    """Return proof only on positive confirmation wording.

    Returns {"confirmation_text", "evidence_url", "proof": "positive_text"}
    or None. A success-looking URL alone is not proof; negated wording
    ("application not submitted") is not proof.
    """
    text = re.sub(r"\s+", " ", str(page_text or "")).strip()
    if not text or _NEGATION.search(text):
        return None
    for pattern in CONFIRMATION_PATTERNS:
        match = re.search(pattern, text, re.I)
        if match:
            start = max(text.rfind(". ", 0, match.start()) + 2, 0)
            end = text.find(". ", match.end())
            sentence = text[start:end + 1 if end >= 0 else len(text)]
            return {"confirmation_text": sentence.strip()[:300],
                    "evidence_url": url or "",
                    "proof": "positive_text"}
    return None
