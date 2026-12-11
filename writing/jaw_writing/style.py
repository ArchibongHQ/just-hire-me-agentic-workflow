"""Writing checks: STE-pragmatic style, humanizer pass, variation seed,
no-detector-promise guard, and the keyword synonym cap.

Clean-room pattern lists written for this package. Nothing here invents
facts: fixes only delete filler or swap a word for a plainer one, numbers
and names are preserved, and master-resume lines are never rewritten
(add-only rule). No function promises any detector outcome.
"""
from __future__ import annotations

import hashlib
import re

from ._common import content_words, issue, normalise, numbers_in, sentences, words

# --------------------------------------------------------------------------
# STE-pragmatic checker (Simplified Technical English, pragmatic subset)
# --------------------------------------------------------------------------

# Plain-word substitutions: complex word -> approved plainer word.
PLAIN_WORDS = {
    "utilize": "use", "utilise": "use", "facilitate": "help",
    "approximately": "about", "commence": "start", "terminate": "end",
    "demonstrate": "show", "sufficient": "enough", "numerous": "many",
    "purchase": "buy", "assistance": "help", "endeavour": "try",
    "endeavor": "try", "in order to": "to", "due to the fact that": "because",
    "in the event that": "if", "a large number of": "many",
    "at this point in time": "now", "prior to": "before",
    "subsequent to": "after", "with regard to": "about",
    "in spite of the fact that": "although", "leverage": "use",
    "synergy": "teamwork", "synergies": "teamwork",
}

FILLER = [
    "just", "really", "very", "actually", "basically", "literally",
    "simply", "quite", "rather", "somewhat", "in fact", "of course",
    "needless to say", "as a matter of fact", "at the end of the day",
]
HEDGES = [
    "maybe", "perhaps", "possibly", "probably", "i think", "i believe",
    "i feel like", "kind of", "sort of", "in my opinion", "arguably",
    "it seems", "it appears", "more or less", "to some extent",
]

_BE = r"(?:am|is|are|was|were|be|been|being)"
_PARTICIPLE = r"[a-z]+(?:ed|en)\b"
_PASSIVE_RE = re.compile(
    r"\b" + _BE + r"\s+(?:\w+ly\s+)?" + _PARTICIPLE, re.I)
# Participles that are plain adjectives, not passive voice.
_NOT_PASSIVE = {"based", "located", "related", "skilled", "experienced",
                "interested", "involved", "dedicated", "committed"}


def _passive_hits(sentence):
    hits = []
    for m in _PASSIVE_RE.finditer(sentence):
        participle = m.group(0).split()[-1].lower()
        if participle not in _NOT_PASSIVE:
            hits.append(m.group(0))
    return hits


def check_ste(text, max_sentence_words=25, max_passive_ratio=0.25):
    """STE-pragmatic check: sentence length, active voice, filler/hedges,
    plain words, one-idea sentences (comma/semicolon load).

    Returns issues plus counts. Advisory: it reports, it does not rewrite.
    """
    found = []
    sents = sentences(text)
    passive = 0
    for sent in sents:
        n = len(sent.split())
        if n > max_sentence_words:
            found.append(issue(
                "sentence_too_long",
                f"{n} words (limit {max_sentence_words}); split it",
                excerpt=sent))
        hits = _passive_hits(sent)
        if hits:
            passive += 1
            found.append(issue(
                "passive_voice",
                f"passive form '{hits[0]}'; name who did it",
                excerpt=sent))
        if sent.count(",") >= 4 or sent.count(";") >= 2:
            found.append(issue(
                "one_idea_per_sentence",
                "many clauses in one sentence; split into steps",
                excerpt=sent))
        if re.search(r"\b\w+(?:tion|sion|ment|ness|ity)\b.*\b"
                     r"(?:of|for)\b", sent, re.I) and n > 12:
            found.append(issue(
                "nominalisation",
                "noun-heavy phrasing; prefer a verb", excerpt=sent))
    low = " " + normalise(text) + " "
    for phrase in FILLER:
        if f" {phrase} " in low or f" {phrase}," in low:
            found.append(issue("filler", f"filler word/phrase: '{phrase}'"))
    for phrase in HEDGES:
        if phrase in low:
            found.append(issue("hedge", f"hedge: '{phrase}'; state it plainly"))
    for complex_word, plain in PLAIN_WORDS.items():
        if re.search(r"(?<![a-z])" + re.escape(complex_word) + r"(?![a-z])", low):
            found.append(issue(
                "plain_word", f"use '{plain}' instead of '{complex_word}'"))
    ratio = round(passive / len(sents), 3) if sents else 0.0
    return {
        "passed": not any(i["severity"] == "error" for i in found)
        and ratio <= max_passive_ratio
        and not any(i["kind"] == "sentence_too_long" for i in found),
        "issues": found,
        "sentence_count": len(sents),
        "passive_sentences": passive,
        "passive_ratio": ratio,
        "longest_sentence_words": max((len(s.split()) for s in sents), default=0),
        "max_sentence_words": max_sentence_words,
    }


