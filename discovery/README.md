# Discovery: sources, adapters, scheduling, health

Finds roles from official employer boards, offered feeds, community
threads, email alerts, and (optionally, keyed) an aggregator, and
returns every find as the same canonical job dict. Python standard
library only. Tests run offline against fixtures; no live network, no
account, no key.

This lane only finds roles. It never applies, never approves, and
never scrapes a rendered page. LinkedIn and Indeed are hunt-only:
find the role there, then hunt the external mirror (see
[Easy Apply mirror hunt](#easy-apply-mirror-hunt)). The standing rules
in `../RULEBOOK.md` bind everything here.

## The canonical job dict

Every adapter returns plain dicts with exactly these keys (built by
`canonical.make_job`):

| Key | Meaning |
|---|---|
| `source` | adapter id, e.g. `greenhouse`, `rss`, `hn_who_is_hiring` |
| `source_family` | `official` / `aggregator` / `community` / `regional_board` / `talent_platform` / `email_alert` / `manual` |
| `publisher` | who published the listing, for aggregators; labelled, never hidden |
| `external_id` | the source's own posting id |
| `company`, `title`, `location`, `workplace_type`, `department`, `employment_type` | as published; `workplace_type` normalised to remote/hybrid/onsite |
| `description` | plain text, HTML stripped |
| `job_url`, `apply_url`, `canonical_url` | posting URL, external apply URL when distinct, and the tracking-free URL used for dedupe |
| `date_posted`, `date_updated` | ISO 8601 UTC, or `None` when unknown |
| `date_source` | which field the posting date came from (`first_published`, `published_at`, `relative_hint`, `aggregator_posted_at`, `unknown`, …) |
| `posted_date_hint` | raw relative wording ("Posted 3 days ago") when that is all the source states |
| `hunt_only` | true when the role may be found here but never applied to here |
| `provenance` | small adapter extras (board token, feed title, alert query, salary…) |

**Date rule.** `date_posted` is *first publication* whenever the
source exposes it: Greenhouse `first_published` over `updated_at`,
Ashby `publishedAt`, Workable `published_on` over `created_at`, Atom
`published` over `updated`. An edit stamp never poses as the posting
date. Relative hints are resolved against a caller-supplied `now`
and kept verbatim. Unknown stays `None`, the fetch date and the
email date are never substituted. Freshness rings downstream depend
on this honesty.

## Source registry and the adapter contract

`registry.py` registers every source with its family, tier, access
mode, apply mode, default cadence, required config keys, and a
terms note. Families give the breadth taxonomy: **official**
(employer's own ATS board), **aggregator** (republished listings,
publisher labelled), **community** (human-written threads),
**regional_board**, **talent_platform**, **email_alert**, **manual**
(deep-link only).

One adapter per source. An adapter provides:

- `build_url(config) -> str`, or `build_request(config) -> (url, body)`
  for POST endpoints (Workday);
- `parse(payload, **context) -> list[dict]`: pure, fixture-testable,
  no network, no clock except an explicit `now=`;
- optionally `fetch(config, opener=None)`, the only impure step.

`registry.validate_adapter(source_id, adapter)` checks the contract.
Contract rules: public endpoints and offered feeds only; first-
publication dates; publisher labelling; keyed sources off by default;
failures reported to source health, never swallowed as empty success.

| Source | Tier | Family | Access | Cadence | Config |
|---|---|---|---|---|---|
| Greenhouse, Lever, Ashby | A | official | public API | 4h | board token / site / org |
| Workday, SmartRecruiters, Workable, Recruitee, Personio, Breezy | A | official | public API | 6h | see seed format |
| RSS/Atom (generic) | B | aggregator | feed | 6h | `feed_url` |
| Hacker News Who is hiring? | B | community | public API | 12h | `story_id` |
| Google Alerts | B | email_alert | email | 6h | `query` |
| JSearch | B | aggregator | keyed API, **off by default** | 12h | `query` + user key + budget |
| YC Work at a Startup | C | manual | deep-link | 24h | `query`, `role` |
| Regional / field boards | C | regional_board | manual sweep | weekly | board list |
| Talent platforms | C | talent_platform | profile | weekly | platform list |
| LinkedIn, Indeed | C | manual | **hunt-only** | 24h | None |

## Tier A: ATS public endpoints (`ats.py`)

URL builders + response parsers for the official boards, each
using the public, unauthenticated endpoint the board itself serves
to anonymous visitors:

| ATS | Endpoint | Posting date field |
|---|---|---|
| Greenhouse | `boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true` | `first_published` |
| Lever | `api.lever.co/v0/postings/{site}?mode=json` | `createdAt` (epoch ms) |
| Ashby | `api.ashbyhq.com/posting-api/job-board/{org}` | `publishedAt` (unlisted postings dropped) |
| Workday | `POST {tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}/jobs` | relative `postedOn` hint, kept verbatim |
| SmartRecruiters | `api.smartrecruiters.com/v1/companies/{id}/postings` | `releasedDate` |
| Workable | `apply.workable.com/api/v1/widget/accounts/{account}?details=true` | `published_on` |
| Recruitee | `{slug}.recruitee.com/api/offers/` | `published_at` (drafts dropped) |
| Personio | `{slug}.jobs.personio.com/xml` | `createdAt` |
| Breezy | `{slug}.breezy.hr/json` | `published_date` |
| BambooHR | `{slug}.bamboohr.com/careers/list` | none in list; stays unknown |
| JazzHR | `app.jazz.co/feeds/export/jobs/{slug}` (XML feed) | none in feed; stays unknown |
| Teamtailor | `{slug}.teamtailor.com/jobs.json` | `date_published` |
| Pinpoint | `{slug}.pinpointhq.com/postings.json` | none in feed; stays unknown |
| Rippling | `api.rippling.com/platform/api/ats/v2/board/{slug}/jobs` | none in list; stays unknown |
| iCIMS | `{portal}.icims.com/jobs/search?ss=1&in_iframe=1` | none in list; stays unknown |
| SAP SuccessFactors | `{host}/sitemal.xml` (public feed) | none in feed; stays unknown |
| Oracle HCM | `{host}/hcmRestApi/.../recruitingCEJobRequisitions` | `PostedDate` |
| ADP Workforce Now | `workforcenow.adp.com/.../job-requisitions?cid=..&ccId=..` | `postingDate` |
| Phenom | `POST {host}/widgets` on the branded careers host | `postedDate` |
| Eightfold | `{host}/api/pcsx/search?domain=..` | `postedTs` |

The second set lives in `ats_selected.py` and dispatches through
`ats.fetch` like the first. Host and slug seed values are validated
before any request. A board that refuses the public surface fails
into source health as degraded; it is never worked around with a
login, a key the user does not own, or a rendered-page crawl. The
iCIMS list is server-rendered HTML, one page per sweep, and a bot
shell parsing to zero is recorded, never read as proof roles closed.

## Safety checks (`safety.py`, `scan_history.py`)

Before tailoring, `dedup_precheck` proves duplicates in layers:
canonical URL, source plus external id, then company plus title plus
location. Company plus title alone is possible, not duplicate, and
carries a repost flag with reasons. A repost flag never gates saving
or applying. `liveness_check` climbs a ladder: recorded closure
evidence, the employer board record, then the posting page. Unknown
closes nothing. `ScanHistory` records each sweep with no model call:
found, new, gone, duplicates, saved, and the error kind when a board
fails. A failed run records no diff, so an outage cannot close roles.

```python
from discovery import ats
jobs = ats.fetch("greenhouse",
                 {"board_token": "examplefintech",
                  "company": "Example Fintech Ltd"})
# or, offline: ats.parse("greenhouse", payload, company=..., board_token=...)
```

**User-Agent note.** Several of these endpoints answer `403` to the
default `Python-urllib` agent string while serving the same payload
to ordinary browsers. `fetch.py` therefore sends a real browser
User-Agent by default. That is not a disguise for scraping, the
endpoints are public and the rate is one board sweep per cadence:
it is the difference between the endpoint working and not. Pass
`user_agent=` to identify your own client instead. One request per
board per run, 30s timeout, 10 MB cap; do not tighten cadences to
hammer a board.

## Employer seed list (`seeds.py`)

Tier A is driven by a user-owned seed list of target employers and
the board each publishes on. Board tokens are explicit, never
guessed, a wrong token fetches another company's board.

```json
[
  {"company": "Example Fintech Ltd", "ats": "greenhouse",
   "board_token": "examplefintech", "priority": 1},
  {"company": "Example Bank Group", "ats": "workday",
   "tenant": "examplebank", "site": "External", "wd_host": "wd5"},
  {"company": "Local Example Ltd", "ats": "manual",
   "notes": "No public endpoint; weekly manual sweep."}
]
```

Required keys per ATS: greenhouse `board_token`, lever `site`,
ashby `org`, workday `tenant` + `site`, smartrecruiters
`company_id`, workable `account`, recruitee/personio/breezy
`company_slug`. Optional: `priority` (lower hunts first), `notes`,
`wd_host`, `domain`. CSV with the same headers also loads.
`load_seeds(path)` validates and reports *every* problem at once;
`expand_to_sources(seeds)` turns fetchable seeds into scheduler
instances. A `manual` seed records a target with no public endpoint;
it joins the weekly sweep instead of inventing an endpoint. Example:
`fixtures/employer_seeds.example.json`.

## Feeds, community, alerts

- **`feeds.py`**: one generic RSS 2.0 / Atom adapter for any board
  that offers a feed. Register each named board feed as a config
  (`feed_url`, optional `company`/`publisher` labels). Only offered
  feeds; a rendered page is never scraped. "Company: Role" and
  "Role at Company" titles are split; undated items stay undated.
- **`community.py`**: Hacker News "Who is hiring?" parser for both
  the Algolia and Firebase public API shapes. Top-level comments
  only; the conventional `Company | Role | Location` first line is
  split, the first external link becomes the job URL, contact email
  is captured in provenance. Human-written posts: verify on the
  employer's page before tailoring.
- **YC Work at a Startup**: manual/deep-link registry entry only
  (`registry.yc_deep_link(query, role, location)`). No scraping; a
  startup found there becomes a Tier A seed via its own ATS board.
- **`alerts.py`**: Google Alerts email parser. Unwraps
  `google.com/url?...&url=` result links, drops Google's own
  settings/help links, flags hunt-only targets. An alert is a lead:
  `date_posted` is always `None`, the email date lives in
  provenance, and the real posting date comes from following the
  link. Mailbox fetching belongs to the email lane; this parses what
  it is handed.

## Easy Apply mirror hunt (`mirror.py`)

A role found on a hunt-only platform is a lead, not an application
route. `plan_mirror_hunt(job)` returns search queries (company +
title scoped to known ATS domains first, then unscoped) and the hunt
rules. `classify_url(url)` sorts candidates into `official_ats`,
`employer_site`, `blocked`, `unknown`; `rank_mirror_candidates(job,
urls)` ranks the external mirrors and reports blocked URLs
separately. `BLOCKED_APPLY_DOMAINS` (LinkedIn, Indeed, Glassdoor,
and other in-platform-apply aggregators) must never receive an
application from this workflow. If no mirror exists, record "only
in-platform apply found" and stop, never fall back to Easy Apply.

## Regional boards and talent platforms (`regional.py`)

Regional/field boards (examples shipped: Jobberman, MyJobMag, Hot
Nigerian Jobs, swap per user region/field) run as a **weekly manual
sweep**: configured board list, `sweep_due()` check, and a
record-per-find checklist. `access: "crawl"` is rejected by
validation; a board that offers a feed moves to the `rss` source.
Talent platforms (examples: Andela, Turing) are profile-first: the
deliverable is the profile checklist in
[`TALENT-PLATFORMS.md`](TALENT-PLATFORMS.md) (rendered by
`regional.render_talent_checklist()`), re-checked weekly. Nothing is
scraped; the user maintains the profile and accepts matches
personally.

## Scheduler and source health

`scheduler.due_sources(instances, now=..., last_runs=...,
health_by_instance=...)` is a pure calculator: never-run sources are
due, disabled sources never are, degraded sources back off (cadence
×4), and due sources sort by relative overdue-ness then seed
priority. `schedule_summary()` gives status-screen counts.

`health.HealthLog` appends one record per attempt (JSON Lines file
optional): success with jobs found, zero jobs on a quiet board is
still success, or failure with a classified `error_kind`
(`http_403`, `http_404`, `http_429_rate_limited`, `timeout`,
`bad_payload`, `network`). Query strings are stripped before
logging, so keys never reach the log. `evaluate_health()` marks a
source **degraded** after 3 consecutive failures or silence beyond
3× its cadence; degraded sources are backed off and surfaced, never
silently dropped, a 404ing board may have moved, not closed.

## Keyed aggregator and the paid-source budget

`jsearch.py` is optional and fenced twice: **off without the user's
own API key** (none bundled, none read from a file, never logged),
and every call passes `budget.BudgetGuard`, whose **default limit is
zero**, so even with a key, nothing runs until the user sets a
spend budget (money and/or call count, per period). Every result
labels its `publisher`; a hunt-only publisher's listing is marked
`hunt_only` with no apply URL; dates carry
`date_source="aggregator_posted_at"` because republication dates can
lag the employer's own. There is no paid-actor/scraping-service
integration; the generic keyed slot above is the whole surface.

## Terms of service, in one place

- Public board endpoints and offered feeds only. No scraping
  rendered pages, no login walls, no cookies, no CAPTCHA handling.
- No apply automation anywhere in this package; applying happens on
  the employer's page, after user approval, in the submission lane.
- LinkedIn and Indeed: hunt-only, always. No Easy Apply.
- Boards that forbid crawling are manual-sweep sources.
- One sweep per source per cadence; degraded sources back off.
- Keyed/paid sources: user's own key, user's explicit budget,
  default zero.

## Tests

```bash
python3 -m unittest discover -s discovery/tests -v
```

Tests over synthetic fixtures (`fixtures/`): all ATS
parsers and URL builders, RSS/Atom, both Hacker News shapes, Google
Alerts email, registry contract, seed loading/validation, health
degradation, scheduler due/backoff ordering, mirror hunt and blocked
list, regional sweep validation, talent checklist doc parity,
JSearch publisher labelling and key/budget refusals, and the budget
guard. Fetch paths are exercised only through fake openers, the
suite makes no network calls.
