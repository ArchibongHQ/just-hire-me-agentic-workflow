"""Merge, dedupe, filter and rank job rows from every provider lane.

This is the table layer of the aggregator lane: rows arrive from the
primary provider, the free feeds and any other adapter, and leave as
the two views a hunt actually reads -- Top 10 strong fits and
Best-Paying -- each row carrying company, role, location, salary,
date, link and a one-line why-it-fits.

Rules, in order:

* **Dedupe by normalised company + title**, keeping the row with
  salary and an employer apply link (then the freshest, then the
  highest-trust tier). Missing fields on the winner are filled from
  the loser, so dedupe never throws salary or a link away.
* **Skip recruiters/staffing**: the provider flag, agency-shaped
  company names, known agency names, and agency-shaped titles
  ("... for our client"). An internal Talent Acquisition role at a
  real employer is not an agency posting and is kept.
* **Skip word-only title matches** against the query/profile titles:
  sharing one generic word ("Manager" in "Project Manager" for a
  "Product Manager" hunt) is not a fit. Abbreviations expand
  (PM -> product manager) and seniority words do not count as signal.
* **Rank by simple fit**: title match first, then seniority
  alignment, salary presence, recency and an employer apply link.
  Explainable points, no fitted model.
* **Say if fewer**: when fewer than the requested number of strong
  fits (or salary-stated rows) exist, the result says so in a flag
  and a note instead of padding the table with weak rows.

City-spelling normalisation comes from ``providers.jobs`` when that
module provides it; otherwise the local table below is used (data,
not code paths). Rows may be JobRow dataclasses or plain dicts with
the same fields. Standard library only; no network.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse

# ------------------------------------------------------------------
# City-spelling normalisation (providers.jobs wins when present)
# ------------------------------------------------------------------

_LOCAL_CITY_ALIASES = {
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru",
    "bombay": "Mumbai", "mumbai": "Mumbai",
    "madras": "Chennai", "chennai": "Chennai",
    "calcutta": "Kolkata", "kolkata": "Kolkata",
    "mexico city": "Ciudad de México",
    "ciudad de mexico": "Ciudad de México",
    "ciudad de méxico": "Ciudad de México",
    "sao paulo": "São Paulo", "são paulo": "São Paulo",
    "kiev": "Kyiv", "kyiv": "Kyiv",
    "peking": "Beijing", "beijing": "Beijing",
    "saigon": "Ho Chi Minh City",
    "ho chi minh city": "Ho Chi Minh City",
    "nyc": "New York", "new york city": "New York",
    "new york": "New York",
    "sf": "San Francisco", "san francisco": "San Francisco",
    "la": "Los Angeles", "los angeles": "Los Angeles",
    "washington dc": "Washington", "washington d.c.": "Washington",
    "zurich": "Zürich", "zürich": "Zürich",
    "munich": "München", "münchen": "München",
    "cologne": "Köln", "köln": "Köln",
    "vienna": "Wien", "wien": "Wien",
    "prague": "Praha", "praha": "Praha",
    "warsaw": "Warszawa", "warszawa": "Warszawa",
    "lisbon": "Lisboa", "lisboa": "Lisboa",
    "seville": "Sevilla", "sevilla": "Sevilla",
    "lagos": "Lagos", "abuja": "Abuja",
}

_external_normalize_city = None
try:  # sibling-owned; use it when it lands, local table otherwise
    from . import jobs as _jobs_module  # type: ignore
except Exception:
    try:
        from providers import jobs as _jobs_module  # type: ignore
    except Exception:
        _jobs_module = None
if _jobs_module is not None:
    for _name in ("normalize_city", "normalise_city",
                  "canonical_city", "normalize_city_name"):
        _candidate = getattr(_jobs_module, _name, None)
        if callable(_candidate):
            _external_normalize_city = _candidate
            break
    if _external_normalize_city is None:
        for _name in ("CITY_ALIASES", "CITY_SPELLINGS",
                      "CITY_NORMALISATION", "CITY_NORMALIZATION"):
            _table = getattr(_jobs_module, _name, None)
            if isinstance(_table, dict) and _table:
                _LOCAL_CITY_ALIASES.update(
                    {str(k).lower(): str(v) for k, v in _table.items()})
                break


def normalize_city(name):
    """Canonical spelling for a city name (alias table as data)."""
    text = str(name or "").strip()
    if not text:
        return text
    if _external_normalize_city is not None:
        try:
            result = _external_normalize_city(text)
            if result:
                return str(result)
        except Exception:
            pass  # fall through to the local table
    return _LOCAL_CITY_ALIASES.get(text.lower(), text)


# British-spelling alias, matching the rest of the package.
normalise_city = normalize_city


def normalize_location(location):
    """Normalise the city segment of a "City, Region, Country"."""
    text = str(location or "").strip()
    if not text:
        return text
    parts = [p.strip() for p in text.split(",")]
    if parts and parts[0].lower() not in ("remote", "hybrid"):
        parts[0] = normalize_city(parts[0])
    return ", ".join(p for p in parts if p)


# ------------------------------------------------------------------
# Row access + text normalisation
# ------------------------------------------------------------------

def _get(row, name, default=None):
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def _set(row, name, value):
    if isinstance(row, dict):
        row[name] = value
    else:
        try:
            setattr(row, name, value)
        except Exception:
            pass


def _fold(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.lower()


def _tokens(text):
    return [t for t in re.split(r"[^a-z0-9+#]+", _fold(text)) if t]


_COMPANY_SUFFIXES = {
    "inc", "incorporated", "ltd", "limited", "llc", "llp", "plc",
    "gmbh", "sarl", "bv", "b.v", "pty", "co", "company", "corp",
    "corporation", "holdings", "group", "the",
}


def normalise_company(company):
    tokens = [t for t in _tokens(company)
              if t not in _COMPANY_SUFFIXES]
    return " ".join(tokens)


def normalise_title(title):
    text = re.sub(r"\([^)]*\)", " ", str(title or ""))  # (Remote) etc.
    tokens = [t for t in _tokens(text) if t not in ("remote", "hybrid")]
    return " ".join(tokens)


def dedupe_key(row):
    return (normalise_company(_get(row, "company")),
            normalise_title(_get(row, "title")))


# ------------------------------------------------------------------
# Recruiter / staffing detection
# ------------------------------------------------------------------

_AGENCY_COMPANY_WORDS = (
    "recruiting", "recruitment", "staffing", "headhunt",
    "headhunting", "talent agency", "search firm",
    "executive search", "workforce solutions", "personnel",
    "employment agency", "recruiters", "talent solutions",
    "hiring agency", "placement agency",
)

_KNOWN_AGENCIES = {
    "robert half", "adecco", "manpower", "manpowergroup", "randstad",
    "hays", "michael page", "pagegroup", "korn ferry", "aerotek",
    "kelly services", "kelly", "insight global", "teksystems",
    "kforce", "apex systems", "collabera", "experis", "spherion",
    "appleone", "express employment", "pridehealth", "amn healthcare",
    "cross country healthcare", "aequor", "protouch staffing",
    "jobot", "cybercoders", "hired", "vettery", "andiamo",
    "confidential", "undisclosed", "our client",
}

_AGENCY_TITLE_PHRASES = (
    "for our client", "on behalf of our client", "our client is",
    "recruiting agency", "staffing agency", "agency recruiter",
    "contract staffing", "temp agency", "temporary staffing",
)


def is_recruiter_row(row):
    """True for agency/staffing postings, by flag or by shape.

    The title check is deliberately narrow: an internal "Recruiter"
    or "Talent Acquisition" role at a named employer is a real job,
    not an agency posting, and is kept.
    """
    if _get(row, "is_recruiter"):
        return True
    company = _fold(_get(row, "company")).strip()
    if company in _KNOWN_AGENCIES:
        return True
    if normalise_company(company) in _KNOWN_AGENCIES:
        return True
    if any(word in company for word in _AGENCY_COMPANY_WORDS):
        return True
    title = _fold(_get(row, "title"))
    return any(phrase in title for phrase in _AGENCY_TITLE_PHRASES)


# ------------------------------------------------------------------
# Title matching: strong vs word-only
# ------------------------------------------------------------------

_SENIORITY_WORDS = {
    "senior": 3, "sr": 3, "lead": 4, "principal": 4, "staff": 4,
    "head": 5, "director": 5, "vp": 6, "vice": 6, "chief": 6,
    "junior": 1, "jr": 1, "associate": 1, "intern": 0, "trainee": 0,
    "entry": 1,
}

# Role nouns (manager, analyst, director...) stay signal: they are
# generic only as the *sole* overlap, which the present-count rule
# in title_match_strength already rejects.
_GENERIC_WORDS = {
    "the", "and", "for", "of", "a", "an", "in", "at", "to",
    "remote", "hybrid",
}

_ABBREVIATIONS = {
    "pm": ["product", "manager"],
    "po": ["product", "owner"],
    "tpm": ["technical", "program", "manager"],
    "swe": ["software", "engineer"],
    "sde": ["software", "engineer"],
    "qa": ["quality", "assurance"],
    "ux": ["user", "experience"],
    "ui": ["user", "interface"],
    "hr": ["human", "resources"],
    "ml": ["machine", "learning"],
    "ai": ["artificial", "intelligence"],
}


def _signal_tokens(title):
    """Role-signal tokens: no seniority, no generic filler."""
    tokens = []
    for token in _tokens(title):
        if token in _ABBREVIATIONS:
            tokens.extend(_ABBREVIATIONS[token])
        else:
            tokens.append(token)
    return [t for t in tokens
            if t not in _SENIORITY_WORDS and t not in _GENERIC_WORDS]


def _expanded_tokens(title):
    tokens = []
    for token in _tokens(title):
        tokens.extend(_ABBREVIATIONS.get(token, [token]))
    return tokens


def title_match_strength(title, query_titles):
    """0 = no/word-only match, 1 = partial, 2 = strong.

    Strong: every signal word of a query title is in the row title
    (seniority and generic words aside), or the exact phrase appears.
    Partial: most signal words present. Word-only (0): at most one
    signal word shared, or only generic words shared -- the classic
    "Project Manager" for a "Product Manager" hunt.
    """
    if not query_titles:
        return 1  # nothing to match against; do not filter
    row_tokens = set(_expanded_tokens(title))
    row_phrase = " ".join(_expanded_tokens(title))
    best = 0
    for query_title in query_titles:
        signal = _signal_tokens(query_title)
        if not signal:
            continue
        phrase = " ".join(_expanded_tokens(query_title))
        if phrase and phrase in row_phrase:
            return 2
        present = sum(1 for t in signal if t in row_tokens)
        if present == len(signal):
            best = max(best, 2)
        elif len(signal) >= 3 and present >= len(signal) - 1:
            best = max(best, 1)
        elif present >= 2:
            best = max(best, 1)
    return best


def is_word_only_match(row, query_titles):
    """True when the row only shares a word with the query titles."""
    if not query_titles:
        return False
    return title_match_strength(_get(row, "title"), query_titles) == 0


# ------------------------------------------------------------------
# Merge + dedupe
# ------------------------------------------------------------------

_AGGREGATOR_HOSTS = (
    "remoteok.com", "himalayas.app", "arbeitnow.com", "linkedin.com",
    "indeed.com", "glassdoor.", "ziprecruiter.", "monster.",
    "simplyhired.", "talent.com", "jooble.", "adzuna.", "remotive.com",
    "jobicy.com", "weworkremotely.com", "hirebase.org",
)

_TIER_RANK = {
    "hirebase_direct": 40, "hirebase_free": 40, "hirebase": 40,
    "firecrawl": 30, "official": 50, "ats": 50,
    "free_feeds": 10, "free_feed": 10,
}


def _is_employer_link(url):
    if not url:
        return False
    host = (urlparse(str(url)).hostname or "").lower()
    if not host:
        return False
    return not any(marker in host for marker in _AGGREGATOR_HOSTS)


def _has_salary(row):
    return bool(_get(row, "salary_min") or _get(row, "salary_max"))


def _row_quality(row):
    """Dedupe winner score: salary + employer link first."""
    score = 0
    if _has_salary(row):
        score += 40
        if _get(row, "salary_min") and _get(row, "salary_max"):
            score += 5
    if _is_employer_link(_get(row, "apply_url")):
        score += 30
    elif _get(row, "apply_url"):
        score += 10
    if _get(row, "date_posted"):
        score += 5
    if _get(row, "location"):
        score += 2
    score += _TIER_RANK.get(str(_get(row, "tier") or ""), 0) // 10
    score += _TIER_RANK.get(str(_get(row, "provider") or ""), 0) // 10
    return score


_FILL_FIELDS = ("location", "salary_min", "salary_max",
                "salary_currency", "date_posted", "apply_url",
                "source_url")


def merge_rows(*row_lists):
    """Flatten provider lists and dedupe by company + title.

    The winner is the row with salary and an employer apply link;
    empty fields on the winner are filled from the loser. Input
    order breaks exact ties (earlier lane wins). No filtering here --
    see :func:`aggregate` for the full pipeline.
    """
    winners = {}
    order = []
    for row_list in row_lists:
        for row in row_list or []:
            if row is None:
                continue
            key = dedupe_key(row)
            if not key[0] and not key[1]:
                continue
            if key not in winners:
                winners[key] = row
                order.append(key)
                continue
            current = winners[key]
            if _row_quality(row) > _row_quality(current):
                winner, loser = row, current
            else:
                winner, loser = current, row
            for field_name in _FILL_FIELDS:
                if not _get(winner, field_name) and _get(loser,
                                                          field_name):
                    _set(winner, field_name,
                         _get(loser, field_name))
            if _get(loser, "remote") and not _get(winner, "remote"):
                _set(winner, "remote", True)
            winners[key] = winner
    return [winners[key] for key in order]


def aggregate(*row_lists, query_titles=None):
    """Full pipeline: merge, dedupe, skip recruiters + word-only."""
    rows = merge_rows(*row_lists)
    rows = [r for r in rows if not is_recruiter_row(r)]
    if query_titles:
        rows = [r for r in rows
                if not is_word_only_match(r, query_titles)]
    return rows


# ------------------------------------------------------------------
# Ranking by simple fit
# ------------------------------------------------------------------

def _seniority_level(title):
    levels = [_SENIORITY_WORDS[t] for t in _tokens(title)
              if t in _SENIORITY_WORDS]
    return max(levels) if levels else 2  # unmarked = mid


def _posted_date(row):
    value = _get(row, "date_posted")
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)[:10]).replace(
            tzinfo=timezone.utc)
    except ValueError:
        return None


def fit_score(row, profile_titles=None, now=None):
    """Explainable fit points: title, seniority, salary, recency."""
    now = now or datetime.now(timezone.utc)
    score = 0.0
    strength = title_match_strength(_get(row, "title"),
                                    profile_titles or [])
    score += {2: 40, 1: 20, 0: 0}[strength]
    if profile_titles:
        wanted = max(_seniority_level(t) for t in profile_titles)
        level = _seniority_level(_get(row, "title"))
        if level == wanted:
            score += 10
        elif level > wanted:
            score += 6  # a stretch up is still a fit
        elif wanted - level == 1:
            score += 4
        else:
            score -= 10  # e.g. intern role for a senior profile
    if _has_salary(row):
        score += 10
        if _get(row, "salary_min") and _get(row, "salary_max"):
            score += 2
    posted = _posted_date(row)
    if posted is not None:
        age_days = (now - posted).days
        if age_days <= 1:
            score += 15
        elif age_days <= 7:
            score += 10
        elif age_days <= 30:
            score += 5
    else:
        score += 2  # unknown date: neither fresh nor stale
    if _is_employer_link(_get(row, "apply_url")):
        score += 5
    elif _get(row, "apply_url"):
        score += 2
    return score


def rank_rows(rows, profile_titles=None, now=None):
    """Rows sorted by fit, best first; stable on ties."""
    return sorted(rows or [],
                  key=lambda r: fit_score(r, profile_titles, now=now),
                  reverse=True)


# ------------------------------------------------------------------
# Table-ready views
# ------------------------------------------------------------------

def format_salary(row):
    # Sample rates may be weekly or hourly and cannot be ranked as annual.
    if _get(row, "provider") == "thejobsapi_sample":
        label = (_get(row, "raw") or {}).get("salary_text")
        if label:
            return label
    low, high = _get(row, "salary_min"), _get(row, "salary_max")
    if not low and not high:
        return "Not stated"
    currency = str(_get(row, "salary_currency") or "").strip()
    prefix = f"{currency} " if currency else ""
    if low and high and low != high:
        return f"{prefix}{low:,.0f}-{high:,.0f}"
    return f"{prefix}{(high or low):,.0f}"


def why_fit(row, profile_titles=None, now=None):
    """One line: why this row fits, from stated facts only."""
    now = now or datetime.now(timezone.utc)
    parts = []
    strength = title_match_strength(_get(row, "title"),
                                    profile_titles or [])
    if profile_titles and strength == 2:
        parts.append("title matches your target role")
    elif profile_titles and strength == 1:
        parts.append("title partly matches your target role")
    if profile_titles:
        wanted = max(_seniority_level(t) for t in profile_titles)
        level = _seniority_level(_get(row, "title"))
        if level == wanted and wanted >= 3:
            parts.append("seniority lines up")
        elif level > wanted:
            parts.append("a step up in seniority")
    if _has_salary(row):
        parts.append(f"salary stated ({format_salary(row)})")
    posted = _posted_date(row)
    if posted is not None:
        age = (now - posted).days
        if age <= 0:
            parts.append("posted today")
        elif age == 1:
            parts.append("posted yesterday")
        elif age <= 30:
            parts.append(f"posted {age} days ago")
    if _is_employer_link(_get(row, "apply_url")):
        parts.append("applies on the employer's own site")
    if not parts:
        parts.append("recent listing from a connected lane")
    line = "; ".join(parts)
    return line[0].upper() + line[1:] + "."


def table_row(row, profile_titles=None, now=None):
    """One table-ready dict: company, role, location, salary, date,
    link, why_fit -- plus provider/tier/fit_score for the caller."""
    location = normalize_location(_get(row, "location") or "")
    if _get(row, "remote") and "remote" not in location.lower():
        location = ("Remote" + (f", {location}" if location else ""))
    return {
        "company": _get(row, "company") or "",
        "role": _get(row, "title") or "",
        "location": location or "Not stated",
        "salary": format_salary(row),
        "date": (str(_get(row, "date_posted"))[:10]
                 if _get(row, "date_posted") else "Not stated"),
        "link": _get(row, "apply_url") or _get(row, "source_url") or "",
        "why_fit": why_fit(row, profile_titles, now=now),
        "provider": _get(row, "provider") or "",
        "tier": _get(row, "tier") or "",
        "fit_score": fit_score(row, profile_titles, now=now),
    }


def _result(table_rows, requested, noun):
    fewer = len(table_rows) < requested
    note = ""
    if fewer:
        note = (f"Only {len(table_rows)} {noun} found "
                f"(asked for {requested}); showing all of them "
                f"rather than padding with weaker rows.")
    return {
        "rows": table_rows,
        "count": len(table_rows),
        "requested": requested,
        "fewer_than_requested": fewer,
        "note": note,
    }


def top10_strong_fits(rows, profile_titles, limit=10, now=None):
    """Top strong fits as table dicts, with a say-if-fewer flag.

    Strong means a real title match (not word-only), no recruiters,
    deduped. Weak rows never pad the table: if only six qualify,
    six come back and ``fewer_than_requested`` says so.
    """
    cleaned = aggregate(rows, query_titles=profile_titles)
    strong = [r for r in cleaned
              if title_match_strength(_get(r, "title"),
                                      profile_titles) == 2]
    ranked = rank_rows(strong, profile_titles, now=now)[:int(limit)]
    return _result(
        [table_row(r, profile_titles, now=now) for r in ranked],
        int(limit), "strong fits")


def best_paying(rows, limit=10, profile_titles=None, now=None):
    """Highest-paying salary-stated rows as table dicts.

    Sorted by the top of the stated range. Currencies are shown on
    every row and never converted at an invented rate; when the
    table mixes currencies, ``mixed_currency`` flags it so the
    caller does not read the order as a single-currency ranking.
    """
    cleaned = aggregate(rows, query_titles=profile_titles)
    paid = [r for r in cleaned if _has_salary(r)]
    paid.sort(key=lambda r: (_get(r, "salary_max")
                             or _get(r, "salary_min") or 0),
              reverse=True)
    top = paid[:int(limit)]
    result = _result(
        [table_row(r, profile_titles, now=now) for r in top],
        int(limit), "salary-stated roles")
    currencies = {str(_get(r, "salary_currency") or "").upper()
                  for r in top if _get(r, "salary_currency")}
    result["mixed_currency"] = len(currencies) > 1
    result["currencies"] = sorted(currencies)
    return result
