"""Writing checks: genre-scoped style, humanizer pass, variation seed,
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

# U+2014 and U+2013 are banned in repo files and generated writing,
# use and mention. No voice sample overrides this rule.
BANNED_DASH_CHAR = chr(0x2014)
BANNED_DASH_CHARS = (chr(0x2014), chr(0x2013))

# --------------------------------------------------------------------------
# Writing model: five teachers, genre scope
# --------------------------------------------------------------------------
# Orwell and Graham set plain voice. Harvard sets structure for longer
# pieces. The Marginalian sets concrete long-form method. ASD-STE100
# limits apply to technical writing only, never official writing.
# Technical writing makes a system, tool, or procedure usable or
# checkable: manuals, setup steps, runbooks, API and code docs, error
# text, specifications, test steps, safety instructions. A reader
# follows it to do or verify a task. Email, cover letters, resumes,
# official letters, outreach, and answers are not technical writing,
# even when the topic is technical.

WRITING_TEACHERS = [
    {"name": "George Orwell", "work": "Politics and the English Language",
     "url": "https://www.orwellfoundation.com/the-orwell-foundation/"
            "orwell/essays-and-other-works/"
            "politics-and-the-english-language/",
     "scope": "plain voice, all genres"},
    {"name": "Paul Graham", "work": "Write Simply",
     "url": "https://paulgraham.com/simply.html",
     "scope": "simple sentences, all genres"},
    {"name": "Harvard Writing Center",
     "work": "Brief Guides to Writing in the Disciplines",
     "url": "https://writingcenter.fas.harvard.edu/pages/"
            "brief-guides-writing-disciplines",
     "scope": "structure, longer pieces"},
    {"name": "Maria Popova", "work": "The Marginalian",
     "url": "https://www.themarginalian.org/",
     "scope": "concrete long-form method"},
    {"name": "ASD-STE100", "work": "Simplified Technical English",
     "url": "https://asd-ste100.org/",
     "scope": "technical writing only"},
]

TECHNICAL_GENRES = {"technical", "manual", "runbook", "api_docs",
                    "code_docs", "specification", "test_steps",
                    "safety", "setup"}
NON_TECHNICAL_GENRES = {"cover_letter", "email", "official", "resume",
                        "outreach", "answer", "prose", "digest", "ui"}

STOCK_WARMTH = [
    "i hope this email finds you well",
    "i hope this message finds you well",
    "i am thrilled to apply",
    "i am excited to apply",
    "thank you for your time and consideration",
    "please do not hesitate to contact me",
]

# --------------------------------------------------------------------------
# STE-pragmatic checker (technical writing only, pragmatic subset)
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


def check_ste(text, max_sentence_words=25, max_passive_ratio=0.25,
              genre="technical"):
    """STE-pragmatic check: sentence length, active voice, filler/hedges,
    plain words, one-idea sentences (comma/semicolon load).

    Returns issues plus counts. Advisory: it reports, it does not rewrite.
    ASD-STE100 scope is technical writing only. A non-technical genre
    returns passed with ste_applies False and no STE issues.
    """
    if genre not in TECHNICAL_GENRES:
        sents = sentences(text)
        return {"passed": True, "issues": [], "genre": genre,
                "ste_applies": False,
                "sentence_count": len(sents),
                "passive_sentences": 0, "passive_ratio": 0.0,
                "longest_sentence_words": max(
                    (len(x.split()) for x in sents), default=0),
                "max_sentence_words": None,
                "rule": "ASD-STE100 applies to technical writing only."}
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
        "genre": genre,
        "ste_applies": True,
    }


def check_writing_genre(text, genre="prose"):
    """Genre-scoped writing check.

    Technical genres take ASD-STE100 limits: instructions at most 20
    words, descriptions at most 25. Cover letters, email, official
    writing, resumes, outreach, and answers never fail an STE limit.
    They take plain-voice and bounded-warmth checks instead: stock
    warmth is flagged, thanks for a named thing is clean, and no
    warmth may invent a fact, commitment, familiarity, or praise.
    """
    if genre in TECHNICAL_GENRES:
        # Instruction sentences start with a verb-like step or carry a
        # step marker; the pragmatic limit here is 20 words for every
        # technical sentence, stricter than the 25-word description cap.
        result = check_ste(text, max_sentence_words=20, genre=genre)
        result["teachers"] = WRITING_TEACHERS
        return result
    found = []
    low = " " + normalise(text) + " "
    for phrase in STOCK_WARMTH:
        if phrase in low:
            found.append(issue(
                "stock_warmth",
                f"stock warmth: '{phrase}'; use bounded warmth tied "
                "to a named thing, or cut it"))
    for complex_word, plain in PLAIN_WORDS.items():
        if re.search(r"(?<![a-z])" + re.escape(complex_word) + r"(?![a-z])",
                     low):
            found.append(issue(
                "plain_word", f"use '{plain}' instead of '{complex_word}'"))
    sents = sentences(text)
    return {
        "passed": not any(i["severity"] == "error" for i in found),
        "issues": found,
        "genre": genre,
        "ste_applies": False,
        "sentence_count": len(sents),
        "longest_sentence_words": max(
            (len(x.split()) for x in sents), default=0),
        "teachers": WRITING_TEACHERS,
        "rule": "Plain voice and bounded warmth. ASD-STE100 limits "
                "apply to technical writing only, not this genre.",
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
    "staging_runup": [
        (r"^(?:let'?s dive in|here is what you need to know|"
         r"here'?s the thing|honestly|look),?\s*", ""),
        (r"\bthe (?:real question|hard part|part that matters) is\b",
         None),
        (r"\bat its core,?\s*", ""),
        (r"\bwhat really matters is\b", None),
    ],
    "arguing_with_no_one": [
        (r"^(?:to be clear|do not get me wrong|don'?t get me wrong),?\s*",
         ""),
        (r"\bi am not saying\b", None),
        (r"\bsome might say\b", None),
    ],
    "chatbot_residue": [
        (r"^(?:great question|of course)[.!]?\s*", ""),
        (r"\bi hope this helps\.?\s*", ""),
        (r"\bwould you like me to\b", None),
        (r"^here is (?:a|an|the)\b", None),
    ],
    "sales_language": [
        (r"\b(?:nestled|breathtaking|stunning|renowned|"
         r"must-visit)\s+", ""),
        (r"\bin the heart of\b", "in"),
    ],
    "shallow_ing": [
        (r",?\s*(?:highlighting|underscoring|showcasing|"
         r"reflecting) [^,.]+", None),
    ],
    "vague_connection": [
        (r"\bassociated with\b", None),
        (r"\blinked to\b", None),
        (r"\btied to\b", None),
    ],
    "knowledge_disclaimer": [
        (r"\bas of my last (?:training )?update,?\s*", ""),
        (r"\bup to my last training update,?\s*", ""),
    ],
    "bold_decoration": [
        (r"\*\*([^*]+)\*\*:", None),
    ],
    "curly_quotes": [
        ("[\u201c\u201d]", None),
    ],
    "generic_closing": [
        (r"\bi look forward to the opportunity to discuss\b",
         "I would welcome a call to discuss"),
        (r"\bthank you for your time and consideration\b",
         "Thank you for reading"),
        (r"\bplease do not hesitate to contact me\b", "Please contact me"),
    ],
}

# Coverage of the 26 humanizer patterns by
# this bundled pass. The installed skill is the full discipline an
# agent applies when drafting. This deterministic pass is the gate
# that always runs, online or offline: safe fixes apply, judgement
# patterns report for a human rewrite, and nothing invents a fact.
HUMANIZER_PATTERN_COVERAGE = {
    1: "negative_parallelism: reported, human rewrite",
    2: "one-line closers: reported via generic_closing and review",
    3: "staging_runup: deep-sounding sayings reported or cut",
    4: "staging_runup: run-up cut",
    5: "arguing_with_no_one: defence cut or reported",
    6: "rule_of_three_lists: counted, human review",
    7: "repeated openings: STE checker and review",
    8: "banned dash gate: U+2014 and U+2013 rewritten, count zero",
    9: "hedging_stack: stacked qualifiers collapsed",
    10: "hyphenated pairs: review, dictionary forms kept",
    11: "passive voice: STE checker reports ratio",
    12: "formulaic_transitions and promotional_adjectives: cut",
    13: "inflated_significance: cut to the fact",
    14: "vague_connection: reported, name the relationship",
    15: "shallow_ing: reported, keep the fact",
    16: "sales_language: cut",
    17: "vague_attribution: reported, name the source or cut",
    18: "copula_avoidance: is, are, has restored",
    19: "bold_decoration: reported",
    20: "decorative headings: unslop copy pass and review",
    21: "curly_quotes: reported",
    22: "chatbot_residue: wrapper cut or reported",
    23: "knowledge_disclaimer: cut, gaps labelled not guessed",
    24: "repeated heading sentence: review",
    25: "writing about the document: review",
    26: "re-explaining known context: review, lead with decision",
}

_RULE_OF_THREE = re.compile(r"\b\w+(?: \w+)?, \w+(?: \w+)?, and \w+", re.I)


def voice_profile(sample):
    """Measure a user voice sample so its habits override pattern defaults.

    A pattern the sample itself uses (contractions, a stock phrase) is
    treated as the user's voice, not a tell. The U+2014 ban is the one
    exception: no voice sample overrides it.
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
        "banned_dash_count": sum(sample.count(c) for c in BANNED_DASH_CHARS),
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
    # Zero tolerance: U+2014 is rewritten before anything else, in
    # master lines too. Punctuation changes, no detail is removed.
    dash_count = sum((text or "").count(c) for c in BANNED_DASH_CHARS)
    if dash_count:
        found.append({"group": "banned_dash_u2014", "count": dash_count})
        fixed.append({"group": "banned_dash_u2014", "count": dash_count,
                      "after": "period, comma, colon, or plain hyphen"})
        text = rewrite_banned_dash(text or "")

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
        # Rule-of-three tells are counted, not auto-fixed.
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
    # Capitalise sentence starts left lower-case by a deletion. A
    # lower-case fragment stays as written.
    result = re.sub(r"([.!?]\s+)([a-z])",
                    lambda m: m.group(1) + m.group(2).upper(), result)
    if text.lstrip()[:1].isupper():
        result = re.sub(r"^(\s*)([a-z])",
                        lambda m: m.group(1) + m.group(2).upper(),
                        result)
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
# Banned dash character (U+2014): zero tolerance, use and mention
# --------------------------------------------------------------------------
# Standing rule: the U+2014 character never appears in repo files or in
# anything the workflow generates. Sentences are rewritten with a period,
# comma, colon, or plain hyphen. No voice sample overrides this rule.


