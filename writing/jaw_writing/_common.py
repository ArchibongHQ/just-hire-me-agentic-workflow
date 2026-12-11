"""Shared text helpers. Standard library only."""
from __future__ import annotations

import hashlib
import re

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


def lines_missing(master, tailored):
    """Master lines absent from tailored text (the add-only diff)."""
    low = normalise(tailored)
    missing = []
    for line in (master or "").splitlines():
        clean = line.strip(" -*•\t")
        if len(clean) >= 12 and normalise(clean) not in low:
            missing.append(clean)
    return missing


def issue(kind, detail, severity="warning", excerpt=""):
    return {"kind": kind, "severity": severity, "detail": detail,
            "excerpt": excerpt[:160]}
