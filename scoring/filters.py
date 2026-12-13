"""Filter safety rules (v0.6.0): evidence before hard filters.

Three rules keep legit roles from being filtered out:

1. Eligibility is tagged from evidence in the posting text. A hard
   country restriction needs an explicit restriction phrase naming a
   place the user cannot work from. Unclear stays unclear and never
   hard-filters on its own. Positive signals (worldwide, remote
   global, home country, region such as EMEA or Africa) need
   eligibility context, so a bare customer mention does not count.
2. Keyword lists match exact phrases on word boundaries. Blacklist
   hits in the description ignore negated mentions ("no gambling
   clients"). Whitelist hits count in the title only, so a sales role
   that mentions product managers is not promoted.
3. Product title variants (Growth PM, Head of Product, Product
   Owner, and the rest) are recognised as product roles.

Standard library only. No network, no guessing: every tag carries
the evidence that produced it.
"""

from __future__ import annotations

import re
from typing import Optional

# ---------------------------------------------------------------- titles

_PRODUCT_TITLE_RE = re.compile(
    r"\b(product\s+(manager|owner|lead|management)|"
    r"head\s+of\s+product|vp\s+(of\s+)?product|"
    r"vice\s+president\s+(of\s+)?product|"
    r"director\s+(of\s+)?product|chief\s+product\s+officer|"
    r"group\s+product\s+manager|"
    r"(senior|principal|staff|lead|group|associate|growth|platform|"
    r"technical|ai|data|core|consumer|enterprise|mobile|web|"
    r"founding|junior|sr\.?|jr\.?)?\s*pm)\b", re.I)
# Titles that contain product words but are not product management.
_NON_PM_RE = re.compile(
    r"\b(product\s+(designer|marketing|analyst|support|specialist|"
    r"operations|ops)|designer|engineer|developer|account\s+executive|"
    r"sales|recruiter)\b", re.I)

_TITLE_CANONICAL = [
    (re.compile(r"\bhead\s+of\s+product\b", re.I), "product manager"),
    (re.compile(r"\b(vp|vice\s+president|director)\s+(of\s+)?product\b",
                re.I), "product manager"),
    (re.compile(r"\bchief\s+product\s+officer\b", re.I),
     "product manager"),
    (re.compile(r"\bproduct\s+(owner|lead)\b", re.I), "product manager"),
    (re.compile(r"\bpm\b", re.I), "product manager"),
]


def is_product_title(title: str) -> bool:
    text = str(title or "")
    if _NON_PM_RE.search(text) and not re.search(
            r"\b(product\s+(manager|owner|lead)|head\s+of\s+product|"
            r"\bpm\b)", text, re.I):
        return False
    return bool(_PRODUCT_TITLE_RE.search(text))


def canonical_title(title: str) -> str:
    """Normalise title variants so targets match variants.

    "Senior PM", "Head of Product" and "Product Owner" all carry the
    canonical phrase "product manager".
    """
    text = re.sub(r"[^a-z0-9 ]+", " ", str(title or "").lower())
    text = re.sub(r"\s+", " ", text).strip()
    for pattern, replacement in _TITLE_CANONICAL:
        text = pattern.sub(replacement, text)
    return re.sub(r"\s+", " ", text).strip()


def title_matches_target(title: str, target: str) -> bool:
    title_c, target_c = canonical_title(title), canonical_title(target)
    if not title_c or not target_c:
        return False
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(target_c) +
                          r"(?![a-z0-9])", title_c))


# ------------------------------------------------------------ eligibility

# Place names that can appear in a restriction phrase. Aliases map to
# one canonical name so home/region comparison is stable.
_PLACE_ALIASES = {
    "us": "united states", "usa": "united states",
    "u.s.": "united states", "u.s.a.": "united states",
    "united states": "united states", "america": "united states",
    "uk": "united kingdom", "u.k.": "united kingdom",
    "united kingdom": "united kingdom", "britain": "united kingdom",
    "eu": "europe", "eea": "europe", "europe": "europe",
    "emea": "emea", "africa": "africa", "apac": "apac",
    "latam": "latam", "nigeria": "nigeria", "canada": "canada",
    "australia": "australia", "germany": "germany",
    "france": "france", "india": "india", "ireland": "ireland",
    "netherlands": "netherlands", "spain": "spain",
    "portugal": "portugal", "brazil": "brazil", "mexico": "mexico",
    "south africa": "south africa", "kenya": "kenya",
    "ghana": "ghana", "egypt": "egypt", "uae": "uae",
    "united arab emirates": "uae", "singapore": "singapore",
    "japan": "japan",
}
_PLACE_RE = "|".join(sorted((re.escape(p) for p in _PLACE_ALIASES),
                            key=len, reverse=True))
