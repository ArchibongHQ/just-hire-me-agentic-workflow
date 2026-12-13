"""UK Skilled Worker sponsor register matcher.

Source: GOV.UK register of licensed sponsors, updated near daily.
Resolve the current CSV from the publication page each run; the
media URL changes per publication, never hard-code it. A match is
evidence with confidence and source date, not a promise: licence
holder legal names differ from trading names, and listing does not
mean a vacancy or sponsorship for a given role.
"""
import csv
import io
import re

PUBLICATION_URL = ("https://www.gov.uk/government/publications/"
                   "register-of-licensed-sponsors-workers")
_SUFFIXES = {"ltd", "limited", "plc", "llp", "inc", "company", "co"}


def _normalise(name):
    words = re.sub(r"[^a-z0-9 ]+", " ", str(name or "").lower()).split()
    return " ".join(w for w in words if w not in _SUFFIXES)


def parse_register(csv_text):
    reader = csv.DictReader(io.StringIO(csv_text))
    return [dict(row) for row in reader]


def sponsor_match(company, records, register_date=None):
    wanted = _normalise(company)
    base = {"company": company, "source_url": PUBLICATION_URL,
            "source_date": register_date}
    if not wanted:
        return {**base, "sponsor": False, "confidence": "not_listed"}
    for record in records or []:
        if _normalise(record.get("Organisation Name")) != wanted:
            continue
        route = str(record.get("Route") or "")
        rating = str(record.get("Type & Rating") or "")
        if route != "Skilled Worker":
            return {**base, "sponsor": False,
                    "confidence": "listed_other_route",
                    "route": route, "rating": rating}
        if "B rating" in rating:
            return {**base, "sponsor": True,
                    "confidence": "listed_b_rating",
                    "route": route, "rating": rating}
        return {**base, "sponsor": True, "confidence": "exact",
                "route": route, "rating": rating}
    return {**base, "sponsor": False, "confidence": "not_listed"}
