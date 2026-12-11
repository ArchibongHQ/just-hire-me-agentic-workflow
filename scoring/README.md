# Scoring, quality gate and opportunity model

Python 3.12, standard library only. Everything works on plain job
dicts — no database, network or account needed. Scores advise; they
never approve a role. Approval stays with the user.

## One-call evaluation

```python
from scoring import evaluate_opportunity

result = evaluate_opportunity(job, profile, master_text)
result["decision"]          # strong | stretch | manual-review | skip
result["decision_reasons"]  # why, in plain words
result["fit"]               # explainable breakdown (see below)
result["ghost_risk"]        # score, band, signals
result["quality_gate"]      # passed, hard_reasons, warnings
result["age"]               # true age, ring, date confidence
result["pay"], result["pay_screen"]
result["job"]               # canonicalised job dict
```

Pass `now=` (an aware datetime) for deterministic results in tests
and batch replays.

## Job dict

Canonical fields and accepted aliases live in `opportunity.py`
(`CANONICAL_FIELDS`, `ALIASES`): for example `role`/`job_title` map
to `title`, `posted_at` to `employer_posted_at`, `first_seen` to
`discovered_at`, `salary`/`compensation` to `pay_text`. Unknown keys
are preserved under `extra`. When two different values arrive for one
field, the canonical value is kept, an entry lands in
`ambiguity_flags`, and `verification_status` stays `needs_review` —
ambiguous data is never promoted to verified truth. `verified`
requires a company, a URL, evidence, and no ambiguity.

Useful optional inputs: `url_status`/`http_status`/`url_dead` (a
recorded liveness check; this package never fetches URLs),
`repost_count`, `evidence` (list), `provenance` (dict).

## Profile dict

All optional; missing pieces score cautiously or are excluded with
the gap shown, never guessed.

```python
profile = {
    "target_titles": ["product manager"],
    "target_families": ["product"],
    "blocked_titles": ["intern"],
    "target_level": "senior",          # intern..executive ladder
    "max_seniority_gap": 2,
    "home_country": "Exampleland",
    "regions": ["Example Region"],
    "work_authorizations": ["Exampleland"],
    "relocation_willing": True,
    "sponsorship_needed": False,
    "remote_only": False,
    "acceptable_work_modes": ["remote", "hybrid"],
    "compensation": {                  # floors/targets per currency
        "USD": {"floor": 100000, "target": 130000},
        "EUR": {"floor": 3000, "target": 4000, "period": "month"},
    },
    "require_pay_range": False,
    "channel_weights": {"aggregator": 30},   # overrides, clamped 0-100
    "role_families": {"craft": ["blacksmith"]},  # taxonomy override
    "proof_terms": {"licence": r"\blicen[cs]e\b"},
}
```

Role and location stay generic: places, families and currencies all
come from the profile. No currency conversion is attempted — pay in
a currency with no configured floor screens as `currency_mismatch`
and routes to manual review.

## What each module does

| Module | Job |
|---|---|
| `opportunity.py` | Canonical fields, aliases, ambiguity, provenance, verification, dedupe key |
| `freshness.py` | True age from employer vs discovery date, date confidence, rings (same thresholds as the state store), freshness decay |
| `compensation.py` | Pay parsing (symbols/codes, hourly–annual, ranges, `k` notation), annualising, pay-integrity flags (unpaid, equity-only, bond/fee, inverted/wide ranges), floor/target screening |
| `quality.py` | Deterministic gate: dead URL flag, stale age, thin content, red-flag language, seniority mismatch, missing company/title/URL, duplicates, pay and route blocks; structured rejection reasons; primary-path filtering |
| `ghost.py` | Ghost-job risk 0-100 with named signals (age, reposts, evergreen language, thin content, aggregator-only, …); flags, never deletes |
| `channels.py` | Channel classification (referral, employer ATS/site, boards, aggregator, social, …) and quality weights |
| `route.py` | Route realism from the profile: places, authorisations, relocation, sponsorship, work modes; hard blocks for impossible routes |
| `proof.py` | Proof-fit: proof demands in the description vs evidence in the master text, matched/missing listed |
| `textsim.py` | TF-IDF cosine text similarity (stdlib). Word overlap, honestly labelled — not a neural embedding |
| `taxonomy.py` | Generic role-family taxonomy (profile-extendable) and the seniority ladder |
| `fit.py` | Explainable fit: component scores, weights, point caps, bands (strong/good/stretch/weak), tailor/show bars, capped ghost penalty |
| `feedback.py` | Bounded feedback loop: small steps, ±5 per component, capped total, decay; cannot override the gate |
| `volume.py` | Volume cap by fit (daily/band/company caps, deferred with reasons) and outcome rates by band/channel |
| `evaluate.py` | The applicability decision: strong / stretch / manual-review / skip, with reasons and scores |
| `state_migration.py` | Optional persistence columns for the integrator (below) |

Fit components: `role_match`, `text_similarity`, `proof_fit`,
`route_realism`, `freshness`, `compensation`, `channel`. Weights,
caps and bars are config (`weights`, `caps`, `tailor_bar`,
`show_bar`, `feedback_adjustments`). A component with no data is
excluded, named in `missing_components`, and the remaining weights
renormalise. Point caps mean one strong signal cannot carry an
otherwise weak role.

## Optional state fields (integrator)

Nothing here requires a schema change. To persist results on the
existing `jobs` table, wire `state_migration.py` in as the next
migration version (it declares version 3, after the store's current
2), or call it once at startup:

```python
from scoring import apply_scoring_migration
added = apply_scoring_migration(conn)   # idempotent; [] when done
```

Columns added: `employer_posted_at`, `discovered_at`,
`date_confidence`, `ghost_risk_score`, `ghost_risk_band`,
`source_channel`, `channel_weight`, `route_realism_score`,
`proof_fit_score`, `text_similarity_score`, `pay_min_annual`,
`pay_max_annual`, `pay_currency`, `pay_period`,
`pay_integrity_flags` (JSON), `quality_gate_status`,
`rejection_reasons` (JSON), `applicability_decision`,
`fit_breakdown` (JSON), `seniority_level`, `verification_status`,
`ambiguity_flags` (JSON), `provenance` (JSON), `evidence` (JSON).
Existing `role_family`, `fit_score`, `ring` and `salary_*` columns
are reused as they are. `MIGRATION_SQL` holds the same column set as
plain SQL for a migration list; the apply function is the idempotent
form.

## Tests

```bash
cd scoring/tests && python3 -m unittest discover -v
# or, from the package root:
python3 -m unittest discover -s scoring/tests -v
```
