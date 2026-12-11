"""Mandatory cover-letter structure: builder, renderer, and checker.

Every cover letter, and every email application body, carries the full
letter in this order:

1. Header: candidate name and contact details, then the date.
2. Company line and position line.
3. Greeting: a named person when known, else "Dear Hiring Manager,".
4. Opening: names the role and the company, and says why the role
   excites the candidate, or names the referral.
5. Body: one or two wins matched to the job description. Wins are
   supplied facts, never invented, and never copied verbatim from the
   resume.
6. Closing: thanks, reiterated interest, and an interview invite.
7. "Sincerely," sign-off, candidate name, then "Resume Encl.".

Brief, one page at most. No salary unless the posting asks for it.
The email subject is "Application: <Role> - <Name>" unless the job
description dictates a subject. The mandatory humanizer plus unslop
pass runs on the built letter, and the banned dash characters U+2014
and U+2013 end at zero. A letter that misses any structural element
fails ``check_cover_letter_structure``; send paths refuse on that
failure. There is no pitch-fragment form.
"""
from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

from ._common import normalise, paragraphs, word_count
from .style import mandatory_writing_pass, rewrite_banned_dash

COVER_LETTER_MAX_WORDS = 450   # one page, header and sign-off included
COVER_LETTER_MIN_BODY_PARAGRAPHS = 3
COVER_LETTER_MAX_BODY_PARAGRAPHS = 4

_BANNED_DASHES = (chr(0x2014), chr(0x2013))
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_GREETING_RE = re.compile(r"^Dear\s+(.+?)\s*,?\s*$", re.I)
# Any greeting line splits header from body; the structure gate
# still requires the Dear form above.
_ANY_GREETING_RE = re.compile(r"^(?:Dear|Hello|Hi)\b.*$", re.I)
_SIGNOFF_RE = re.compile(r"^Sincerely\s*,?\s*$", re.I)
_ENCL_RE = re.compile(r"^(Resume|CV)\s+Encl\.?\s*$", re.I)
_MONTHS = ("January|February|March|April|May|June|July|August|"
           "September|October|November|December")
_DATE_RES = (
    re.compile(r"\b\d{1,2}\s+(?:" + _MONTHS + r")\s+\d{4}\b", re.I),
    re.compile(r"\b(?:" + _MONTHS + r")\s+\d{1,2},?\s+\d{4}\b", re.I),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b"),
)
_SALARY_RE = re.compile(
    r"\b(salary|compensation|remuneration|pay expectation|"
    r"expected pay|salary expectation|expected salary)\b", re.I)
_THANKS_RE = re.compile(r"\b(thank you|thanks)\b", re.I)
_INTEREST_RE = re.compile(
    r"\b(interest|interested|excites|excited|welcome|look forward|"
    r"glad to apply|keen)\b", re.I)
_INTERVIEW_RE = re.compile(
    r"\b(interview|short call|call|meet|meeting|discuss)\b", re.I)
_GENERIC_GREETINGS = {"team", "hiring team", "sir", "madam",
                      "sir/madam", "recruiter", "recruiting team",
                      "all", "there"}


def _clean(value):
    text = str(value or "").strip()
    for dash in _BANNED_DASHES:
        text = text.replace(dash, "-")
    return re.sub(r"\s+", " ", text).strip()


def _sentence(value):
    text = _clean(value)
    if text and text[-1] not in ".!?":
        text += "."
    return text


def _first(mapping, *keys):
    for key in keys:
        value = (mapping or {}).get(key)
        if value not in (None, "", [], {}):
            return value
    return None


def candidate_name(profile):
    profile = profile or {}
    name = _clean(_first(profile, "full_name", "name"))
    if name:
        return name
    return _clean(" ".join(str(profile.get(k) or "") for k in
                           ("first_name", "last_name")))


def cover_letter_subject(role, name, jd_subject=None):
    """Clean subject, unless the job description dictates one."""
    dictated = _clean(jd_subject)
    if dictated:
        return dictated
    role = _clean(role) or "the advertised role"
    name = _clean(name)
    return f"Application: {role} - {name}" if name \
        else f"Application: {role}"


