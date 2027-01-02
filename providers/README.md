# Providers: Firecrawl-agnostic data layer

One interface per capability, many interchangeable adapters. The hunt is
never locked to one vendor: free tiers run first, every result names the
tier that served it, and paid spend is off until the user approves a cap.

| Capability | Interface | Query → Result |
|---|---|---|
| Job search | `jobs.JobSearchProvider` | `JobQuery` → `list[JobRow]` |
| Salary benchmark | `salary.SalaryBenchmarkProvider` | `SalaryQuery` → `SalaryBenchmark` |
| Exec finding + verified email | `people.PeopleProvider` | `PeopleQuery` → `list[ExecPerson]` |
| Recent-post research | `posts.PostsProvider` | `PostsQuery` → `list[PostItem]` |

Foundation (`base.py`): typed result dataclasses, error types
(`NotConnected` with connect link, `OutOfCredits`, `AuthFailed`,
`BudgetExceeded`), a `BudgetGuard`, and `run_waterfall`, cheapest
adapter first, not-connected providers skipped with their connect link
recorded, empty/failed tiers named in `attempts`, never a silent
downgrade.

Registry (`registry.py`): the provider catalogue (capabilities, connect
URL, key env var, free tier, cost rank), `capability_probe(env)` for
connected/missing status, and `connect_step()`, the generalised step 1.
It shows each missing provider's connect link and what it unlocks, then
the hunt runs with the available tiers. It never blocks.

Keys come from the environment / secure config only
(`FIRECRAWL_API_KEY`, `HIREBASE_API_KEY`, `BLITZAPI_API_KEY`,
`HUNTER_API_KEY`, `APOLLO_API_KEY`, `APIFY_API_KEY`). No key is read
from a file in this package, logged, or returned by the probe.

## Hard design rule: spend never stalls the hunt

Anything that needs spend must not affect the free flow of the
workflow itself. It pivots to its other defaults and continues
working:

- A **paid, quota-exhausted, budget-refused or unconnected**
  provider is an automatic pivot to the next free/default adapter,
  never a block, a stall, or a failed hunt.
- Stored/supplied data is the default lane and serves first;
  provider tiers are called only to fill a gap, cheapest adequate
  first.
- Every result **names the tier that served it**, lists each
  attempt, and tells the user plainly **what was skipped and what
  served instead** (`skipped`, `tiers_used`, `pivot_note`).
- When no tier can serve, the result is an honest
  `status: "unavailable"` naming the tier and connect link.
  Results are never faked to fill a table.
- Paid caps default to zero. Credit spend runs only inside a
  user-set free-tier cap, reported per call.

This is enforced in `base.run_waterfall`, in `service.py` (the
integration layer below), in the salary waterfall, and in the
verified-email waterfall, and covered by `tests/test_pivot.py`:
OutOfCredits / BudgetExceeded / NotConnected on a paid tier pivot
to the free default and the hunt completes.

## Budget rules

- Default caps are **zero**: no credit call runs until a cap is set.
- **Free-tier credits** may be spent under an explicit
  `free_credit_cap`, with spend recorded and reported per call.
- **Paid** credits (`cap_credits`) and money (`cap_cents`) stay zero
  until the user approves spend. A call that would exceed the free cap
  is refused, never silently charged.
- Every Firecrawl tool call that supports it passes `max_credits`.
  Alexandria `library_read` has no such argument, so the adapter refuses
  up front when the remaining cap cannot cover the contract rate.

## Is Alexandria free?

Partly. Verified live 2026-12-11:

- `alexandria_library_search` (the catalogue: contracts, inputs,
  pricing lines) is **free**, "Free; does not run providers."
- `alexandria_library_read` (running a provider) **bills Firecrawl
  credits** per provider rate, drawn from the account's plan allowance.
  The free plan allowance observed on the connected account was
  **1,000 credits/month** (`firecrawl_credit_usage`); provider calls
  spend from that same pool, so they are free only while free-plan
  credits last.
- Contract rates read from the Alexandria library: Hirebase jobs
  **2 credits per job returned** (empty page free), Hirebase salary
  benchmark **168 credits per finished report**, HarvestAPI LinkedIn
  profile/company posts **4 credits per call** (empty page included),
  Hunter company emails **10 credits per 10 addresses**, BlitzAPI
  jobs/people **billed per returned record** (rate not stated in the
  contract), Apollo people match billed on a hit only (rate not stated).
- `jobs_search` / `people_company_search` / `people_company_enrich`
  bill the same credit pool with a caller-set `max_credits` cap. Capped
  probe (2026-12-11): one `jobs_search` (limit 3, `max_credits` 10)
  returned 3 rows for **6 credits** (2/row); one
  `people_company_search` (limit 2, `max_credits` 10) returned 0 rows
  for **0 credits**. Balance 182 → 176 of 1,000.

So: implement on the free allowance with caps and reporting; anything
that would need a paid plan stays off until spend is approved. Note the
168-credit salary benchmark: the direct Hirebase free tier (below) is
the cheaper route for benchmarks, and the adapter refuses that call on
a small free-tier cap.

## Per-provider free allowance and cost

Vendor-stated figures, checked 2026-12-11; treat as claims until a
capped probe confirms them on your account.

