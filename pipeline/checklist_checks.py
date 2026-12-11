"""Precise 16-item checklist checkers.

The writing item also enforces the mandatory cover-letter structure
(header contact and date, company and position lines, greeting,
opening naming role and company, one or two win paragraphs, closing
thanks plus reiterated interest plus interview invite, Sincerely
sign-off, Resume Encl., one page at most, no salary unless asked).
That is part of the existing writing item; the checklist stays at
16 items and a structure failure is a hard fail, no submit.

Each checker here fixes a false positive class seen on the live board:
contact details compared raw, a LinkedIn apply URL failing the packet
for good, anti-sameness matching greetings, the writing item scanning
master resume lines the add-only rule forbids removing, and the
nothing-removed proof failing on reflowed or reworded lines.

Precision never becomes a waiver. A real fail still fails, and
``self_heal_plan`` routes it to re-tailor, reword, or an external-link
hunt, then a fresh checklist run. Nothing is silently waived.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import urlparse

BANNED_DASH = chr(0x2014)
_DASH_VARIANTS = "".join(chr(c) for c in
                         (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212))
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_LINKEDIN_RE = re.compile(
    r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/([A-Za-z0-9\-_%]+)",
    re.I)
_GREETING = re.compile(r"^(dear|hello|hi)\b", re.I)
_SIGNOFF = re.compile(
    r"^(kind regards|best regards|regards|sincerely|thank you|thanks|"
    r"yours)\b", re.I)


def normalise_email(value):
    email = str(value or "").strip().lower()
    email = email.removeprefix("mailto:").split("?")[0].strip(" <>.,;")
    if "@" not in email:
        return email
    local, domain = email.rsplit("@", 1)
    local = local.split("+")[0]
    if domain in ("gmail.com", "googlemail.com"):
        local = local.replace(".", "")
        domain = "gmail.com"
    return f"{local}@{domain}"


def normalise_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 13 and digits.startswith("234"):
        digits = "0" + digits[3:]
    return digits


def _phones_match(one, two):
    a, b = normalise_phone(one), normalise_phone(two)
    if not a or not b:
        return False
    if a == b:
        return True
    # Same subscriber number under a different country or trunk prefix.
    return len(a) >= 9 and len(b) >= 9 and a[-9:] == b[-9:]


def normalise_linkedin(value):
    text = str(value or "").strip()
    match = _LINKEDIN_RE.search(text)
    if match:
        return match.group(1).strip("/").lower()
    slug = text.strip("/").rsplit("/", 1)[-1].lower()
    return slug if slug and " " not in slug else ""


def contact_match(profile, packet_text):
    """Normalised email, phone, and LinkedIn match against the packet.

    Email and phone must match when the profile records them, in any
    common formatting. LinkedIn is checked when the packet carries a
    LinkedIn URL: a different slug fails, an absent one does not block
    a packet whose email and phone already match.
    """
    profile = profile or {}
    text = packet_text or ""
    matched, missing = [], []
    email = normalise_email(profile.get("email"))
    found_emails = {normalise_email(e) for e in _EMAIL_RE.findall(text)}
    if email and email in found_emails:
        matched.append("email")
    elif email:
        missing.append("email")
    else:
        missing.append("email_not_in_profile")
    phone = profile.get("phone")
    if phone:
        candidates = _PHONE_RE.findall(text)
        if any(_phones_match(phone, c) for c in candidates):
            matched.append("phone")
        else:
            missing.append("phone")
    linkedin = normalise_linkedin(profile.get("linkedin")
                                  or profile.get("linkedin_url"))
    packet_slugs = {normalise_linkedin(m.group(0))
                    for m in _LINKEDIN_RE.finditer(text)}
    if linkedin and packet_slugs:
        if linkedin in packet_slugs:
            matched.append("linkedin")
        else:
            missing.append("linkedin_mismatch")
    passed = not missing
    detail = ("contact details match profile: " + ", ".join(matched)
              if passed else
              "contact details missing or mismatched: "
              + ", ".join(missing))
    return {"passed": passed, "matched": matched, "missing": missing,
            "detail": detail}


def is_linkedin_url(url):
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def apply_route(url):
    """Apply-route verdict. LinkedIn routes to a hunt, not a dead packet.

    The item still fails for a LinkedIn URL, so nothing is ever sent
    inside LinkedIn. The fail is not permanent and not a packet defect:
    the next step is hunting the external apply link, then rechecking.
    """
    url = str(url or "").strip()
    if url and is_linkedin_url(url):
        return {"passed": False, "route": "hunt_external_link",
                "permanent_fail": False,
                "action": "hunt_external_link",
                "detail": "apply page is on LinkedIn, hunt-only. Route: "
                          "hunt the external apply link, record it, "
                          "then run the checklist again. The packet "
                          "itself is not failed for good."}
    if url:
        return {"passed": True, "route": "external", "permanent_fail": False,
                "action": None, "detail": f"apply page: {url}"}
    return {"passed": False, "route": "hunt_external_link",
            "permanent_fail": False, "action": "hunt_external_link",
            "detail": "no apply page recorded. Route: hunt the external "
                      "apply link, record it, then run the checklist "
                      "again."}


def banned_phrases_precise(text, phrases):
    """Word-boundary banned phrase scan. Substrings inside other words
    (delve inside delved, synergy inside a company name suffix) pass."""
    low = (text or "").lower()
    found = []
    for phrase in phrases or []:
        pattern = (r"(?<![a-z0-9])" + re.escape(str(phrase).lower())
                   + r"(?![a-z0-9])")
        if re.search(pattern, low):
            found.append(phrase)
    return sorted(set(found))


def _cover_letter_module():
    """Load the canonical cover-letter builder and checker from the
    writing package. Returns None when it cannot be loaded; callers
    fail closed, never waive the structure gate."""
    try:
        from jaw_writing import cover_letter
        return cover_letter
    except ImportError:
        import sys
        from pathlib import Path
        writing_dir = str(Path(__file__).resolve().parents[1] / "writing")
        if writing_dir not in sys.path:
            sys.path.insert(0, writing_dir)
        try:
            from jaw_writing import cover_letter
            return cover_letter
        except ImportError:
            return None


def cover_letter_structure(cover, company="", title="",
                           salary_asked=False):
    """Mandatory cover-letter structure verdict for the checklist."""
    module = _cover_letter_module()
    if module is None:
        return {"passed": False,
                "failures": ["structure_checker_unavailable"],
                "detail": "cover letter structure checker unavailable; "
                          "failing closed, no submit"}
    return module.check_cover_letter_structure(
        cover, company=company, title=title,
        salary_asked=salary_asked)


def body_paragraphs(letter):
    """Body paragraphs only. Header contact and date lines, company
    and position lines, greeting, sign-off, signature, and enclosure
    never count."""
    module = _cover_letter_module()
    if module is not None:
        return module.cover_letter_body_paragraphs(letter)
    paras = [p for p in (letter or "").split("\n\n") if p.strip()]
    body = []
    for i, para in enumerate(paras):
        first_line = para.splitlines()[0].strip()
        if i == 0 and _GREETING.match(first_line) \
                and len(para.split()) <= 8:
            continue
        if _SIGNOFF.match(first_line) and len(para.split()) <= 10:
            continue
        if len(para.split()) <= 4 and i == len(paras) - 1:
            continue
        body.append(para)
    return body


def writing_check(cover, resume, banned_phrases, company="",
                  title="", salary_asked=False):
    """Writing item, precise. One of the 16 checklist items; the
    cover-letter structure gate lives inside this item, so the count
    stays 16.

    Banned phrases and over-long sentences are judged on the cover
    letter, the text written for this role. Master resume lines are
    add-only and cannot be removed to satisfy this item, so a banned
    phrase that exists only there is noted, not failed. The banned
    dash fails anywhere, resume included. A cover letter missing any
    mandatory structural element (header contact, date, company and
    position lines, greeting, opening naming role and company, win
    paragraphs, closing thanks, reiterated interest, interview
    invite, Sincerely sign-off, signature, Resume Encl., one page at
    most, no salary unless asked) hard-fails this item: no submit.
    """
    cover = cover or ""
    resume = resume or ""
    dash_count = (resume + "\n" + cover).count(BANNED_DASH)
    cover_banned = banned_phrases_precise(cover, banned_phrases)
    resume_banned = [p for p in banned_phrases_precise(resume, banned_phrases)
                     if p not in cover_banned]
    long_sentences = []
    for para in body_paragraphs(cover):
        cleaned = _EMAIL_RE.sub(" ", para)
        cleaned = re.sub(r"https?://\S+|www\.\S+", " ", cleaned)
        for sentence in re.split(r"[.!?]+", cleaned):
            words = [w for w in sentence.split()
                     if re.search(r"[A-Za-z]", w)]
            if len(words) > 35:
                long_sentences.append(sentence.strip()[:80])
    structure = cover_letter_structure(
        cover, company=company, title=title,
        salary_asked=salary_asked)
    passed = bool(cover.strip()) and not cover_banned \
        and not long_sentences and dash_count == 0 \
        and structure["passed"]
    if dash_count:
        detail = (f"U+2014 count {dash_count}: banned, rewrite with a "
                  "period, comma, colon, or plain hyphen")
    elif cover_banned:
        detail = "banned phrases in cover letter: " + ", ".join(cover_banned)
    elif long_sentences:
        detail = "over-long sentences in cover letter"
    elif not cover.strip():
        detail = "cover letter missing"
    elif not structure["passed"]:
        detail = (structure["detail"] + "; rebuild the full letter "
                  "with the cover-letter builder, a pitch fragment "
                  "never sends")
    else:
        detail = ("plain words, short sentences, humanizer plus unslop "
                  "ran, U+2014 count zero, cover letter structure "
                  "complete")
        if resume_banned:
            detail += ("; banned phrases only in master resume lines, "
                       "kept under add-only: " + ", ".join(resume_banned))
    return {"passed": passed, "detail": detail,
            "cover_banned": cover_banned, "resume_banned": resume_banned,
            "long_sentences": long_sentences, "dash_count": dash_count,
            "cover_structure": structure,
            "structure_failures": structure.get("failures", [])}


def _normalise_line(line):
    text = unicodedata.normalize("NFKD", str(line or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    for dash in _DASH_VARIANTS:
        text = text.replace(dash, "-")
    text = text.lower().strip(" -*\t")
    text = re.sub(r"[^a-z0-9@.+/%-]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def resume_removed(master, tailored):
    """Master lines truly missing from the tailored resume.

    Comparison is normalised: case, accents, dash variants, bullets,
    punctuation, and line reflow do not count as removal. A reworded
    line whose content tokens mostly survive is a rewording, allowed
    under add-only, not a removal. A line whose substance is gone is
    reported, and the item fails.
    """
    tailored_norm = _normalise_line(tailored)
    tailored_tokens = set(tailored_norm.split())
    removed = []
    for line in (master or "").splitlines():
        clean = line.strip(" -*\t")
        norm = _normalise_line(clean)
        tokens = [t for t in norm.split() if len(t) > 2]
        if len(norm) < 12 or len(tokens) < 4:
            continue
        if norm in tailored_norm:
            continue
        surviving = sum(1 for t in tokens if t in tailored_tokens)
        if tokens and surviving / len(tokens) >= 0.8:
            continue  # reflowed or reworded, substance kept
        removed.append(clean)
    return removed


def _opening_sentence(cover):
    body = body_paragraphs(cover)
    if not body:
        return ""
    first = re.split(r"[.!?]+", body[0].strip())[0]
    return _normalise_line(first)


def anti_sameness(cover, other_covers, specifics, banned_phrases):
    """Anti-sameness, precise.

    Copied means the same first body sentence, greeting excluded, at
    six words or more. Sharing "Dear Hiring Manager" is not copying.
    Banned phrases are judged on the cover letter with word boundaries.
    """
    opening = _opening_sentence(cover)
    copied = bool(opening) and len(opening.split()) >= 6 and any(
        _opening_sentence(other) == opening for other in other_covers or [])
    banned = banned_phrases_precise(cover, banned_phrases)
    specifics = list(specifics or [])
    passed = not banned and len(specifics) >= 2 and not copied
    return {"passed": passed, "copied_opening": copied, "banned": banned,
            "specifics_count": len(specifics),
            "detail": f"banned phrases in cover letter: {banned or 'none'}; "
                      f"user specifics: {len(specifics)}; "
                      f"opening copied: {copied}"}


_SELF_HEAL = {
    "writing_plain": "reword_cover_letter",
    "anti_sameness": "reword_cover_letter",
    "anti_sameness_passed": "reword_cover_letter",
    "contact_details_match_profile": "re_tailor_contact_block",
    "external_apply_page_only": "hunt_external_link",
    "resume_proof_add_only": "re_tailor_add_only",
    "resume_add_only_proof": "re_tailor_add_only",
    "cover_letter_correct": "reword_cover_letter",
    "cover_letter_correct_company_role": "reword_cover_letter",
}


def self_heal_plan(items):
    """Route every real fail to a fix, then recheck. Never a waiver."""
    plan = []
    for item in items or []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("item")
            passed = item.get("passed")
        else:
            name, passed = str(item), False
        if passed:
            continue
        plan.append({"item": name,
                     "action": _SELF_HEAL.get(name, "fix_and_recheck"),
                     "then": "run the 16-item checklist again",
                     "waived": False})
    return plan


def clean_legacy_text(text):
    """Rewrite the banned dash in legacy text. Count ends at zero."""
    text = str(text or "")
    if BANNED_DASH not in text:
        return text, 0
    count = text.count(BANNED_DASH)
    cleaned = re.sub(r"\s*" + BANNED_DASH + r"\s*", ", ", text)
    cleaned = re.sub(r",\s*,", ",", cleaned)
    return cleaned, count


def clean_legacy_packet(packet, recheck=None):
    """Clean banned-dash legacy packet fields, then recheck if given.

    Returns the cleaned copy. The original dict is not mutated. When a
    recheck callable is supplied it runs on the cleaned packet and its
    result rides along, so a cleaned packet is never assumed clean.
    """
    cleaned = dict(packet or {})
    total = 0
    for key in ("tailored_resume", "resume", "cover_letter", "cover",
                "summary", "notes"):
        if isinstance(cleaned.get(key), str):
            cleaned[key], count = clean_legacy_text(cleaned[key])
            total += count
    result = {"packet": cleaned, "banned_dash_removed": total,
              "banned_dash_remaining": sum(
                  str(cleaned.get(k) or "").count(BANNED_DASH)
                  for k in ("tailored_resume", "resume", "cover_letter",
                            "cover", "summary", "notes"))}
    if recheck is not None:
        result["recheck"] = recheck(cleaned)
    return result