def _format_date(value):
    if value is None:
        value = date.today()
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return f"{value.day} {value.strftime('%B %Y')}"
    text = _clean(value)
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            parsed = datetime.strptime(text, fmt).date()
            return f"{parsed.day} {parsed.strftime('%B %Y')}"
        except ValueError:
            continue
    return text


def _split_letter(text):
    """Split into header lines, greeting, body paragraphs, closing
    block lines, and enclosure line. Missing pieces stay empty so the
    checker can name them."""
    lines = [ln.rstrip() for ln in str(text or "").splitlines()]
    greeting_at = None
    greeting = ""
    for i, line in enumerate(lines):
        match = _ANY_GREETING_RE.match(line.strip())
        if match and len(line.split()) <= 8:
            greeting_at, greeting = i, line.strip()
            break
    header_lines = [ln.strip() for ln in
                    (lines[:greeting_at] if greeting_at is not None
                     else []) if ln.strip()]
    rest = "\n".join(lines[greeting_at + 1:]) \
        if greeting_at is not None else str(text or "")
    paras = paragraphs(rest)
    encl = ""
    if paras and _ENCL_RE.match(paras[-1].strip()):
        encl = paras.pop().strip()
    signoff_at = None
    for i, para in enumerate(paras):
        if any(_SIGNOFF_RE.match(ln.strip())
               for ln in para.splitlines() if ln.strip()):
            signoff_at = i
            break
    if signoff_at is None:
        body, tail_lines = paras, []
    else:
        body = paras[:signoff_at]
        tail_lines = [ln.strip() for para in paras[signoff_at:]
                      for ln in para.splitlines() if ln.strip()]
    return {"header_lines": header_lines, "greeting": greeting,
            "body": body, "tail_lines": tail_lines, "encl": encl}


def cover_letter_body_paragraphs(text):
    """Body paragraphs only. Header, company and position lines,
    greeting, sign-off, signature, and enclosure never count."""
    split = _split_letter(text)
    if split["greeting"]:
        return split["body"]
    # No greeting: fall back to excluding a trailing sign-off block so
    # length checks still measure the prose that is there.
    paras = paragraphs(text)
    body = []
    for i, para in enumerate(paras):
        first = para.splitlines()[0].strip()
        if _SIGNOFF_RE.match(first) and len(para.split()) <= 10:
            continue
        if _ENCL_RE.match(first):
            continue
        if len(para.split()) <= 4 and i == len(paras) - 1:
            continue
        body.append(para)
    return body


