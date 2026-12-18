"""Phase 1 proof spine logic (v0.8.0, PRD P1).

Pure functions plus thin orchestration over the state store.
Claims about the user come only from what a source actually says:
file text (PDF, DOCX, TXT, MD extracted by existing paths), JSON
Resume, or manual text. Nothing is invented. A missing location
says not_stated. Ingested claims start unreviewed, and unreviewed
claims never explain a role or feed fit until the user reviews
them. Matching is rules only: the semantic component is an offline
hashing-vector cosine, labelled as such, with no model download
and no network. Fit v2 is surfacing only; it never changes the
stored fit score, the fit bar, or any approval decision.

Standard library only. No secrets, no guessing.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter

FIT_MODEL_VERSION = "fit-v2-rules-hash-1"
SEMANTIC_METHOD = "offline_hash_rules_only_no_model"
SEMANTIC_LABEL = "Offline hash similarity, rules only, no model"
MAX_CLAIMS_PER_INGEST = 500
MAX_REQUIREMENTS = 20

# Section heading families. Non-tech CVs first-class: clinical,
# teaching, legal, finance, operations, sales, hospitality, trades.
_SECTION_KINDS = (
    (("clinical experience", "nursing experience", "patient care",
      "ward experience", "healthcare experience"), "experience"),
    (("teaching experience", "classroom experience",
      "education experience", "tutoring"), "experience"),
    (("practice history", "legal experience", "casework",
      "litigation"), "experience"),
    (("work experience", "professional experience", "experience",
      "employment history", "employment", "work history",
      "career history", "roles", "positions"), "experience"),
    (("skills", "competencies", "core competencies", "expertise",
      "technical skills", "clinical skills", "key skills"), "skill"),
    (("qualifications", "licences", "licenses", "certifications",
      "certificates", "registrations", "credentials",
      "professional memberships", "memberships"), "certification"),
    (("education", "academic history", "training",
      "professional development"), "education"),
    (("projects", "portfolio", "selected work"), "project"),
    (("achievements", "awards", "honours", "honors",
      "accomplishments"), "achievement"),
    (("languages",), "language"),
    (("publications", "research"), "project"),
    (("volunteer", "volunteering", "community", "service"),
     "experience"),
    (("summary", "profile", "about", "objective",
      "professional summary"), "summary"),
    (("responsibilities", "duties", "key duties"),
     "responsibility"),
)

_CONTACT_RE = re.compile(
    r"(@|https?://|www\.|linkedin\.com|github\.com|"
    r"\+\d[\d\s()-]{7,}\d)", re.IGNORECASE)
_BULLET_RE = re.compile(r"^\s*(?:[-*•·▪◦]|\d+[.)])\s+(.*)$")
_DATE_ONLY_RE = re.compile(
    r"^[\d\s/.,()\-\u2013\u2014]+$|"
    r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
    r"\s+\d{4}(\s*[-\u2013\u2014]\s*(present|current|\w+\s+\d{4}))?$",
    re.IGNORECASE)
_LOCATION_LABEL_RE = re.compile(
    r"^\s*(?:location|based in|address|residence)\s*[:\-]\s*(.+)$",
    re.IGNORECASE | re.MULTILINE)

_STOPWORDS = set(
    "the and for with you your our are will this that from have has "
    "who work working team role job years year experience strong "
    "ability skills including etc within across into about their "
    "they them then than more most other such each all any can may "
    "should would must required requirement requirements".split())
_TOKEN_RE = re.compile(r"[a-z][a-z0-9+#.-]{1,30}")


def _clean(text) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip(" \t-•·")


def _tokens(text) -> list:
    return [t for t in _TOKEN_RE.findall(str(text or "").lower())
            if len(t) >= 2 and t not in _STOPWORDS]


def detect_location(text):
    """(location, status). Labelled lines only; never guessed."""
    match = _LOCATION_LABEL_RE.search(str(text or ""))
    if match:
        location = _clean(match.group(1))
        # A location line that is really contact detail is not one.
        if location and "@" not in location and len(location) <= 80:
            return location, "detected"
    return None, "not_stated"


def _section_kind(line: str):
    lowered = _clean(line).lower().strip(":")
    if len(lowered) > 48:
        return None
    for names, kind in _SECTION_KINDS:
        if lowered in names:
            return kind
    for names, kind in _SECTION_KINDS:
        for name in names:
            if lowered.startswith(name) and len(lowered) <= len(name) + 12:
                return kind
    return None


def parse_text_claims(text, cap=MAX_CLAIMS_PER_INGEST) -> dict:
    """Claims from CV or manual text. Report: pulled, skipped, capped.

    Bullets and substantive lines under known sections become
    claims. Skills lines split into one claim per skill. Contact
    lines, headings, date-only lines, duplicates and fragments are
    skipped and counted. The header (name, contact) never becomes
    a claim."""
    claims = []
    seen = set()
    skipped = 0
    capped = 0
    kind = None
    section = None
    lines = str(text or "").splitlines()
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        heading = _section_kind(line.lstrip("#").strip())
        if heading is not None:
            kind, section = heading, _clean(line.lstrip("#"))
            continue
        if kind is None:
            # Header block before the first section: name and
            # contact detail, not claims.
            skipped += 1
            continue
        bullet = _BULLET_RE.match(line)
        body = _clean(bullet.group(1) if bullet else line)
        if not body or _CONTACT_RE.search(body) \
                or _DATE_ONLY_RE.match(body):
            skipped += 1
            continue
        pieces = [body]
        if kind == "skill" and not bullet:
            pieces = [_clean(p) for p in re.split(r"[,;|]", body)
                      if _clean(p)]
        elif kind == "skill" and "," in body and len(body) > 40:
            pieces = [_clean(p) for p in re.split(r"[,;|]", body)
                      if _clean(p)]
        for piece in pieces:
            if len(piece) < 3 or _CONTACT_RE.search(piece):
                skipped += 1
                continue
            key = (kind, piece.lower())
            if key in seen:
                skipped += 1
                continue
            seen.add(key)
            if len(claims) >= cap:
                capped += 1
                continue
            claims.append({"kind": kind, "text": piece,
                           "section": section, "detail": {}})
    location, location_status = detect_location(text)
    return {"claims": claims, "pulled": len(claims),
            "skipped": skipped, "capped": capped,
            "location": location, "location_status": location_status}


def parse_json_resume(data, cap=MAX_CLAIMS_PER_INGEST) -> dict:
    """Claims from a JSON Resume document. Present fields only."""
    data = data if isinstance(data, dict) else {}
    claims = []
    seen = set()
    skipped = 0
    capped = 0

    def add(kind, text, section, detail=None):
        nonlocal skipped, capped
        piece = _clean(text)
        if len(piece) < 3:
            skipped += 1
            return
        key = (kind, piece.lower())
        if key in seen:
            skipped += 1
            return
        seen.add(key)
        if len(claims) >= cap:
            capped += 1
            return
        claims.append({"kind": kind, "text": piece,
                       "section": section, "detail": detail or {}})

    basics = data.get("basics") or {}
    if basics.get("summary"):
        add("summary", basics["summary"], "Summary")
    if basics.get("label"):
        add("summary", basics["label"], "Summary")
    location = None
    raw_location = basics.get("location") or {}
    if isinstance(raw_location, dict):
        parts = [raw_location.get(k) for k in
                 ("city", "region", "countryCode")]
        parts = [str(p).strip() for p in parts if p]
        if parts:
            location = ", ".join(parts)
    elif raw_location:
        location = str(raw_location).strip() or None

    for entry in data.get("work") or []:
        if not isinstance(entry, dict):
            skipped += 1
            continue
        detail = {k: entry[k] for k in
                  ("name", "position", "startDate", "endDate")
                  if entry.get(k)}
        if entry.get("summary"):
            add("experience", entry["summary"], "Work", detail)
        for highlight in entry.get("highlights") or []:
            add("experience", highlight, "Work", detail)
        if entry.get("position") and not entry.get("highlights") \
                and not entry.get("summary"):
            add("experience", entry["position"], "Work", detail)
    for entry in data.get("volunteer") or []:
        if isinstance(entry, dict):
            for highlight in entry.get("highlights") or []:
                add("experience", highlight, "Volunteer")
            if entry.get("summary"):
                add("experience", entry["summary"], "Volunteer")
    for entry in data.get("education") or []:
        if not isinstance(entry, dict):
            continue
        label = " ".join(str(entry[k]) for k in
                         ("studyType", "area", "institution")
                         if entry.get(k))
        if label:
            add("education", label, "Education")
        for course in entry.get("courses") or []:
            add("education", course, "Education")
    for entry in data.get("skills") or []:
        if not isinstance(entry, dict):
            continue
        keywords = entry.get("keywords") or []
        if keywords:
            for keyword in keywords:
                add("skill", keyword, "Skills")
        elif entry.get("name"):
            add("skill", entry["name"], "Skills")
    for entry in data.get("projects") or []:
        if not isinstance(entry, dict):
            continue
        if entry.get("description"):
            add("project", entry["description"], "Projects")
        for highlight in entry.get("highlights") or []:
            add("project", highlight, "Projects")
        if entry.get("name") and not entry.get("description") \
                and not entry.get("highlights"):
            add("project", entry["name"], "Projects")
    for entry in data.get("certificates") or []:
        if isinstance(entry, dict) and entry.get("name"):
            add("certification", entry["name"], "Certificates")
    for entry in data.get("awards") or []:
        if isinstance(entry, dict):
            add("achievement",
                entry.get("summary") or entry.get("title") or "",
                "Awards")
    for entry in data.get("publications") or []:
        if isinstance(entry, dict) and entry.get("name"):
            add("project", entry["name"], "Publications")
    for entry in data.get("languages") or []:
        if isinstance(entry, dict) and entry.get("language"):
            label = entry["language"]
            if entry.get("fluency"):
                label = f"{label} ({entry['fluency']})"
            add("language", label, "Languages")
    return {"claims": claims, "pulled": len(claims),
            "skipped": skipped, "capped": capped,
            "location": location,
            "location_status": "detected" if location
            else "not_stated"}


def content_hash(kind: str, text=None, json_data=None) -> str:
    if json_data is not None:
        canonical = json.dumps(json_data, sort_keys=True,
                               ensure_ascii=False)
    else:
        canonical = re.sub(r"\s+", " ", str(text or "")).strip()
    return hashlib.sha256(
        f"{kind}\n{canonical}".encode("utf-8")).hexdigest()


def ingest_source(store, kind, label=None, filename=None, text=None,
                  json_data=None, reviewed=False,
                  cap=MAX_CLAIMS_PER_INGEST) -> dict:
    """Ingest one source into the ledger. Idempotent by kind+hash.

    A repeat ingest pulls nothing and says duplicate_source. New
    claims start unreviewed unless reviewed is explicit."""
    if kind == "json_resume":
        if json_data is None and text:
            json_data = json.loads(text)
        parsed = parse_json_resume(json_data or {}, cap=cap)
        digest = content_hash(kind, json_data=json_data or {})
    else:
        parsed = parse_text_claims(text or "", cap=cap)
        digest = content_hash(kind, text=text or "")
    source, created = store.upsert_profile_source(
        kind=kind, label=label or filename or kind,
        filename=filename, content_hash=digest,
        location=parsed["location"],
        location_status=parsed["location_status"],
        metadata={"pulled": parsed["pulled"],
                  "skipped": parsed["skipped"],
                  "capped": parsed["capped"]})
    if not created:
        return {"source": source, "duplicate_source": True,
                "pulled": 0, "skipped": parsed["pulled"]
                + parsed["skipped"], "capped": parsed["capped"],
                "location": source.get("location"),
                "location_status": source["location_status"],
                "by_kind": {},
                "note": "Same source already in the ledger; "
                        "nothing pulled twice."}
    pulled = 0
    skipped = parsed["skipped"]
    by_kind = Counter()
    for claim in parsed["claims"]:
        _row, was_created = store.upsert_claim(
            source["id"], kind=claim["kind"], text=claim["text"],
            section=claim.get("section"),
            detail=claim.get("detail") or {}, reviewed=reviewed)
        if was_created:
            pulled += 1
            by_kind[claim["kind"]] += 1
        else:
            skipped += 1
    return {"source": source, "duplicate_source": False,
            "pulled": pulled, "skipped": skipped,
            "capped": parsed["capped"],
            "location": parsed["location"],
            "location_status": parsed["location_status"],
            "by_kind": dict(by_kind),
            "reviewed": bool(reviewed),
            "note": ("Claims start unreviewed and are not used "
                     "until reviewed." if not reviewed else
                     "Claims marked reviewed on ingest.")}


def backfill_master_claims(store, master_texts: dict,
                           dry_run=True) -> dict:
    """Backfill claims from master CV twins only.

    ``master_texts`` maps twin format to extracted text. Dry-run is
    the default and saves nothing. A real run ingests each twin as
    a master_cv source with claims unreviewed: backfilled claims
    are never auto-used before review. Twin duplicates are counted
    in the dry-run report."""
    per_twin = {}
    seen = set()
    would_pull = 0
    twin_duplicates = 0
    skipped = 0
    capped = 0
    for fmt, text in sorted((master_texts or {}).items()):
        if not str(text or "").strip():
            per_twin[fmt] = {"pulled": 0, "note": "no text held"}
            continue
        parsed = parse_text_claims(text)
        fresh = 0
        for claim in parsed["claims"]:
            key = (claim["kind"], claim["text"].lower())
            if key in seen:
                twin_duplicates += 1
            else:
                seen.add(key)
                fresh += 1
        would_pull += fresh
        skipped += parsed["skipped"]
        capped += parsed["capped"]
        per_twin[fmt] = {"parsed": parsed["pulled"], "fresh": fresh,
                         "skipped": parsed["skipped"],
                         "capped": parsed["capped"],
                         "location_status":
                             parsed["location_status"]}
    report = {"dry_run": bool(dry_run), "would_pull": would_pull,
              "twin_duplicates": twin_duplicates,
              "skipped": skipped, "capped": capped,
              "per_twin": per_twin,
              "reviewed_before_use": True,
              "note": "Backfilled claims start unreviewed and are "
                      "not used until reviewed."}
    if dry_run:
        report["pulled"] = 0
        return report
    pulled = 0
    sources = []
    for fmt, text in sorted((master_texts or {}).items()):
        if not str(text or "").strip():
            continue
        result = ingest_source(
            store, kind="master_cv",
            label=f"Master CV ({fmt})", filename=f"master.{fmt}",
            text=text, reviewed=False)
        pulled += result["pulled"]
        sources.append(result["source"]["id"])
    report["pulled"] = pulled
    report["source_ids"] = sources
    return report


# Requirement weight provenance: the posting's own wording decides.
# Must-have wording weighs 3, plain requirement wording 2, and
# preferred wording 1. Every weight carries its source and reason,
# so a score can always answer "why does this requirement count
# more" without guessing.
_MUST_HAVE_CUES = ("must", "required", "essential", "minimum",
                   "mandatory", "you bring", "we require")
_PREFERRED_CUES = ("nice to have", "preferred", "bonus", "a plus",
                   "ideally", "advantage")

_REQUIREMENT_CUES = (
    "required", "must", "essential", "experience with",
    "experience in", "proficient", "knowledge of", "ability to",
    "qualified", "licence", "license", "certified", "degree in",
    "you will", "responsible for", "skilled in", "familiar with",
    "nice to have", "preferred", "bonus",
)


def extract_requirements(job: dict) -> list:
    """Requirement lines from a job description. Cues only, capped."""
    description = str(job.get("job_description")
                      or job.get("description") or "")
    pieces = []
    for raw in description.splitlines():
        line = raw.strip()
        bullet = _BULLET_RE.match(line)
        if bullet:
            pieces.append(_clean(bullet.group(1)))
        elif line:
            pieces.extend(_clean(p) for p in
                          re.split(r"(?<=[.!?])\s+", line))
    requirements = []
    seen = set()
    for piece in pieces:
        lowered = piece.lower()
        if len(piece) < 12 or len(piece) > 300:
            continue
        if not any(cue in lowered for cue in _REQUIREMENT_CUES):
            continue
        key = lowered
        if key in seen:
            continue
        seen.add(key)
        must = next((cue for cue in _MUST_HAVE_CUES
                     if cue in lowered), None)
        preferred = next((cue for cue in _PREFERRED_CUES
                          if cue in lowered), None)
        if must:
            weight, reason = 3, f"must-have wording: {must!r}"
        elif preferred:
            weight, reason = 1, f"preferred wording: {preferred!r}"
        else:
            weight, reason = 2, "plain requirement wording"
        requirements.append({
            "text": piece, "kind": "requirement",
            "source_text": piece, "weight": weight,
            "weight_source": "posting_wording",
            "weight_reason": reason})
        if len(requirements) >= MAX_REQUIREMENTS:
            break
    return requirements


def _overlap(requirement_text: str, claim_text: str) -> float:
    req = set(_tokens(requirement_text))
    claim = set(_tokens(claim_text))
    if not req or not claim:
        return 0.0
    return len(req & claim) / len(req)


def match_claims(requirements: list, claims: list) -> list:
    """Best reviewed claim per requirement, with overlap strength."""
    reviewed = [c for c in claims or [] if c.get("reviewed")]
    matched = []
    for requirement in requirements:
        best = None
        best_strength = 0.0
        for claim in reviewed:
            strength = _overlap(requirement["text"], claim["text"])
            if strength > best_strength:
                best, best_strength = claim, strength
        matched.append({
            "requirement": requirement,
            "claim": best if best_strength > 0.25 else None,
            "strength": round(best_strength, 3),
        })
    return matched


def explain_role(job: dict, claims: list, fit=None) -> dict:
    """Why this role, why now, what is missing, citing claims.

    Reviewed claims only. The explanation cites at least two claims
    and one gap, or it says insufficient evidence plainly."""
    requirements = extract_requirements(job)
    matched = match_claims(requirements, claims)
    cited = []
    why = []
    gaps = []
    for entry in matched:
        claim = entry["claim"]
        if claim is not None:
            if claim["id"] not in cited:
                cited.append(claim["id"])
            why.append(
                f"Requirement \"{entry['requirement']['text']}\" "
                f"is covered by claim {claim['id']}: "
                f"\"{claim['text']}\"")
        else:
            gaps.append(
                f"No reviewed claim covers: "
                f"{entry['requirement']['text']}")
    unreviewed = [c for c in claims or [] if not c.get("reviewed")]
    if unreviewed and gaps:
        gaps.append(
            f"{len(unreviewed)} claim(s) are still unreviewed and "
            "were not used here.")
    ring = str(job.get("ring") or "unknown")
    posted = job.get("date_posted") or job.get("posted_at")
    if ring == "ring1":
        why_now = "Posted under 24 hours ago (ring1); early "
        why_now += "applications face a shorter queue."
    elif ring == "ring2":
        why_now = "Posted 1 to 7 days ago (ring2); still fresh."
    elif ring == "ring3":
        why_now = ("Posted 8 to 30 days ago (ring3); check the "
                   "posting is still open.")
    elif posted:
        why_now = f"Posting date recorded as {posted}."
    else:
        why_now = ("Posting date unknown; freshness is not "
                   "guessed.")
    fit_score = job.get("fit_score")
    if fit_score is not None:
        why_now += f" Stored fit score is {fit_score}."
    insufficient = len(cited) < 2 or not gaps
    result = {
        "job_id": job.get("id"),
        "title": job.get("title") or "",
        "company": job.get("company") or "",
        "why_this_role": why,
        "why_now": why_now,
        "what_is_missing": gaps,
        "cited_claim_ids": cited,
        "requirements": [
            {"text": entry["requirement"]["text"],
             "claim_id": entry["claim"]["id"]
             if entry["claim"] else None,
             "strength": entry["strength"]}
            for entry in matched],
        "insufficient_evidence": insufficient,
        "reviewed_claims_used": len(
            [c for c in claims or [] if c.get("reviewed")]),
        "note": ("Reviewed claims only. Record-only explanation; "
                 "it changes no decision, threshold or approval."),
    }
    if insufficient:
        result["note"] = (
            "Insufficient evidence: fewer than two reviewed claims "
            "cover this role, or no gap could be named from its "
            "requirements. Review more claims or add a source. "
            + result["note"])
    if fit is not None:
        result["fit_v2"] = fit
    return result


def _hash_vector(text: str, dims: int = 256) -> list:
    """Signed feature-hashing vector. Offline, deterministic."""
    vector = [0.0] * dims
    for token in _tokens(text):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:2], "little") % dims
        sign = 1.0 if digest[2] % 2 == 0 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(v * v for v in vector))
    if norm:
        vector = [v / norm for v in vector]
    return vector


def offline_hash_similarity(text_a: str, text_b: str) -> dict:
    vec_a = _hash_vector(text_a)
    vec_b = _hash_vector(text_b)
    cosine = sum(a * b for a, b in zip(vec_a, vec_b))
    shared = sorted(set(_tokens(text_a)) & set(_tokens(text_b)))
    return {"similarity": round(cosine, 4),
            "score": round(max(0.0, cosine) * 100, 1),
            "shared_terms": shared[:15],
            "method": SEMANTIC_METHOD, "label": SEMANTIC_LABEL}


# Bounded feedback: one signal moves a component by one point, each
# component caps at 5, the total across components caps at 10.
MAX_COMPONENT_ADJUSTMENT = 5.0
MAX_TOTAL_ADJUSTMENT = 10.0
_FEEDBACK_SIGNALS = {
    "user_good": 1, "user_bad": -1, "applied": 1, "skipped": -1,
    "response": 1, "interview": 1, "offer": 1, "rejection": -1,
    "no_response": -1,
}
FIT_COMPONENTS = ("role_match", "proof_coverage", "semantic",
                  "freshness", "eligibility")


def _clamp_feedback(adjustments: dict) -> dict:
    total = sum(abs(v) for v in adjustments.values())
    if total <= MAX_TOTAL_ADJUSTMENT or total == 0:
        return adjustments
    scale = MAX_TOTAL_ADJUSTMENT / total
    return {k: round(v * scale, 3)
            for k, v in adjustments.items()}


def apply_fit_feedback(state, signal, components=None) -> dict:
    state = state or {"adjustments": {}, "events": 0}
    adjustments = dict(state.get("adjustments") or {})
    direction = _FEEDBACK_SIGNALS.get(str(signal).strip().lower(), 0)
    if direction:
        for name in components or []:
            if name not in FIT_COMPONENTS:
                continue
            value = adjustments.get(name, 0.0) + direction * 1.0
            adjustments[name] = round(max(
                -MAX_COMPONENT_ADJUSTMENT,
                min(MAX_COMPONENT_ADJUSTMENT, value)), 3)
    return {"adjustments": _clamp_feedback(adjustments),
            "events": int(state.get("events") or 0) + 1,
            "last_signal": signal,
            "bounds": {"per_component": MAX_COMPONENT_ADJUSTMENT,
                       "total": MAX_TOTAL_ADJUSTMENT}}


_FIT_WEIGHTS = {"role_match": 0.30, "proof_coverage": 0.30,
                "semantic": 0.20, "freshness": 0.10,
                "eligibility": 0.10}


def fit_v2(job: dict, profile=None, master_text="",
           claims=None, feedback_state=None) -> dict:
    """Explainable fit breakdown, surfacing only.

    Components with no data are excluded and weights renormalised;
    missing data is shown as missing. The stored fit score and the
    fit bar are untouched."""
    profile = profile or {}
    claims = claims or []
    reviewed = [c for c in claims if c.get("reviewed")]
    title = str(job.get("title") or "").lower()
    targets = [str(t).lower() for t in
               (profile.get("target_titles") or [])]
    if targets and any(t in title or title in t for t in targets):
        role = {"score": 100.0,
                "reasons": ["title matches a target title"]}
    elif targets:
        role = {"score": 30.0,
                "reasons": ["title outside profile targets"]}
    elif title and any(title.split()[0] in c["text"].lower()
                       for c in reviewed if title.split()):
        role = {"score": 60.0,
                "reasons": ["reviewed claims mention this role"]}
    else:
        role = {"score": None,
                "reasons": ["no target titles configured"]}

    requirements = extract_requirements(job)
    if requirements and reviewed:
        matched = match_claims(requirements, claims)
        covered = sum(1 for entry in matched if entry["claim"])
        total_weight = sum(
            entry["requirement"].get("weight", 2) for entry in matched)
        covered_weight = sum(
            entry["requirement"].get("weight", 2)
            for entry in matched if entry["claim"])
        proof = {
            "score": round(
                100.0 * covered_weight / total_weight, 1)
            if total_weight else 0.0,
            "weight_provenance": [
                {"requirement": entry["requirement"]["text"],
                 "weight": entry["requirement"].get("weight", 2),
                 "weight_source": entry["requirement"].get(
                     "weight_source", "posting_wording"),
                 "weight_reason": entry["requirement"].get(
                     "weight_reason", ""),
                 "covered": bool(entry["claim"])}
                for entry in matched],
            "reasons": [f"{covered} of {len(matched)} "
                        "requirements covered by reviewed claims, "
                        f"weighted {covered_weight} of "
                        f"{total_weight} by posting wording"]}
    elif requirements:
        proof = {"score": 0.0,
                 "reasons": ["no reviewed claims yet"]}
    else:
        proof = {"score": None,
                 "reasons": ["no requirements extracted"]}

    claim_text = "\n".join(c["text"] for c in reviewed)
    profile_text = claim_text or str(master_text or "")
    description = str(job.get("job_description")
                      or job.get("description") or "")
    if profile_text and description:
        similarity = offline_hash_similarity(profile_text,
                                             description)
        semantic = {"score": similarity["score"],
                    "method": SEMANTIC_METHOD,
                    "label": SEMANTIC_LABEL,
                    "shared_terms": similarity["shared_terms"],
                    "reasons": [SEMANTIC_LABEL + "; shared: "
                                + ", ".join(
                                    similarity["shared_terms"][:5])]}
    else:
        semantic = {"score": None, "method": SEMANTIC_METHOD,
                    "label": SEMANTIC_LABEL,
                    "reasons": ["no profile text or description"]}

    ring = str(job.get("ring") or "unknown")
    freshness_scores = {"ring1": 100.0, "ring2": 75.0,
                        "ring3": 40.0, "stale": 10.0}
    if ring in freshness_scores:
        freshness = {"score": freshness_scores[ring],
                     "reasons": [f"ring {ring}"]}
    else:
        freshness = {"score": None,
                     "reasons": ["posting date unknown"]}

    eligibility = str(job.get("eligibility") or "unclear")
    if eligibility == "country_restricted":
        elig = {"score": 0.0,
                "reasons": ["country restricted"]}
    elif eligibility == "unclear":
        elig = {"score": None,
                "reasons": ["eligibility unclear, no restriction "
                            "evidence"]}
    else:
        elig = {"score": 100.0,
                "reasons": [f"eligibility {eligibility}"]}

    components = {"role_match": role, "proof_coverage": proof,
                  "semantic": semantic, "freshness": freshness,
                  "eligibility": elig}
    adjustments = _clamp_feedback({
        k: max(-MAX_COMPONENT_ADJUSTMENT,
               min(MAX_COMPONENT_ADJUSTMENT, float(v)))
        for k, v in ((feedback_state or {}).get("adjustments")
                     or {}).items() if k in FIT_COMPONENTS})
    present = {name: comp for name, comp in components.items()
               if comp.get("score") is not None}
    total_weight = sum(_FIT_WEIGHTS[name] for name in present) or 1.0
    breakdown = {}
    subtotal = 0.0
    for name, comp in components.items():
        entry = dict(comp)
        adjustment = adjustments.get(name, 0.0)
        entry["feedback_adjustment"] = adjustment
        if name in present:
            adjusted = max(0.0, min(100.0,
                                    float(comp["score"])
                                    + adjustment))
            weight = _FIT_WEIGHTS[name] / total_weight
            points = adjusted * weight
            subtotal += points
            entry["weight"] = round(weight, 4)
            entry["points"] = round(points, 2)
        else:
            entry["weight"] = 0.0
            entry["points"] = 0.0
            entry["reasons"] = list(comp.get("reasons") or []) + [
                "excluded; weights renormalised"]
        breakdown[name] = entry
    score = round(max(0.0, min(100.0, subtotal)), 1)
    band = ("strong" if score >= 75 else "good" if score >= 60
            else "stretch" if score >= 45 else "weak")
    return {"score": score, "band": band, "components": breakdown,
            "fit_model_version": FIT_MODEL_VERSION,
            "semantic_method": SEMANTIC_METHOD,
            "semantic_label": SEMANTIC_LABEL,
            "feedback_adjustments": adjustments,
            "stored_fit_score": job.get("fit_score"),
            "note": "Surfacing only. Stored fit score, fit bar "
                    "and approval are unchanged."}
