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
nothing-removed proof failing on reflowed lines. The add-only proof
itself is hard: 98 percent content-token survival per master line,
numbers and contact tokens exact, headings and short lines verbatim,
no length exemption, and a plain tiny regenerated CV hard-fails.

Precision never becomes a waiver. A real fail still fails, and
``self_heal_plan`` routes it to re-tailor, reword, or an external-link
hunt, then a fresh checklist run. Nothing is silently waived.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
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


def _cover_bank_module():
    """Load the cover template bank. None fails closed."""
    try:
        from jaw_writing import cover_bank
        return cover_bank
    except ImportError:
        import sys
        from pathlib import Path
        writing_dir = str(Path(__file__).resolve().parents[1] / "writing")
        if writing_dir not in sys.path:
            sys.path.insert(0, writing_dir)
        try:
            from jaw_writing import cover_bank
            return cover_bank
        except ImportError:
            return None


_NOT_SUPPLIED = object()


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
                  title="", salary_asked=False,
                  cover_template_ids=_NOT_SUPPLIED,
                  cover_bank_version=None,
                  cover_rendered_pages=_NOT_SUPPLIED):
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
    # Template bank and rendered one-page hard gate, inside this
    # same writing item. The server always supplies the packet
    # values, so a missing selection or an unreadable or multi
    # page cover PDF hard-fails. Legacy unit callers that supply
    # neither keep the structure-only verdict.
    cover_problems = []
    if cover_template_ids is not _NOT_SUPPLIED or \
            cover_rendered_pages is not _NOT_SUPPLIED:
        bank = _cover_bank_module()
        if bank is None:
            cover_problems.append(
                "cover template bank unavailable; failing closed, no submit")
        else:
            if cover_template_ids is not _NOT_SUPPLIED:
                cover_problems += bank.cover_template_problems(
                    cover_template_ids, cover_bank_version)
            if cover_rendered_pages is not _NOT_SUPPLIED:
                page_problem = bank.cover_page_problem(
                    cover_rendered_pages)
                if page_problem:
                    cover_problems.append(page_problem)
    passed = bool(cover.strip()) and not cover_banned \
        and not long_sentences and dash_count == 0 \
        and structure["passed"] and not cover_problems
    if dash_count:
        detail = (f"U+2014 count {dash_count}: banned, rewrite with a "
                  "period, comma, colon, or plain hyphen")
    elif cover_banned:
        detail = "banned phrases in cover letter: " + ", ".join(cover_banned)
    elif long_sentences:
        detail = "over-long sentences in cover letter"
    elif not cover.strip():
        detail = "cover letter missing"
    elif cover_problems:
        detail = "; ".join(cover_problems)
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
            "cover_problems": cover_problems,
            "structure_failures": structure.get("failures", [])}


_SMALL_STOP = frozenset(
    "a an the and or of to in on at by for with from as is are was were "
    "be been being it its this that these those i we you he she they "
    "my our your his her their me us him them".split())
# Add-only survival bar: effectively complete. On any line under 50
# content tokens, one dropped content token already fails. Mirrors
# writing/jaw_writing/_common.py lines_missing; keep the two in step.
TOKEN_SURVIVAL_MIN = 0.98
# Rendered file under this share of the master file size, with master
# headings missing, is a plain regenerated CV, not the master format.
BYTE_COLLAPSE_RATIO = 0.25
_KNOWN_HEADINGS = frozenset({
    "summary", "profile", "professional summary", "executive summary",
    "objective", "experience", "work experience",
    "professional experience", "career history", "employment history",
    "work history", "skills", "technical skills", "core skills",
    "core competencies", "key skills", "areas of expertise",
    "education", "certifications", "certification", "languages",
    "projects", "portfolio proof", "achievements", "key achievements",
    "accomplishments", "awards", "publications", "volunteering",
    "volunteer experience", "interests", "references", "training",
    "qualifications", "professional development", "tools",
    "technologies", "employment", "competencies", "expertise",
})