# --------------------------------------------------------------------------
# Humanizer pass (clean-room pattern groups)
# --------------------------------------------------------------------------

# Each group: (name, [(regex, replacement or None for report-only)]).
# Replacements only delete filler or use a plainer word. They never add a
# fact, a number, or a claim.
PATTERN_GROUPS = {
    "inflated_significance": [
        (r"\bplays a (?:crucial|pivotal|vital|key) role in\b", "matters for"),
        (r"\bit is important to note that\s*", ""),
        (r"\bit'?s worth noting that\s*", ""),
        (r"\bin today'?s (?:fast-paced|ever-changing|digital) (?:world|landscape),?\s*", ""),
        (r"\btestament to\b", "proof of"),
        (r"\bunderscores? the importance of\b", "shows why"),
    ],
    "promotional_adjectives": [
        (r"\b(?:cutting-edge|game-changing|world-class|best-in-class|"
         r"state-of-the-art|revolutionary|groundbreaking|seamless|"
         r"robust|dynamic|vibrant|exciting)\s+", ""),
        (r"\bpassionate about\b", "focused on"),
        (r"\bresults-driven\b", ""),
        (r"\bdetail-oriented professional\b", ""),
    ],
    "vague_attribution": [
        (r"\bexperts (?:say|agree|believe)\b", None),
        (r"\bstudies show\b", None),
        (r"\bit is widely (?:known|recognised|recognized)\b", None),
        (r"\bmany people (?:say|believe)\b", None),
    ],
    "formulaic_transitions": [
        (r"(?:^|(?<=\.\s))(?:Furthermore|Moreover|Additionally|"
         r"In conclusion|Overall|Ultimately),\s*", ""),
        (r"\bdelve into\b", "look at"),
        (r"\bdelve\b", "look"),
        (r"\bin the realm of\b", "in"),
        (r"\btapestry of\b", "mix of"),
    ],
    "copula_avoidance": [
        (r"\bserves as\b", "is"),
        (r"\bserve as\b", "are"),
        (r"\bstands as\b", "is"),
        (r"\bstand as\b", "are"),
        (r"\bboasts\b", "has"),
        (r"\bfeatures\b(?=\s+(?:a|an|the)\b)", "has"),
    ],
    "stock_opening": [
        (r"\bi am writing to express my interest in\b", "I am applying for"),
        (r"\bi am excited to apply for\b", "I am applying for"),
        (r"\bi am thrilled to\b", "I want to"),
        (r"\bproven track record of\b", "record of"),
        (r"\bthink outside the box\b", None),
        (r"\bdynamic team player\b", None),
    ],
    "negative_parallelism": [
        (r"\bnot just ([^,.]+), but\b", None),   # report: rewrite by hand
        (r"\bit'?s not about ([^,.]+), it'?s about\b", None),
    ],
    "hedging_stack": [
        (r"\b(?:could potentially|might possibly|may perhaps)\b", "may"),
        (r"\bI believe that\s*", ""),
        (r"\bI feel that\s*", ""),
    ],
    "generic_closing": [
        (r"\bi look forward to the opportunity to discuss\b",
         "I would welcome a call to discuss"),
        (r"\bthank you for your time and consideration\b",
         "Thank you for reading"),
        (r"\bplease do not hesitate to contact me\b", "Please contact me"),
    ],
}

_EM_DASH_LIMIT = 2          # per paragraph, beyond this it reads as a tell
_RULE_OF_THREE = re.compile(r"\b\w+(?: \w+)?, \w+(?: \w+)?, and \w+", re.I)


def voice_profile(sample):
    """Measure a user voice sample so its habits override pattern defaults.

    A pattern the sample itself uses (contractions, em dashes, a stock
    phrase) is treated as the user's voice, not a tell.
    """
    sample = sample or ""
    sents = sentences(sample)
    low = normalise(sample)
    allowed = []
    for name, patterns in PATTERN_GROUPS.items():
        if any(re.search(p, sample, re.I) for p, _ in patterns):
            allowed.append(name)
    return {
        "avg_sentence_words": (round(sum(len(s.split()) for s in sents)
                                     / len(sents), 1) if sents else 0),
        "uses_contractions": bool(re.search(r"\b\w+'(?:t|s|re|ve|ll|d)\b", low)),
        "uses_first_person": bool(re.search(r"\b(i|my|me)\b", low)),
        "em_dashes": sample.count("—") + sample.count(" -- "),
        "allowed_pattern_groups": allowed,
        "sample_words": len(sample.split()),
    }