def check_banned_dash(text):
    """Count U+2014 and U+2013 occurrences. Passed only at zero."""
    counts = {f"U+{ord(c):04X}": (text or "").count(c)
              for c in BANNED_DASH_CHARS}
    count = sum(counts.values())
    return {
        "passed": count == 0,
        "count": count,
        "counts": counts,
        "rule": "U+2014 and U+2013 are banned in generated writing. "
                "Rewrite with a period, comma, colon, or plain hyphen.",
    }


def rewrite_banned_dash(text):
    """Rewrite every U+2014 with plain punctuation, keeping the grammar.

    Paired dashes around an aside become paired commas. A dash before a
    lower-case continuation becomes a comma. A dash before a capitalised
    new sentence becomes a period. A dash at the end of a line becomes a
    colon. A tight dash between words becomes a plain hyphen. A lone
    dash used as a placeholder becomes a plain hyphen.
    """
    text = text or ""
    en_dash = chr(0x2013)
    # Ranges read as words, tight joins become a plain hyphen, spaced
    # use falls through to the same grammar as U+2014 below.
    text = re.sub(r"(\d)\s*" + en_dash + r"\s*(\d)", r"\1 to \2", text)
    text = re.sub(r"(?<=\w)" + en_dash + r"(?=\w)", "-", text)
    text = text.replace(en_dash, BANNED_DASH_CHAR)
    out_lines = []
    for line in text.split("\n"):
        if BANNED_DASH_CHAR not in line:
            out_lines.append(line)
            continue
        stripped = line.strip()
        if stripped == BANNED_DASH_CHAR:
            indent = line[:len(line) - len(line.lstrip())]
            out_lines.append(indent + "-")
            continue
        if stripped.startswith("#"):
            line = line.replace(" " + BANNED_DASH_CHAR + " ", ": ", 1)
        line = re.sub(r"\s*" + BANNED_DASH_CHAR + r"\s*$", ":", line)
        line = re.sub(r"^(\s*)" + BANNED_DASH_CHAR + r"\s+", r"\1", line)
        while line.count(" " + BANNED_DASH_CHAR + " ") >= 2:
            line = line.replace(" " + BANNED_DASH_CHAR + " ", ", ", 1)
            line = line.replace(" " + BANNED_DASH_CHAR + " ", ", ", 1)

        def _single(match):
            nxt = match.group(1)
            if nxt.isupper():
                return ". " + nxt
            return ", " + nxt

        line = re.sub(r"\s+" + BANNED_DASH_CHAR + r"\s+(\S)", _single, line)
        line = re.sub(r"(?<=\w)" + BANNED_DASH_CHAR + r"(?=\w)", "-", line)
        line = line.replace(BANNED_DASH_CHAR, ",")
        line = re.sub(r",\s*,", ",", line)
        line = re.sub(r"\s+,", ",", line)
        out_lines.append(line)
    return "\n".join(out_lines)