_REGION_WORDS = ("emea", "africa", "apac", "latam", "europe",
                 "asia-pacific", "latin america", "middle east")

_RESTRICTED_PATTERNS = [
    re.compile(r"\b(?P<place>" + _PLACE_RE + r")\s+"
               r"(citizens?|residents?)\s+only\b", re.I),
    re.compile(r"\bonly\s+(open\s+to|available\s+to|for)\s+"
               r"(candidates?\s+(based|located|residing)\s+in\s+)?"
               r"(the\s+)?(?P<place>" + _PLACE_RE + r")\b", re.I),
    re.compile(r"\bmust\s+be\s+(based|located|resident|living|"
               r"residing)\s+in\s+(the\s+)?(?P<place>" + _PLACE_RE +
               r")\b", re.I),
    re.compile(r"\bmust\s+(reside|live)\s+in\s+(the\s+)?"
               r"(?P<place>" + _PLACE_RE + r")\b", re.I),
    re.compile(r"\b(based|located)\s+in\s+(the\s+)?"
               r"(?P<place>" + _PLACE_RE + r")\s+only\b", re.I),
    re.compile(r"\bremote\s*[-(\[]\s*(?P<place>" + _PLACE_RE +
               r")\s*(only)?\s*[)\]]?", re.I),
    re.compile(r"\b(?P<place>" + _PLACE_RE + r")\s+only\b", re.I),
    re.compile(r"\b(authori[sz]ed|eligible)\s+to\s+work\s+in\s+"
               r"(the\s+)?(?P<place>" + _PLACE_RE + r")\b", re.I),
    re.compile(r"\bonly\s+candidates?\s+(based|located|residing|"
               r"living)\s+in\s+(the\s+)?(?P<place>" + _PLACE_RE +
               r")\b", re.I),
]
_RESTRICTED_NO_PLACE = [
    re.compile(r"\bnot\s+open\s+to\s+(international|overseas)\b", re.I),
    re.compile(r"\bcountry[- ]restricted\b", re.I),
    re.compile(r"\bno\s+(international|overseas)\s+"
               r"(applicants|candidates)\b", re.I),
]
_WORLDWIDE_RE = re.compile(
    r"\b(worldwide|work\s+from\s+anywhere|anywhere\s+in\s+the\s+world|"
    r"globally\s+remote|remote\s*[-]?\s*global|global\s+remote|"
    r"remote\s+anywhere|fully\s+remote\s+worldwide)\b", re.I)
_SPONSOR_RE = re.compile(
    r"\b(relocat\w+\s+(package|support|assistance)|"
    r"visa\s+sponsorship\s+(available|provided|offered)|"
    r"we\s+sponsor|we\s+offer\s+sponsorship)\b", re.I)
_CONTEXT_RE = (r"(remote|based|located|open\s+to|eligible|hiring|"
               r"candidates?|role|position|work\s+from|join\s+us\s+from)")


def _canonical_place(name: str) -> str:
    return _PLACE_ALIASES.get(str(name or "").strip().lower(),
                              str(name or "").strip().lower())


def _negated_before(text: str, start: int) -> bool:
    window = text[max(0, start - 40):start].lower()
    return bool(re.search(
        r"\b(cannot|can\s*not|can't|not|no|never|unable\s+to)\b"
        r"[^.]{0,30}$", window))