def _normalise_line(line):
    text = "\n".join(ln.strip(" -*\u2022\t")
                     for ln in str(line or "").splitlines())
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    for dash in _DASH_VARIANTS:
        text = text.replace(dash, "-")
    text = text.lower()
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = text.replace("%", " percent ")
    for symbol, word in (("$", " dollar "), ("\u00a3", " pound "),
                         ("\u20ac", " euro "), ("\u20a6", " naira ")):
        text = text.replace(symbol, word)
    text = re.sub(r"[^a-z0-9@.+/%-]+", " ", text)
    text = re.sub(r"(?<![a-z0-9])\.|\.(?![a-z0-9])", " ", text)
    text = re.sub(r"[-/]", " ", text)
    return re.sub(r"\s+", " ", text).strip(" -")


def master_headings(text):
    """Section headings of a master resume, verbatim, in order."""
    headings = []
    prev_blank, prev_heading, seen = True, False, False
    for line in (text or "").splitlines():
        clean = line.strip()
        if not clean:
            prev_blank, prev_heading = True, False
            continue
        bare = clean.rstrip(":").strip()
        known = bare.lower() in _KNOWN_HEADINGS
        words = bare.split()
        generic = (
            seen and not prev_heading and len(words) <= 6
            and len(bare) <= 64
            and not clean.startswith(("- ", "* ", "\u2022 "))
            and not any(c in bare for c in "@0123456789")
            and not bare.endswith((".", ",", ";"))
            and any(c.isalpha() for c in bare)
            and (bare.isupper() or (prev_blank and all(
                w[0].isupper() or w.lower() in
                {"of", "and", "the", "for", "&", "in", "on"}
                for w in words if w[0].isalpha()))))
        heading = known or generic
        if heading and seen:
            headings.append(bare)
        elif heading and not seen:
            heading = False  # first line is the name, never a heading
        seen = True
        prev_blank = False
        prev_heading = heading
    return headings


def resume_removed(master, tailored):
    """Master lines removed from the tailored resume.

    Every non-empty master line is checked, headings and short lines
    included: there is no length exemption. Comparison is normalised
    for case, accents, dash variants, bullets, punctuation, and line
    reflow. A short line or heading must survive verbatim-normalised,
    so a renamed heading is a removal and fails. A longer line passes
    only when it survives whole, or when at least 98 percent of its
    content tokens survive and every number, metric, and contact
    token survives exactly. Rewording that drops substance fails.
    """
    tailored_norm = _normalise_line(tailored)
    tailored_counts = Counter(tailored_norm.split())
    removed = []
    for line in (master or "").splitlines():
        clean = line.strip(" -*\u2022\t")
        norm = _normalise_line(clean)
        if not norm:
            continue
        if f" {norm} " in f" {tailored_norm} ":
            continue
        tokens = [tok for tok in norm.split()
                  if tok not in _SMALL_STOP
                  and (len(tok) >= 2 or any(c.isdigit() for c in tok))]
        if len(norm) < 12 or len(tokens) < 4:
            removed.append(clean)  # heading/short line: verbatim only
            continue
        critical = [tok for tok in norm.split()
                    if any(c.isdigit() for c in tok) or "@" in tok
                    or ("." in tok and any(c.isalpha() for c in tok))]
        if any(tok not in tailored_counts for tok in critical):
            removed.append(clean)
            continue
        surviving = sum((Counter(tokens) & tailored_counts).values())
        if surviving / len(tokens) < TOKEN_SURVIVAL_MIN:
            removed.append(clean)
    return removed