# --------------------------------------------------------------------------
# Unslop copy pass (interface and outreach copy discipline)
# --------------------------------------------------------------------------
# Copy rules only: no hype words, no emoji used as icons or decoration,
# no greeting headlines, no exclamation marks in interface text, short
# labels without trailing periods. Facts, names, and numbers survive.

UNSLOP_HYPE_WORDS = [
    "supercharge", "supercharged", "seamless", "seamlessly", "unlock",
    "magic", "magical", "revolutionize", "revolutionise",
    "game-changing", "game changing", "cutting-edge", "world-class",
    "best-in-class", "state-of-the-art", "groundbreaking", "delve",
    "leverage", "synergy", "robust", "vibrant", "exciting",
]

_EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u2728]")


def unslop_copy(text, surface="prose"):
    """Apply unslop copy rules. Returns cleaned text plus a report.

    ``surface`` is "ui" for interface text (labels, headings, digests)
    or "prose" for letters and outreach. Interface text also loses
    exclamation marks and trailing periods on short labels. Prose keeps
    its sentence punctuation. Hype words and decorative emoji go in
    both. Nothing here invents or drops a fact.
    """
    original = text or ""
    out = original
    found, fixed = [], []
    emoji = _EMOJI_RE.findall(out)
    if emoji:
        found.append({"group": "emoji_decoration", "count": len(emoji)})
        out = _EMOJI_RE.sub("", out)
        out = re.sub(r"[ \t]{2,}", " ", out)
        fixed.append({"group": "emoji_decoration", "count": len(emoji)})
    for word in UNSLOP_HYPE_WORDS:
        pattern = (r"(?<![a-z])" + re.escape(word)
                   + r"(?:s|es|ed|ing)?(?![a-z])")
        hits = re.findall(pattern, out, re.I)
        if hits:
            found.append({"group": "hype_word", "word": word,
                          "count": len(hits)})
            out = re.sub(pattern + r"\s*", "", out, flags=re.I)
            fixed.append({"group": "hype_word", "word": word,
                          "count": len(hits)})
    greeting = re.match(r"\s*(?:welcome back|hello there|hi there)\b[^.\n]*[.!]?\s*\n?",
                        out, re.I)
    if greeting and surface == "ui":
        found.append({"group": "greeting_headline"})
        out = out[greeting.end():]
        fixed.append({"group": "greeting_headline"})
    if surface == "ui":
        if "!" in out:
            found.append({"group": "exclamation_in_interface",
                          "count": out.count("!")})
            out = out.replace("!!", ".").replace("!", ".")
            fixed.append({"group": "exclamation_in_interface"})
        lines = []
        for line in out.split("\n"):
            if line.strip() and len(line.split()) <= 6 \
                    and line.rstrip().endswith(".") \
                    and not re.search(r"\d\.$", line.rstrip()):
                line = line.rstrip()[:-1]
            lines.append(line)
        out = "\n".join(lines)
    out = re.sub(r"[ \t]+([,.!?])", r"\1", out)
    out = re.sub(r" {2,}", " ", out)
    # Capitalise sentence starts, but keep a lower-case fragment as
    # written (log summaries, labels) unless a hype word was cut from
    # a capitalised start.
    out = re.sub(r"([.!?]\s+)([a-z])",
                 lambda m: m.group(1) + m.group(2).upper(), out)
    if original.lstrip()[:1].isupper():
        out = re.sub(r"^(\s*)([a-z])",
                     lambda m: m.group(1) + m.group(2).upper(), out)
    assert numbers_in(out) == numbers_in(original), \
        "unslop copy pass must never change a number"
    return {"text": out.strip("\n") if surface == "ui" else out,
            "tells_found": found, "tells_fixed": fixed,
            "surface": surface}


