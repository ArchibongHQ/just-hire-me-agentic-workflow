"""Shared text helpers. Standard library only."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter

STOPWORDS = frozenset(
    "the and for with you your our are will this that from have has who work "
    "working team role job years year experience strong ability skills "
    "including etc within across into about their they them then than a an "
    "of to in on at by is was were be been being i we it as or".split())

_WORD = re.compile(r"[A-Za-z][A-Za-z0-9+#./-]*")
_SENT = re.compile(r"[^.!?\n]+(?:[.!?]+|$)")


def words(text):
    return _WORD.findall(text or "")


def word_count(text):
    return len((text or "").split())


def sentences(text):
    """Split prose into sentences; bullet/heading lines stay whole."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip(" \t-*•")
        if not line:
            continue
        if len(line.split()) <= 6 and not re.search(r"[.!?]$", line):
            out.append(line)
            continue
        for chunk in _SENT.findall(line):
            chunk = chunk.strip()
            if chunk:
                out.append(chunk)
    return out


def paragraphs(text):
    return [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]


def content_words(text):
    return {w.lower() for w in words(text)
            if w.lower() not in STOPWORDS and len(w) > 2}


def normalise(text):
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def sha256_text(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def numbers_in(text):
    return re.findall(r"\d[\d,]*(?:\.\d+)?%?", text or "")


_DASH_VARIANTS = "".join(chr(c) for c in
                         (0x2010, 0x2011, 0x2012, 0x2013, 0x2014, 0x2212))
# Function words a rewording may swap without dropping substance.
# Negations are deliberately absent: dropping "not" drops substance.
_SMALL_STOP = frozenset(
    "a an the and or of to in on at by for with from as is are was were "
    "be been being it its this that these those i we you he she they "
    "my our your his her their me us him them".split())
# Add-only survival bar: effectively complete. On any line under 50
# content tokens, one dropped content token already fails.
TOKEN_SURVIVAL_MIN = 0.98


def normalise_line(text):
    """Normalise for add-only comparison.

    Case, accents, dash variants, bullets, punctuation, and reflow do
    not count as removal. Numbers keep their value: thousands commas
    fold, percent and currency symbols fold to words so 42% and
    42 percent compare equal, but the number itself must survive.
    """
    text = "\n".join(ln.strip(" -*\u2022\t")
                     for ln in str(text or "").splitlines())
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    for dash in _DASH_VARIANTS:
        text = text.replace(dash, "-")
    text = text.lower()
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = text.replace("%", " percent ")
    for symbol, word in (("$", " dollar "), ("£", " pound "),
                         ("€", " euro "), ("₦", " naira ")):
        text = text.replace(symbol, word)
    text = re.sub(r"[^a-z0-9@.+/%-]+", " ", text)
    text = re.sub(r"(?<![a-z0-9])\.|\.(?![a-z0-9])", " ", text)
    text = re.sub(r"[-/]", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -")
    return text


def _content_tokens(norm):
    return [t for t in norm.split()
            if t not in _SMALL_STOP and (len(t) >= 2
                                         or any(c.isdigit() for c in t))]


def _critical_tokens(norm):
    """Numbers, metrics, and contact tokens: exact survival required."""
    return [t for t in norm.split()
            if any(c.isdigit() for c in t) or "@" in t
            or ("." in t and any(c.isalpha() for c in t))]


def _phrase_present(norm, tailored_norm):
    return bool(norm) and f" {norm} " in f" {tailored_norm} "


def lines_missing(master, tailored):
    """Master lines removed from tailored text (the add-only diff).

    Every non-empty master line is checked, headings and short lines
    included: there is no length exemption. A short line or heading
    must survive verbatim-normalised, so a renamed heading is a
    removal. A longer line passes only when it survives whole, or
    when at least 98 percent of its content tokens survive and every
    number, metric, and contact token survives exactly. Rewording
    that drops substance fails.
    """
    tailored_norm = normalise_line(tailored)
    tailored_counts = Counter(tailored_norm.split())
    missing = []
    for line in (master or "").splitlines():
        clean = line.strip(" -*•\t")
        norm = normalise_line(clean)
        if not norm:
            continue
        if _phrase_present(norm, tailored_norm):
            continue
        tokens = _content_tokens(norm)
        if len(norm) < 12 or len(tokens) < 4:
            missing.append(clean)  # heading/short line: verbatim only
            continue
        if any(t not in tailored_counts
               for t in _critical_tokens(norm)):
            missing.append(clean)
            continue
        surviving = sum((Counter(tokens) & tailored_counts).values())
        if surviving / len(tokens) < TOKEN_SURVIVAL_MIN:
            missing.append(clean)
    return missing


KNOWN_HEADINGS = frozenset({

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


def is_heading_line(line, prev_blank=False, is_first=False):
    """Section heading detection that keeps the heading verbatim.

    Known headings always count. Other short lines count when they are
    all-caps or title-case, carry no contact or date detail, do not end
    a sentence, and follow a blank line. The first line is the name,
    never a heading.
    """
    clean = (line or "").strip().rstrip(":").strip()
    if not clean or is_first or clean.startswith(("- ", "* ", "• ")):
        return False
    low = clean.lower()
    if low in KNOWN_HEADINGS:
        return True
    words = clean.split()
    if len(words) > 6 or len(clean) > 64:
        return False
    if any(c in clean for c in "@0123456789") or clean.endswith((".", ",", ";")):
        return False
    if not any(c.isalpha() for c in clean):
        return False
    if clean.isupper():
        return True
    connectors = {"of", "and", "the", "for", "&", "in", "on"}
    title_case = all(w[0].isupper() or w.lower() in connectors
                     for w in words if w[0].isalpha())
    return bool(title_case and prev_blank)


def master_headings(text):
    """Section headings of a master resume, verbatim, in order."""
    headings = []
    prev_blank = True
    prev_heading = False
    seen_content = False
    for line in (text or "").splitlines():
        clean = line.strip()
        if not clean:
            prev_blank = True
            prev_heading = False
            continue
        known = clean.rstrip(":").strip().lower() in KNOWN_HEADINGS
        heading = is_heading_line(clean, prev_blank=prev_blank,
                                  is_first=not seen_content) \
            and (known or not prev_heading)
        if heading:
            headings.append(clean.rstrip(":").strip())
        seen_content = True
        prev_blank = False
        prev_heading = heading
    return headings


def headings_missing(master, tailored):
    """Master headings absent verbatim-normalised from tailored text."""
    tailored_norm = normalise_line(tailored)
    return [h for h in master_headings(master)
            if not _phrase_present(normalise_line(h), tailored_norm)]


def issue(kind, detail, severity="warning", excerpt=""):
    return {"kind": kind, "severity": severity, "detail": detail,
            "excerpt": excerpt[:160]}