def resume_format_check(master="", tailored="", rendered_pages=None,
                        master_pages=2, rendered_bytes=None,
                        master_bytes=None, missing_headings=None):
    """Page and format check for the rendered CV.

    Pages over the master page count (default 2) are flagged as a
    warning for the user, never cut to fit. A plain tiny regenerated
    file, byte size collapsed against the master with master headings
    missing, hard-fails: that is not the master copy or format.
    Missing headings alone hard-fail through resume_removed; here
    they are named exactly.
    """
    master_pages = master_pages or 2
    if missing_headings is None:
        tailored_norm = _normalise_line(tailored)
        missing_headings = [
            h for h in master_headings(master)
            if f" {_normalise_line(h)} " not in f" {tailored_norm} "]
    warnings, failures = [], []
    over_length = bool(rendered_pages and rendered_pages > master_pages)
    if over_length:
        warnings.append(
            f"rendered CV is {rendered_pages} pages against a "
            f"{master_pages}-page master; flagged for the user, "
            "never cut to fit")
    byte_ratio = None
    if rendered_bytes and master_bytes:
        byte_ratio = round(rendered_bytes / master_bytes, 4)
        if byte_ratio < BYTE_COLLAPSE_RATIO:
            warnings.append(
                f"rendered CV is {rendered_bytes} bytes against a "
                f"{master_bytes}-byte master (ratio {byte_ratio}); "
                "check the master format was preserved")
            if missing_headings:
                failures.append(
                    "plain regenerated CV: byte size collapsed "
                    f"against the master (ratio {byte_ratio}) and "
                    "master headings are missing: "
                    + ", ".join(missing_headings))
    if missing_headings and not failures:
        failures.append("master headings missing or renamed: "
                        + ", ".join(missing_headings))
    return {"passed": not failures, "failures": failures,
            "warnings": warnings, "over_length": over_length,
            "rendered_pages": rendered_pages,
            "master_pages": master_pages, "byte_ratio": byte_ratio,
            "missing_headings": list(missing_headings),
            "detail": "; ".join(failures + warnings) or
                      "master headings, pages, and format preserved"}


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


# Absence statements are notes about what a posting does not say.
# "No sponsorship wording shown" is not a question, not a knockout,
# and never a hard stop. Only actual explicit wording gates: a real
# screening question, or a stated restriction such as no sponsorship
# available, unable to sponsor, right to work required, citizens
# only. Ambiguous means real restriction wording whose country is
# unclear, never the absence of wording.
_ABSENCE_RES = tuple(re.compile(pattern, re.I) for pattern in (
    r"^(no|not|none|nothing)\b.*\b(wording|mention|statement|"
    r"information|details?|description|text)\b.*\b(shown|stated|"
    r"mentioned|found|recorded|provided|given|present|available|"
    r"absent|missing)\b",
    r"^(no|not|none|nothing)\b.*\b(shown|stated|mentioned|found|"
    r"recorded|specified)\b",
    r"\b(wording|mention|statement|information|details?)\b.*"
    r"\b(not|never|absent|missing)\b.*\b(shown|stated|mentioned|"
    r"found|recorded|provided|present)?\b",
    r"\b(not|never)\s+(shown|stated|mentioned|found|recorded|"
    r"provided|specified)\b",
    r"^absence of\b",
    r"\babsent from (the|this)\b",
    r"\bnot publicly available\b",
    r"^(unknown|unclear)\b.*\b(sponsorship|authorisation|"
    r"authorization|eligibility|right to work)\b",
    r"\b(sponsorship|authorisation|authorization|eligibility)\b"
    r".*\b(unknown|unclear|not stated|not shown)\b",
))
_RESTRICTION_RE = re.compile(
    r"\b(no (visa )?sponsorship|unable to sponsor|cannot sponsor|"
    r"can not sponsor|right to work|work authori[sz]ation|"
    r"authori[sz]ed to work|citizens? only|permanent residents? "
    r"only|must (have|be|reside|live)|sponsorship (is )?not "
    r"(available|offered|provided))\b", re.I)
_COUNTRY_RE = re.compile(
    r"\b(in|for|to)\s+(the\s+)?(US|USA|UK|EU|EEA|United States|"
    r"United Kingdom|Germany|France|Netherlands|Ireland|Canada|"
    r"Australia|Nigeria|Spain|Portugal|Poland|Italy|Sweden|"
    r"Denmark|Norway|Finland|Belgium|Switzerland|Austria|"
    r"Singapore|India|Brazil|Mexico|South Africa|Kenya|Ghana|"
    r"this country)\b|\b(US|UK|EU)\s+(citizens?|residents?|only)\b")