def mandatory_writing_pass(text, kind="prose", master=None,
                           voice_sample=None):
    """The mandatory gate for anything the workflow writes or sends.

    Order: banned-dash rewrite, humanizer pattern pass, unslop copy
    pass, banned-dash verification. ``kind`` is "ui" for interface and
    digest text, "prose" for packets, outreach, and follow-ups. The
    result is passed only when both banned dash counts are zero. Callers that send
    or submit must refuse on a failed result.
    """
    surface = "ui" if kind in ("ui", "digest", "interface") else "prose"
    step1 = rewrite_banned_dash(text or "")
    human = humanize(step1, master=master, voice_sample=voice_sample)
    unslopped = unslop_copy(human["text"], surface=surface)
    final = rewrite_banned_dash(unslopped["text"])
    gate = check_banned_dash(final)
    return {
        "text": final,
        "passed": gate["passed"],
        "banned_dash": gate,
        "humanizer": {k: human[k] for k in
                      ("tells_found", "tells_fixed", "tells_not_fixed")},
        "unslop": {k: unslopped[k] for k in ("tells_found", "tells_fixed")},
        "kind": kind,
        "rule": "Humanizer plus unslop run on every packet, outreach "
                "draft, follow-up, digest, and submission text. "
                "U+2014 and U+2013 counts must be zero before sending.",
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