def check_cover_letter_structure(text, company="", title="",
                                 salary_asked=False,
                                 max_words=COVER_LETTER_MAX_WORDS):
    """Hard structural gate for the mandatory cover-letter standard.

    ``company`` and ``title`` name the expected role and company when
    the caller knows them; otherwise the company and position header
    lines supply them and the opening must repeat both. Returns every
    check by name so a refusal can say exactly what is missing.
    """
    text = str(text or "")
    split = _split_letter(text)
    header = "\n".join(split["header_lines"])
    body = split["body"] if split["greeting"] \
        else cover_letter_body_paragraphs(text)
    opening = body[0] if body else ""
    closing = body[-1] if len(body) >= 2 else ""
    words = word_count(text)
    checks = []

    def add(name, ok, detail):
        checks.append({"check": name, "passed": bool(ok),
                       "detail": detail})

    add("header_contact",
        bool(split["header_lines"])
        and bool(_EMAIL_RE.search(header) or _PHONE_RE.search(header)),
        "header carries the candidate name and contact details "
        "before the greeting")
    add("date_present",
        any(pattern.search(header) for pattern in _DATE_RES),
        "a date line sits in the header, before the greeting")
    company_line = ""
    position_line = ""
    for line in split["header_lines"]:
        low = line.casefold()
        if low.startswith(("company:", "organisation:",
                           "organization:")):
            company_line = line.split(":", 1)[1].strip()
        elif low.startswith(("position:", "role:", "re:")):
            position_line = line.split(":", 1)[1].strip()
    # A bare company line above the position line also counts.
    if not company_line and position_line:
        idx = next(i for i, ln in enumerate(split["header_lines"])
                   if ":" in ln and ln.split(":", 1)[1].strip()
                   == position_line)
        if idx > 0 and not _EMAIL_RE.search(split["header_lines"][idx - 1]) \
                and not any(p.search(split["header_lines"][idx - 1])
                            for p in _DATE_RES):
            company_line = split["header_lines"][idx - 1]
    expected_company = _clean(company) or company_line
    expected_title = _clean(title) or position_line
    add("company_line", bool(company_line)
        or (bool(expected_company)
            and expected_company.casefold() in header.casefold()),
        "a company line sits in the header")
    add("position_line", bool(position_line),
        "a position line sits in the header")
    greeting_match = _GREETING_RE.match(split["greeting"])
    greeted = greeting_match.group(1).strip() if greeting_match else ""
    greeting_ok = bool(greeted) and (
        greeted.casefold() == "hiring manager"
        or (greeted.casefold() not in _GENERIC_GREETINGS
            and greeted[:1].isupper()))
    add("greeting", greeting_ok,
        "greeting names a person, or reads Dear Hiring Manager,")
    add("opening_names_role_company",
        bool(expected_company) and bool(expected_title)
        and expected_company.casefold() in opening.casefold()
        and expected_title.casefold() in opening.casefold(),
        "the opening paragraph names the role and the company")
    add("body_wins_present",
        COVER_LETTER_MIN_BODY_PARAGRAPHS <= len(body)
        <= COVER_LETTER_MAX_BODY_PARAGRAPHS,
        f"{len(body)} body paragraphs (opening, one or two win "
        "paragraphs, closing; header, greeting, sign-off and "
        "enclosure do not count)")
    add("closing_thanks", bool(_THANKS_RE.search(closing)),
        "the closing thanks the reader")
    add("closing_interest", bool(_INTEREST_RE.search(closing)),
        "the closing reiterates interest in the role")
    add("interview_invite", bool(_INTERVIEW_RE.search(closing)),
        "the closing invites an interview or a call")
    tail = split["tail_lines"]
    signoff_at = next((i for i, ln in enumerate(tail)
                       if _SIGNOFF_RE.match(ln)), None)
    add("sign_off_sincerely", signoff_at is not None,
        "the letter signs off with Sincerely,")
    signature = tail[signoff_at + 1:] if signoff_at is not None else []
    add("signature_name",
        any(len(ln.split()) >= 2 and not _ENCL_RE.match(ln)
            for ln in signature),
        "the candidate name follows the sign-off")
    add("resume_encl", bool(split["encl"])
        or any(_ENCL_RE.match(ln) for ln in tail),
        "the letter ends with Resume Encl.")
    add("length_one_page", 0 < words <= max_words,
        f"{words} words (one page at most, {max_words} words)")
    add("no_salary_unless_asked",
        bool(salary_asked) or not _SALARY_RE.search(text),
        "no salary wording unless the posting asks for it")
    dash_count = sum(text.count(dash) for dash in _BANNED_DASHES)
    add("banned_dash_zero", dash_count == 0,
        f"U+2014 and U+2013 count {dash_count}, must be zero")
    failures = [c["check"] for c in checks if not c["passed"]]
    return {"passed": not failures, "checks": checks,
            "failures": failures, "words": words,
            "body_paragraphs": len(body),
            "detail": ("cover letter structure complete" if not failures
                       else "cover letter structure failed: "
                            + ", ".join(failures))}


_COMMON_TYPOS = {
    "teh": "the", "recieve": "receive", "seperate": "separate",
    "occured": "occurred", "accomodate": "accommodate",
    "enviroment": "environment", "goverment": "government",
    "managment": "management", "experiance": "experience",
    "applicaton": "application", "positon": "position",
    "compnay": "company", "sincerly": "sincerely",
    "interveiw": "interview", "resme": "resume",
    "qualifcations": "qualifications", "achivement": "achievement",
    "responsibilty": "responsibility", "commited": "committed",
    "neccessary": "necessary", "existant": "existent",
}