def humanize(text, master=None, voice_sample=None):
    """Pattern pass over drafted text. Returns fixed text + tells report.

    Add-only: sentences that appear verbatim in ``master`` are left
    untouched; tells inside them are reported as found-not-fixed.
    Voice-sample override: pattern groups present in the sample are
    reported but not fixed. Numbers are asserted unchanged.
    """
    profile = voice_profile(voice_sample) if voice_sample else None
    allowed = set(profile["allowed_pattern_groups"]) if profile else set()
    master_sents = {normalise(s) for s in sentences(master or "")}
    found, fixed, skipped = [], [], []

    def process(chunk):
        if normalise(chunk) in master_sents:
            for name, patterns in PATTERN_GROUPS.items():
                for pat, _ in patterns:
                    if re.search(pat, chunk, re.I):
                        skipped.append({"group": name, "excerpt": chunk[:120],
                                        "reason": "master line; add-only rule"})
                        found.append({"group": name, "excerpt": chunk[:120]})
            return chunk
        out = chunk
        for name, patterns in PATTERN_GROUPS.items():
            for pat, repl in patterns:
                for m in re.finditer(pat, out, re.I):
                    found.append({"group": name, "excerpt": m.group(0)[:120]})
                if repl is None:
                    if re.search(pat, out, re.I):
                        skipped.append({"group": name, "excerpt": chunk[:120],
                                        "reason": "needs a human rewrite; "
                                                  "no safe automatic fix"})
                    continue
                if name in allowed:
                    if re.search(pat, out, re.I):
                        skipped.append({"group": name, "excerpt": chunk[:120],
                                        "reason": "voice sample uses this; "
                                                  "user voice wins"})
                    continue
                new = re.sub(pat, repl, out, flags=re.I)
                if new != out:
                    fixed.append({"group": name, "before": out[:120],
                                  "after": new[:120]})
                    out = new
        return out

    # Work paragraph by paragraph so layout survives.
    paragraphs_out = []
    for para in re.split(r"(\n\s*\n)", text or ""):
        if not para.strip() or para.startswith("\n"):
            paragraphs_out.append(para)
            continue
        # Em-dash / rule-of-three tells are counted, not auto-fixed.
        if para.count("—") > _EM_DASH_LIMIT and "em_dash" not in allowed:
            found.append({"group": "em_dash_overuse",
                          "excerpt": para[:120]})
            skipped.append({"group": "em_dash_overuse",
                            "excerpt": para[:120],
                            "reason": "punctuation choice; review by hand"})
        if len(_RULE_OF_THREE.findall(para)) >= 3:
            found.append({"group": "rule_of_three_lists",
                          "excerpt": para[:120]})
            skipped.append({"group": "rule_of_three_lists",
                            "excerpt": para[:120],
                            "reason": "list rhythm; review by hand"})
        chunks = re.split(r"(?<=[.!?])\s+", para)
        paragraphs_out.append(" ".join(process(c) for c in chunks))
    result = "".join(paragraphs_out)
    result = re.sub(r" {2,}", " ", result)
    result = re.sub(r"\s+([,.!?])", r"\1", result)
    # Capitalise sentence starts left lower-case by a deletion.
    result = re.sub(r"(^|[.!?]\s+)([a-z])",
                    lambda m: m.group(1) + m.group(2).upper(), result)
    assert numbers_in(result) == numbers_in(text), \
        "humanizer must never change a number"
    return {
        "text": result,
        "tells_found": found,
        "tells_fixed": fixed,
        "tells_not_fixed": skipped,
        "voice_profile": profile,
        "detector_promise": None,   # see guard below; never promised
        "note": "Pattern cleanup only. No claim is made about any "
                "detector or score.",
    }


# --------------------------------------------------------------------------
# Anti-self-preference variation seed
# --------------------------------------------------------------------------

def variation_seed(company, title, application_id="", salt=""):
    """Deterministic per-application seed.

    The same application always gets the same seed (reproducible review);
    different applications get different seeds, so the drafter does not
    fall back to its one favourite opening/structure every time.
    """
    key = "|".join(str(x).strip().lower()
                   for x in (company, title, application_id, salt))
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return {"seed": int(digest[:16], 16), "key": key, "digest": digest[:16]}