def eligibility_evidence(text: str, home_country: str = "",
                         regions=(), location: str = "") -> dict:
    """Tag eligibility from posting evidence, never from a guess.

    Returns {tag, evidence, positive_signals, restricted_evidence,
    restricted_places}. Tags: home_country, region, worldwide,
    relocation_sponsorship, country_restricted, unclear.
    country_restricted requires explicit restriction evidence naming
    a place outside the home country and regions.
    """
    body = str(text or "")
    loc = str(location or "")
    combined = (body + " " + loc).strip()
    home = _canonical_place(home_country) if home_country else ""
    region_set = {_canonical_place(r) for r in (regions or []) if r}
    positive: list[str] = []
    restricted: list[str] = []
    restricted_places: list[str] = []
    home_positive = False
    region_positive = False

    for pattern in _RESTRICTED_PATTERNS:
        for match in pattern.finditer(combined):
            place = _canonical_place(match.group("place"))
            snippet = match.group(0).strip()
            if home and place == home:
                home_positive = True
                positive.append(f"restriction names home country: "
                                f"{snippet}")
            elif place in region_set and place in _REGION_WORDS:
                region_positive = True
                positive.append(f"restriction names region: {snippet}")
            else:
                restricted.append(snippet)
                restricted_places.append(place)
    for pattern in _RESTRICTED_NO_PLACE:
        for match in pattern.finditer(combined):
            restricted.append(match.group(0).strip())

    worldwide = bool(_WORLDWIDE_RE.search(combined))
    if worldwide:
        positive.append("worldwide / work from anywhere wording")

    # Positive home/region signals need eligibility context or the
    # location field. A bare mention (customers, users, market) is
    # not a signal.
    named = []
    if home_country:
        named.append((str(home_country), True))
    named += [(str(r), False) for r in (regions or []) if r]
    named += [(word, False) for word in ("EMEA", "Africa")
              if word.lower() not in {n.lower() for n, _ in named}]
    for name, is_home in named:
        pattern = re.compile(
            r"\b" + _CONTEXT_RE + r"\b[^.]{0,40}?\b" +
            re.escape(name) + r"\b|\b" + re.escape(name) +
            r"\b[^.]{0,25}?\b(remote|based|region|only)\b", re.I)
        hit = None
        for match in pattern.finditer(body):
            if not _negated_before(body, match.start()):
                hit = match
                break
        in_location = bool(re.search(
            r"(?<![a-z0-9])" + re.escape(name) + r"(?![a-z0-9])",
            loc, re.I))
        if hit or in_location:
            if is_home:
                home_positive = True
            else:
                region_positive = True
            positive.append(
                f"{'home country' if is_home else 'region'} signal: "
                f"{name}" + (" (location)" if in_location and not hit
                             else ""))

    if restricted:
        tag = "country_restricted"
    elif home_positive:
        tag = "home_country"
    elif worldwide:
        tag = "worldwide"
    elif region_positive:
        tag = "region"
    elif _SPONSOR_RE.search(combined):
        tag = "relocation_sponsorship"
        positive.append("relocation or sponsorship offered")
    else:
        tag = "unclear"
    return {"tag": tag, "evidence": positive + restricted,
            "positive_signals": positive,
            "restricted_evidence": restricted,
            "restricted_places": sorted(set(restricted_places))}


# --------------------------------------------------------------- keywords

_NEGATION_RE = re.compile(
    r"\b(no|not|never|non|without|isn't|is\s+not|aren't|are\s+not)\b"
    r"(\s+\w+){0,3}\s*$", re.I)


def _phrase_matches(text: str, phrase: str):
    pattern = re.compile(r"(?<![a-z0-9])" + re.escape(phrase.lower()) +
                         r"(?![a-z0-9])", re.I)
    return list(pattern.finditer(str(text or "")))


def keyword_match(title: str, description: str, keywords,
                  kind: str = "blacklist") -> str:
    """Exact-phrase keyword match. Returns the keyword or "".

    Whitelist: title only. Blacklist: title, then description with
    negated mentions ignored ("no gambling clients", "gambling-free"
    do not hit).
    """
    for keyword in keywords or []:
        kw = str(keyword).strip()
        if kw and _phrase_matches(title, kw):
            return kw
    if kind == "whitelist":
        return ""
    for keyword in keywords or []:
        kw = str(keyword).strip()
        if not kw:
            continue
        for match in _phrase_matches(description, kw):
            before = str(description)[max(0, match.start() - 60):
                                      match.start()]
            after = str(description)[match.end():match.end() + 6]
            if _NEGATION_RE.search(before):
                continue
            if after.lower().startswith("-free"):
                continue
            return kw
    return ""


def fit_reasons_list(job: dict, eligibility: Optional[dict] = None,
                     fit_score=None, threshold=None,
                     whitelist_hit: str = "",
                     blacklist_hit: str = "") -> list:
    """Plain explainable reasons for one role's filter decision."""
    reasons = []
    title = str(job.get("title") or "")
    if blacklist_hit:
        reasons.append(f"blacklist phrase matched: {blacklist_hit}")
    if whitelist_hit:
        reasons.append(f"whitelist title matched: {whitelist_hit}")
    if is_product_title(title):
        reasons.append("title is a recognised product variant")
    if eligibility:
        tag = eligibility.get("tag") or "unclear"
        if tag == "country_restricted":
            reasons.append("explicit restriction evidence: " + "; ".join(
                eligibility.get("restricted_evidence") or []))
        elif tag == "unclear":
            reasons.append("eligibility unclear; kept for review, "
                           "never filtered on unclear alone")
        else:
            reasons.append(f"eligibility {tag}: " + "; ".join(
                eligibility.get("positive_signals") or []))
    if fit_score is not None and threshold is not None:
        relation = "at or above" if fit_score >= threshold else "below"
        reasons.append(f"fit score {fit_score:g} {relation} the bar "
                       f"{threshold:g}")
    return reasons