| Provider | Free allowance | Cost after / per call | Runs on free tier |
|---|---|---|---|
| Free keyless feeds | Keyless public feeds | None | Job rows (remote-leaning) |
| Own corpus | Built from ingested postings | None | Salary percentiles + n |
| Web search + scrape | No account needed | None | Talks/podcasts/blogs/posts |
| Hirebase direct | 1,000 jobs + 100 companies + 5 salary benchmarks/mo, no card | Starter $99/mo | Jobs with salary + apply link, benchmarks, hiring-manager lookups |
| Firecrawl (+ Alexandria) | 1,000 credits/mo on the free plan (observed) | Paid plans add credits; provider rates above | jobs_search, people search/enrich, Alexandria routes to Hirebase/BlitzAPI/Apollo/HarvestAPI/Hunter |
| Hunter direct | 50 credits/mo, API included | Paid plans after | Domain email find/verify |
| BlitzAPI direct | 1,000 free records, no card | From $99/mo | Jobs + people/email (needs ghost-risk checks) |
| Apollo direct | Small free credit allowance; people search may need paid | Basic plan after | People search/match, verified email |
| Apify (HarvestAPI) | Monthly free platform credit | Actors bill per result (e.g. profile posts) | Public LinkedIn posts, no-cookie |

Waterfall order (cheapest adequate first): free feeds / corpus / web →
Hirebase direct free tier → Firecrawl credits → Hunter → BlitzAPI →
Apollo → Apify. Direct free tiers beat routing the same provider
through Firecrawl credits where both exist; Firecrawl is the
zero-new-accounts route that reaches all of them with one key.

## Firecrawl plugin route (one harness option)

Firecrawl's job-search launch page,
<https://alexandria.firecrawl.dev/go/jobtools>, offers a plugin/deep-link
route for chat harnesses ("connect Firecrawl, paste your resume, run
the hunt from one chat"). It is credited here as one harness option
among the agnostic adapters above, the same capabilities are reachable
through this package's provider interfaces with any agent, and each
provider keeps its own generalised connect link in the registry.

The launch page's headline counts ("7.5M+ open roles · 250M+ people")
are **vendor claims, not verified figures**; nothing in this package
repeats them as fact. What was verified live instead: the hosted MCP
server lists 43 tools including `jobs_search`,
`people_company_search`, `people_company_enrich`,
`alexandria_library_search`, `alexandria_library_read` and
`firecrawl_credit_usage`; the Alexandria catalogue exposes Hirebase
(jobs, salary benchmark), BlitzAPI (jobs, people, email), Apollo
(people search/match), HarvestAPI (LinkedIn profile/company posts) and
Hunter (email find/verify) capability contracts with the credit rates
above; and the capped probe returned real rows at the stated cost. The
jobtools page itself is a launcher (ChatGPT/Claude deep links) and
exposes no capability list beyond those claims.

## Firecrawl adapter

`adapters/firecrawl.py` implements all four protocols:

- `search(JobQuery)` → `jobs_search` (tier `firecrawl:jobs_search`)
- `search_via_alexandria(JobQuery, provider="hirebase"|"blitzapi")`
- `benchmark(SalaryQuery)` → Hirebase via Alexandria (168 credits;
  cap-guarded)
- `find_execs(PeopleQuery)` → `people_company_search`, with
  role-kind classification, ownership-confidence heuristic (labelled,
  shown to the user) and do-not-contact flagging
- `verified_email(ExecPerson)` → `people_company_enrich`
  (`verified_only`) with Apollo-via-Alexandria fallback, tier renamed
  when the fallback serves
- `recent_posts(PostsQuery)` → HarvestAPI via Alexandria, 90-day window
- `credit_usage()`, `alexandria_catalogue(command)`, free reads

Transport: injected callable (tests), else the hosted-MCP subprocess
client when present, else direct HTTPS to the hosted MCP endpoint with
`FIRECRAWL_API_KEY` from the environment. Responses are parsed
defensively (nested wrappers, salary strings, recruiter markers);
missing fields stay `None`, never invented.

## Integration service (`service.py`)

The MCP server's seven read-only provider tools and the UI
Providers tab share one integration layer so they cannot drift:
`provider_capabilities` (probe + connect links + free allowances),
`job_table` (Top 10 strong fits / Best-Paying from stored jobs
merged with provider rows), `salary_benchmark` (Hirebase → corpus,
compared with floor-target-stretch; `corpus_only=True` for page
renders so opening a page spends nothing), `find_execs` (selection
+ ownership confidence + do-not-contact hard block + verified-email
waterfall), `exec_posts` (90-day aggregation, company news labelled
apart), and `draft_outreach` (quote-tied, drafts only, outreach
checklist returned). Nothing in the service mutates state, approves
anything, or sends anything.

Budget caps come from the server environment only, set by the user:
`JAW_PROVIDER_FREE_CREDIT_CAP` (free-tier credits, reported),
`JAW_PROVIDER_PAID_CREDIT_CAP` and `JAW_PROVIDER_PAID_CENT_CAP`
(paid, default zero). No tool argument or stored setting can raise
a cap.

## Tests

```bash
python3 -m unittest discover -s providers/tests -v
```

159 tests. Fixture transports only, no live network in tests, no
keys, no spend. Standard library only, zero install.


## Row guards

Shared rules live in `row_guards.py` and apply to every lane. Pay
keeps the period it was stated in, so hourly or weekly pay is never
turned into an invented yearly figure; only yearly pay fills the
yearly fields. Malformed rows are skipped instead of breaking a
sample, and a kept row needs a title, a company, and secure https
links. Paged samples stop at a hard page cap or a repeating page
marker and are labelled partial instead of discarded. Shared
samples are filtered on the user's own computer, so search words
and city are never sent. An unsupported country fails before any
network call, and keyless lanes send no secret header.