def pick_variant(options, seed, avoid=()):
    """Pick one option by seed, avoiding recently used ones when possible."""
    options = list(options or [])
    if not options:
        return None
    avoid = set(avoid or ())
    fresh = [o for o in options if o not in avoid]
    pool = fresh or options
    value = seed["seed"] if isinstance(seed, dict) else int(seed)
    return pool[value % len(pool)]


def variation_plan(company, title, application_id="", salt="",
                   openings=(), structures=(), recent_openings=()):
    seed = variation_seed(company, title, application_id, salt)
    return {
        "seed": seed,
        "opening": pick_variant(openings, seed, avoid=recent_openings),
        "structure": pick_variant(structures, seed["seed"] // 7),
        "rule": "Equivalent options only. The seed changes phrasing and "
                "order, never facts.",
    }


# --------------------------------------------------------------------------
# No-detector-promise guard
# --------------------------------------------------------------------------

DETECTOR_DISCLAIMER = (
    "Writing checks improve plainness and specificity. They do not "
    "promise that any detector, score, or screening tool will rate the "
    "text any particular way.")

_PROMISE_PATTERNS = [
    r"\b(?:pass|beat|bypass|evade|fool)\w*\s+(?:any\s+)?(?:ai\s+)?detector",
    r"\bundetectable\b",
    r"\bguarantee[ds]?\b[^.]{0,60}\b(?:detector|human score|ats score)\b",
    r"\b100%\s*human\b",
    r"\bdetector[- ]proof\b",
    r"\bwill (?:pass|score)\b[^.]{0,40}\b(?:detector|ats)\b",
]


def check_no_detector_promise(text):
    """Flag any detector/score promise in drafted or documented text."""
    hits = []
    for pat in _PROMISE_PATTERNS:
        for m in re.finditer(pat, text or "", re.I):
            # A negated statement ("does not promise...") is the guard
            # itself, not a promise.
            window = (text or "")[max(0, m.start() - 40):m.start()].lower()
            if any(neg in window for neg in
                   ("not ", "never", "no claim", "does not", "do not")):
                continue
            hits.append(issue("detector_promise",
                              "detector/score promise is banned",
                              severity="error", excerpt=m.group(0)))
    return {"passed": not hits, "issues": hits,
            "disclaimer": DETECTOR_DISCLAIMER}


# --------------------------------------------------------------------------
# Keyword synonym cap (advisory; never an ATS-score gate)
# --------------------------------------------------------------------------

def _count_phrase(text_low, phrase):
    return len(re.findall(r"(?<![a-z0-9])" + re.escape(phrase.lower())
                          + r"(?![a-z0-9])", text_low))


def check_keyword_synonym_cap(text, keyword_groups, master=None,
                              per_keyword_cap=3, per_group_cap=4):
    """Cap keyword + synonym repetition so tailoring never stuffs.

    ``keyword_groups``: {keyword: [synonyms]} or a plain keyword list.
    Advisory only: ``is_gate`` is always False and no ATS score is made.
    Keywords the master does not support are flagged as unclaimable
    (add-only / never invent), separately from the cap.
    """
    if isinstance(keyword_groups, (list, tuple)):
        keyword_groups = {k: [] for k in keyword_groups}
    low = (text or "").lower()
    rows, found = [], []
    for keyword, synonyms in (keyword_groups or {}).items():
        counts = {keyword: _count_phrase(low, keyword)}
        for syn in synonyms or []:
            counts[syn] = _count_phrase(low, syn)
        group_total = sum(counts.values())
        supported = None
        if master is not None:
            master_words = content_words(master)
            supported = (keyword.lower() in (master or "").lower()
                         or all(w in master_words
                                for w in content_words(keyword)))
            if counts[keyword] and not supported:
                found.append(issue(
                    "unsupported_keyword",
                    f"'{keyword}' is claimed but the master does not "
                    "support it; remove the claim, never invent",
                    severity="error"))
        if counts[keyword] > per_keyword_cap:
            found.append(issue(
                "keyword_over_cap",
                f"'{keyword}' appears {counts[keyword]} times "
                f"(cap {per_keyword_cap})"))
        if group_total > per_group_cap:
            found.append(issue(
                "synonym_group_over_cap",
                f"'{keyword}' plus synonyms appear {group_total} times "
                f"(cap {per_group_cap}); repetition reads as stuffing"))
        rows.append({"keyword": keyword, "counts": counts,
                     "group_total": group_total,
                     "supported_by_master": supported})
    return {"passed": not found, "issues": found, "keywords": rows,
            "per_keyword_cap": per_keyword_cap,
            "per_group_cap": per_group_cap,
            "is_gate": False,
            "note": "Advisory cap only. Keyword coverage is recorded, "
                    "never used as an ATS-score gate."}