def _knockout_text(entry):
    if isinstance(entry, dict):
        return str(entry.get("question") or entry.get("text")
                   or entry.get("wording") or "").strip()
    return str(entry or "").strip()


def classify_knockout_entry(entry):
    """One recorded knockout entry: absence, ambiguous, or explicit.

    Absence of wording never gates. Real wording always gates until
    answered or reviewed; it is ambiguous only when restriction
    wording names no country, explicit otherwise.
    """
    text = _knockout_text(entry)
    if not text:
        return "absence"
    if "unverified (store error" in text.lower():
        return "explicit"  # fail closed: answers could not be read
    if any(pattern.search(text) for pattern in _ABSENCE_RES):
        return "absence"
    if _RESTRICTION_RE.search(text) and "?" not in text \
            and not _COUNTRY_RE.search(text):
        return "ambiguous"
    return "explicit"


def knockout_verdict(questions, answers=None):
    """Checklist item 13 verdict over recorded knockout entries.

    Absence statements are listed and ignored. Every real entry,
    explicit or ambiguous, must carry a recorded answer or the item
    hard-fails. Nothing here waives a real question.
    """
    answers = answers or {}
    if isinstance(answers, (list, tuple)):
        answers = {_knockout_text(a): a.get("answer")
                   for a in answers if isinstance(a, dict)}
    absence, ambiguous, explicit, unanswered = [], [], [], []
    for entry in questions or []:
        text = _knockout_text(entry)
        if not text:
            continue
        kind = classify_knockout_entry(entry)
        if kind == "absence":
            absence.append(text)
            continue
        (ambiguous if kind == "ambiguous" else explicit).append(text)
        answer = answers.get(text)
        if answer in (None, "") and isinstance(entry, dict):
            answer = entry.get("answer")
        if answer in (None, ""):
            unanswered.append(text)
    return {"passed": not unanswered, "absence": absence,
            "ambiguous": ambiguous, "explicit": explicit,
            "unanswered": unanswered,
            "detail": (
                "no knockout questions recorded"
                + (f"; {len(absence)} absence note(s) ignored, "
                   "absence of wording is not a question"
                   if absence else "")
                if not explicit and not ambiguous else
                f"{len(explicit) + len(ambiguous)} real knockout "
                "entr(ies) checked"
                + (f", {len(absence)} absence note(s) ignored"
                   if absence else "")
                + (", answers recorded" if not unanswered else
                   f", unanswered: {unanswered[:3]}"))}


# Checklist fails no agent can heal: they wait on the user or on a
# fact. Self-heal must mark them waiting, never requeue them every
# pass, and never waive them.
WAITING_ITEMS = {
    "knockout_questions_checked": "waiting_user_knockout_review",
    "knockout": "waiting_user_knockout_review",
    "no_duplicate_application": "waiting_duplicate_review",
    "duplicate": "waiting_duplicate_review",
    "eligibility_tag_present_not_restricted":
        "waiting_eligibility_review",
    "eligibility": "waiting_eligibility_review",
}

_SELF_HEAL = {
    "writing_plain": "reword_cover_letter",
    "anti_sameness": "reword_cover_letter",
    "anti_sameness_passed": "reword_cover_letter",
    "contact_details_match_profile": "re_tailor_contact_block",
    "external_apply_page_only": "hunt_external_link",
    "resume_proof_add_only": "re_tailor_add_only",
    "resume_add_only_proof": "re_tailor_add_only",
    "master_cv_file": "rebuild_packet_file_from_master",
    "cover_letter_correct": "reword_cover_letter",
    "cover_letter_correct_company_role": "reword_cover_letter",
}