def check_cover_letter_spelling(text, wordlist_path=None):
    """Spelling check before send. Uses a system wordlist when one is
    present, plus a common-typo table either way. Proper nouns and
    contact lines are not judged. Reports; the writer fixes."""
    found = []
    low_words = re.findall(r"[A-Za-z']+", str(text or ""))
    for word in low_words:
        fix = _COMMON_TYPOS.get(word.casefold())
        if fix:
            found.append({"word": word, "suggestion": fix})
    dictionary = None
    candidates = [wordlist_path] if wordlist_path else [
        "/usr/share/dict/words", "/usr/share/dict/american-english",
        "/usr/share/dict/british-english"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            dictionary = {ln.strip().casefold() for ln in
                          Path(candidate).read_text(
                              encoding="utf-8", errors="ignore"
                          ).splitlines() if ln.strip()}
            break
    unknown = []
    if dictionary:
        for word in low_words:
            if word[:1].isupper() or len(word) <= 2:
                continue
            if word.casefold() not in dictionary \
                    and word.casefold() not in _COMMON_TYPOS:
                unknown.append(word)
    return {"passed": not found,
            "typos": found,
            "unknown_words": sorted(set(unknown)),
            "wordlist_used": bool(dictionary),
            "detail": ("no common typos found" if not found else
                       "fix spelling: " + ", ".join(
                           f"{t['word']} -> {t['suggestion']}"
                           for t in found))}


def _win_texts(packet, wins):
    raw = wins
    if raw is None:
        raw = _first(packet, "wins", "cover_wins", "achievements",
                     "specifics", "proof_points") or []
    if isinstance(raw, str):
        raw = [raw]
    texts = []
    for item in raw or []:
        if isinstance(item, dict):
            value = _first(item, "text", "win", "evidence",
                           "achievement", "detail")
        else:
            value = item
        value = _clean(value)
        if value:
            texts.append(value)
    return texts


def build_cover_letter(packet=None, profile=None, job=None, *,
                       date_value=None, wins=None, opening_reason=None,
                       referral=None, hiring_manager=None,
                       salary_asked=False, salary_line=None,
                       resume_text=None):
    """Build a compliant cover letter from packet data.

    Facts come only from the packet, profile, and job passed in. A
    supplied draft that already meets the standard is kept (after the
    mandatory writing pass). A pitch fragment is not sent as it
    stands: its paragraphs become the win paragraphs inside a full
    letter. Missing facts are listed in ``missing_fields``, never
    invented. Returns the letter text, the clean email subject, the
    structural check, and the spelling check.
    """
    packet = packet or {}
    profile = profile or {}
    job = job or {}
    name = candidate_name(profile) or _clean(packet.get("candidate_name"))
    company = _clean(_first(job, "company", "company_name")
                     or packet.get("company"))
    title = _clean(_first(job, "title", "role", "position")
                   or packet.get("title") or packet.get("role"))
    salary_asked = bool(salary_asked or job.get("salary_asked")
                        or packet.get("salary_asked"))
    subject = cover_letter_subject(
        title, name,
        jd_subject=_first(job, "jd_subject", "subject_line",
                          "email_subject", "dictated_subject")
        or packet.get("jd_subject"))
    draft = str(_first(packet, "cover_letter", "cover") or "").strip()
    if draft and check_cover_letter_structure(
            draft, company=company, title=title,
            salary_asked=salary_asked)["passed"]:
        text = mandatory_writing_pass(draft)["text"].strip() + "\n"
        check = check_cover_letter_structure(
            text, company=company, title=title,
            salary_asked=salary_asked)
        return {"text": text, "subject": subject, "structure": check,
                "spelling": check_cover_letter_spelling(text),
                "missing_fields": [], "source": "supplied_letter"}

    missing = []
    if not name:
        missing.append("candidate_name")
    if not company:
        missing.append("company")
    if not title:
        missing.append("title")
    contact_bits = []
    for key in ("email", "phone", "location", "linkedin",
                "linkedin_url", "website", "portfolio_url"):
        value = _clean(profile.get(key) or packet.get(key))
        if value and value not in contact_bits:
            contact_bits.append(value)
    if not any(_EMAIL_RE.search(bit) or _PHONE_RE.search(bit)
               for bit in contact_bits):
        missing.append("contact_details")

    win_texts = _win_texts(packet, wins)
    if not win_texts and draft:
        # A fragment draft supplies the wins; the builder supplies the
        # letter around them. Greeting and sign-off lines in the draft
        # are dropped, the proof paragraphs are kept.
        win_texts = [para.replace("\n", " ").strip()
                     for para in cover_letter_body_paragraphs(draft)]
        win_texts = [w for w in win_texts
                     if not _THANKS_RE.search(w)
                     or len(w.split()) > 12]
    resume = resume_text or _first(packet, "tailored_resume", "resume",
                                   "master_resume") or ""
    def _line_key(value):
        return normalise(value).strip(" -*").rstrip(".")
    resume_lines = {_line_key(ln) for ln in str(resume).splitlines()
                    if ln.strip()}
    kept_wins, verbatim = [], []
    for win in win_texts:
        if _line_key(win) in resume_lines:
            verbatim.append(win)
        else:
            kept_wins.append(win)
    kept_wins = kept_wins[:2]
    if not kept_wins:
        missing.append("wins")
        kept_wins = ["My resume sets out the work I have done that "
                     "matches this role, with the results it gave."]

    manager = _clean(hiring_manager
                     or _first(job, "hiring_manager", "contact_name",
                               "recipient_name")
                     or packet.get("hiring_manager"))
    greeting = f"Dear {manager}," if manager else "Dear Hiring Manager,"
    referred_by = _clean(referral or _first(job, "referral",
                                            "referred_by")
                         or packet.get("referral"))
    reason = _clean(opening_reason
                    or _first(job, "why_excited", "opening_reason",
                              "company_detail", "why_us")
                    or packet.get("opening_reason"))
    opening = (f"I am applying for the {title or 'advertised'} role "
               f"at {company or 'your company'}.")
    if referred_by:
        opening += f" {referred_by} referred me to this role."
    if reason:
        if reason.casefold().startswith(("the ", "your ", "i ")):
            opening += f" {_sentence(reason)}"
        else:
            opening += f" The role excites me because {_sentence(reason)}"
    elif not referred_by:
        opening += (" The role excites me because the work matches "
                    "the problems I have solved and the results I "
                    "can show.")
    closing = ("Thank you for considering my application. I remain "
               f"keen on the {title or 'advertised'} role at "
               f"{company or 'your company'}, and I would welcome "
               "an interview to discuss how my experience fits "
               "your team.")
    if salary_asked and _clean(salary_line or packet.get("salary_line")):
        closing += " " + _sentence(salary_line
                                   or packet.get("salary_line"))

    header = [name or "[candidate name]"]
    if contact_bits:
        header.append(" | ".join(contact_bits))
    header.append(_format_date(
        date_value or _first(packet, "date", "letter_date")
        or job.get("letter_date")))
    header.append(f"Company: {company or '[company]'}")
    header.append(f"Position: {title or '[role]'}")
    blocks = ["\n".join(header), greeting, opening]
    blocks += [_sentence(win) for win in kept_wins]
    blocks += [closing, f"Sincerely,\n{name or '[candidate name]'}",
               "Resume Encl."]
    raw = "\n\n".join(blocks) + "\n"
    text = mandatory_writing_pass(rewrite_banned_dash(raw))["text"]
    text = text.strip() + "\n"
    check = check_cover_letter_structure(
        text, company=company, title=title, salary_asked=salary_asked)
    return {"text": text, "subject": subject, "structure": check,
            "spelling": check_cover_letter_spelling(text),
            "missing_fields": missing,
            "wins_used": kept_wins,
            "wins_dropped_verbatim_from_resume": verbatim,
            "source": "built_from_packet"}


def render_cover_letter(packet=None, profile=None, job=None, **kwargs):
    """Render just the letter text. Same rules as the builder."""
    return build_cover_letter(packet, profile, job, **kwargs)["text"]