def self_heal_plan(items):
    """Route every real fail to a fix, then recheck. Never a waiver.

    Unhealable fails (user knockout review, duplicate, eligibility)
    are marked waiting: no agent retry fixes them, so they leave
    the heal queue until the user or the facts change. They still
    hard-fail the checklist; waiting is not a waiver.
    """
    plan = []
    for item in items or []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("item")
            passed = item.get("passed")
        else:
            name, passed = str(item), False
        if passed:
            continue
        waiting_action = WAITING_ITEMS.get(name)
        plan.append({
            "item": name,
            "action": waiting_action
            or _SELF_HEAL.get(name, "fix_and_recheck"),
            "then": ("wait for the user or the facts to change, "
                     "then run the 16-item checklist again"
                     if waiting_action else
                     "run the 16-item checklist again"),
            "waiting": bool(waiting_action),
            "healable": not waiting_action,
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


def master_cv_file_check(masters=None, packet_file=None,
                         allow_text_fallback=False,
                         rendered_bytes=None, master_headings_list=None):
    """Master CV file gate, inside checklist item 3 (still 16 items).

    The uploaded file must trace to the master file the user
    uploaded: same format family (a DOCX master converted to PDF by a
    named converter counts, with the proof on record), master
    headings verbatim, page count equal to the master or flagged
    over-length, hash lineage recorded, and never a tiny plain
    regeneration: under 25 percent of a formatted master byte size
    hard-fails. PDF is the default upload format; DOCX uploads only
    when the form asks for Word or DOCX only. A converted PDF must
    match the master page count exactly (the PDF twin count when
    held): a conversion page mismatch is a degraded conversion,
    likely a missing font on the converting machine, and hard-fails
    here even with proof on record. The honest fallback, the exact
    PDF master uploaded unchanged after a rejected conversion,
    passes with the mismatch named as a warning. A
    regenerated-from-text file fails whenever a master file exists.
    With no master file it passes only as a labelled fallback under
    the user consent setting allow_text_fallback, which defaults
    false.
    """
    masters = masters or {}
    packet_file = packet_file or {}
    failures, warnings = [], []
    master = None
    master_format = packet_file.get("master_format")
    if master_format and masters.get(master_format):
        master = masters[master_format]
    elif masters:
        # Lineage must name its master; fall back to the only twin
        # held so the size and heading checks still bite.
        master = next(iter(masters.values()))
    source = str(packet_file.get("source") or "")
    fmt = str(packet_file.get("format") or "").lower().lstrip(".")
    size = packet_file.get("size_bytes") or rendered_bytes
    proof = packet_file.get("proof") or {}
    if isinstance(proof, str):
        proof = {}
    if not masters:
        if source == "text_fallback_labelled" or fmt in (
                "txt", "md", "text"):
            if allow_text_fallback:
                warnings.append(
                    "labelled text fallback: no master CV file held "
                    "and allow_text_fallback consent is true")
                return {"passed": True, "failures": [],
                        "warnings": warnings,
                        "detail": "; ".join(warnings),
                        "source": source or "text_fallback_labelled"}
            failures.append(
                "regenerated-from-text CV with no master file and "
                "no user consent: upload a master PDF or DOCX, or "
                "turn on allow_text_fallback in Settings")
        else:
            failures.append(
                "no master CV file held and no packet CV file: "
                "upload a master PDF or DOCX before sending, or "
                "the user turns on allow_text_fallback consent")
        return {"passed": False, "failures": failures,
                "warnings": warnings,
                "detail": "; ".join(failures), "source": source}
    # A master file exists: text regeneration never passes.
    if source in ("text_fallback_labelled", "no_master_file",
                  "blocked_no_accepted_format") or fmt in (
                      "txt", "md", "text", ""):
        failures.append(
            "packet CV does not trace to the master file "
            f"(source: {source or 'missing'}, format: "
            f"{fmt or 'missing'}): upload the exact packet file "
            "built from the master, never a text re-render")
        return {"passed": False, "failures": failures,
                "warnings": warnings,
                "detail": "; ".join(failures), "source": source}
    if master is not None:
        if packet_file.get("master_sha256") != master.get("sha256"):
            failures.append(
                "hash lineage missing or mismatched: packet file "
                "does not record the stored master hash")
        master_fmt = str(master.get("format") or "")
        converted = (
            master_fmt == "docx" and fmt == "pdf"
            and bool(proof.get("converter")))
        if fmt != master_fmt and not converted:
            failures.append(
                f"format family changed: master is {master_fmt}, "
                f"packet file is {fmt}, with no converter proof")
        master_size = master.get("size_bytes")
        byte_ratio = None
        if size and master_size:
            byte_ratio = round(size / master_size, 4)
            if byte_ratio < BYTE_COLLAPSE_RATIO:
                failures.append(
                    f"plain regenerated CV: packet file is {size} "
                    f"bytes against a {master_size}-byte formatted "
                    f"master (ratio {byte_ratio}, under "
                    f"{BYTE_COLLAPSE_RATIO}); that is not the "
                    "master copy or format")
        headings = list(master_headings_list
                        or master.get("headings") or [])
        file_headings = list(packet_file.get("headings") or [])
        if headings and file_headings:
            missing = [h for h in headings if h not in file_headings]
            if missing:
                failures.append(
                    "master headings missing or renamed in packet "
                    "file: " + ", ".join(missing))
        master_pages = master.get("page_count")
        file_pages = packet_file.get("page_count")
        if converted or source == "docx_master_tailored_converted":
            # Converted PDF: exact page match and full hash lineage
            # master to tailored DOCX to converted PDF, or fail.
            pdf_twin = masters.get("pdf") or {}
            expected_pages = (
                pdf_twin.get("page_count")
                or proof.get("expected_page_count")
                or proof.get("master_pdf_page_count")
                or master_pages)
            if not proof.get("tailored_docx_sha256") \
                    or proof.get("converted_pdf_sha256") \
                    != packet_file.get("sha256"):
                failures.append(
                    "hash lineage missing or mismatched: converted "
                    "packet does not record tailored DOCX and "
                    "converted PDF hashes matching the file hash")
            if expected_pages and file_pages != expected_pages:
                failures.append(
                    "conversion page mismatch: converted PDF is "
                    f"{file_pages} pages against a "
                    f"{expected_pages}-page master, a missing "
                    "font on the converting machine is the likely "
                    "cause; the degraded conversion must not "
                    "upload, rebuild from the master or upload "
                    "the exact PDF master flagged")
        elif master_pages and file_pages \
                and file_pages > master_pages:
            warnings.append(
                f"packet CV is {file_pages} pages against a "
                f"{master_pages}-page master; flagged over-length "
                "for the user, never cut to fit")
        if source == "pdf_master_unchanged":
            if packet_file.get("sha256") != master.get("sha256"):
                failures.append(
                    "PDF master path must upload the master bytes "
                    "unchanged: file hash differs from master hash")
            else:
                warnings.append(
                    "PDF master uploaded unchanged, keywords in "
                    "cover letter/answers, upload DOCX twin for "
                    "in-file tailoring")
                attempt = proof.get("conversion_attempt") or {}
                if attempt.get("converted_pdf_page_count") \
                        and attempt.get("expected_page_count") \
                        and attempt["converted_pdf_page_count"] \
                        != attempt["expected_page_count"]:
                    warnings.append(
                        "conversion page mismatch: converted PDF "
                        f"was {attempt['converted_pdf_page_count']} "
                        "pages against a "
                        f"{attempt['expected_page_count']}-page "
                        "master, a missing font is the likely "
                        "cause, so the degraded conversion was "
                        "rejected and the exact PDF master "
                        "uploads instead")
    if master is not None and fmt in ("pdf", "docx"):
        master_name = str(master.get("filename") or "")
        stem = master_name.rsplit(".", 1)[0] if "." in master_name \
            else master_name
        expected = stem + "." + fmt if stem else ""
        if expected and packet_file.get("filename") != expected:
            failures.append(
                "submission filename must copy the master filename: "
                f"expected {expected}, packet carries "
                f"{packet_file.get('filename') or 'none'}; rebuild "
                "the packet file from the master")
    if not packet_file.get("sha256"):
        failures.append("packet CV file hash not recorded")
    detail = "; ".join(failures + warnings) or (
        "packet CV file traces to the master file: same format "
        "family, headings verbatim, hash lineage recorded")
    return {"passed": not failures, "failures": failures,
            "warnings": warnings, "detail": detail, "source": source}


# ------------------------------------------------------------ CV fact check

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_TITLE_INFLATION = ("senior", "lead", "principal", "staff", "head",
                    "chief", "director", "vp", "vice president")
_CREDENTIALS = ("phd", "mba", "bsc", "msc", "mba", "pmp", "cfa",
                "certified", "chartered")


def _numbers_in(text):
    found = set()
    for raw in _NUMBER_RE.findall(str(text or "")):
        value = raw.replace(",", "")
        try:
            number = float(value)
        except ValueError:
            continue
        found.add(str(int(number)) if number == int(number)
                  else str(number))
    return found


def cv_fact_check(master, tailored, cover=""):
    """Facts in the packet must already exist in the master CV.

    Tailoring may add truthful keywords and reword. It may not invent
    a number, inflate a title, add a credential, or drop a master
    heading. Any of those hard-fails: the packet is rebuilt from the
    master, never patched around this check. Numbers that only restate
    the target role (in the cover, naming the company or title) still
    fail here when the master does not carry them, because a metric
    claim needs a master source wherever it appears.
    """
    master_text = str(master or "")
    # The cover date line is not a fact claim. Title words are
    # checked on the CV only: the cover must name the target role,
    # senior or not, without that counting as inflation.
    cover_lines = [
        line for line in str(cover or "").splitlines()
        if not re.fullmatch(
            r"\s*\d{1,2}\s+\w+\s+\d{4}\s*|\s*\w+\s+\d{1,2},?\s+"
            r"\d{4}\s*|\s*\d{4}-\d{2}-\d{2}\s*", line)]
    packet_text = "\n".join(
        part for part in (str(tailored or ""),
                          "\n".join(cover_lines)) if part)
    if not master_text.strip():
        return {"passed": False,
                "failures": ["master CV missing; facts cannot be "
                             "checked, failing closed"],
                "invented_numbers": [], "inflated_titles": [],
                "added_credentials": [], "missing_headings": [],
                "detail": "master CV missing; fact check fails closed"}
    invented = sorted(_numbers_in(packet_text)
                      - _numbers_in(master_text),
                      key=lambda value: float(value))
    master_lower = f" {_normalise_line(master_text)} "
    packet_lower = f" {_normalise_line(packet_text)} "
    tailored_lower = f" {_normalise_line(tailored)} "
    inflated = [word for word in _TITLE_INFLATION
                if f" {word} " in tailored_lower
                and f" {word} " not in master_lower]
    credentials = [word for word in _CREDENTIALS
                   if f" {word} " in packet_lower
                   and f" {word} " not in master_lower]
    tailored_norm = _normalise_line(tailored)
    missing = [heading for heading in master_headings(master_text)
               if f" {_normalise_line(heading)} "
               not in f" {tailored_norm} "]
    failures = []
    if invented:
        failures.append(
            "numbers not in the master CV: " + ", ".join(invented))
    if inflated:
        failures.append(
            "title words not in the master CV: " + ", ".join(inflated))
    if credentials:
        failures.append(
            "credentials not in the master CV: "
            + ", ".join(credentials))
    if missing:
        failures.append(
            "master headings missing or renamed: " + ", ".join(missing))
    return {"passed": not failures, "failures": failures,
            "invented_numbers": invented,
            "inflated_titles": inflated,
            "added_credentials": credentials,
            "missing_headings": missing,
            "detail": ("; ".join(failures) if failures else
                       "every number, title word, credential, and "
                       "heading traces to the master CV")}
