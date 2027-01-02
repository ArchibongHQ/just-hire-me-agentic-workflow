# Just Hire Me

**Just Hire Me is an agentic workflow to help job seekers using a personal AI agent run a full job hunt from that agent with role matching, CV tailoring and application tracking in one repeatable workflow.**

Introducing job search for ChatGPT, Claude and personal agents.
→ Match your resume to 7.5M+ roles
→ Find the best paying jobs for your location and skills
→ Find hiring managers from 250M+ people
Run your job hunt from any harness with Just Hire Me agentic workflow.

Just Hire Me is an agentic workflow for job hunting. Your agent finds
fresh jobs, checks fit, and tailors your resume and cover letter.
Nothing is sent until you approve it, unless you turn on automatic
applications in Settings. That toggle ships OFF, nobody enables it
for you, and it only ever applies to roles that fit the preset
parameters you set.

[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green.svg)](LICENSE)
[[![Status: v0.19.3](https://img.shields.io/badge/status-v0.19.3-blue.svg)](PACKAGING-PLAN.md)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-yellow.svg)](#manual-install)

Download: [latest release](https://github.com/ArchibongHQ/just-hire-me-agentic-workflow/releases/latest).
Each release carries the full zip, a Linux tarball, the Windows and
macOS installer scripts, an installer manifest, and SHA256SUMS.txt.
The Linux bundle is built and checksummed on Linux. The Windows and
macOS scripts are labelled script-only-unverified until a person runs
each one on its own platform and records the result.

Maintainer: Peter Archibong (ArchibongHQ)

**Any role. Any location. Any agent.** Nursing in Toronto, sales in
Lagos, engineering in Berlin, design in Nairobi, operations in Dubai,
product anywhere. The workflow is role- and location-agnostic, and
agent-agnostic: it runs with Muse, Claude Code, OpenClaw, Hermes, and
other always-on agents through one documented tool contract. Every
shipped default, the example whitelist title, the example salary
table, the example regional boards, is a starting example. Setup
asks your role and region and replaces them with yours.

---

## Give this repo to your agent

Agent-led install: hand this repository to your personal agent:
Claude, Codex or any coding agent, or any always-on agent that can read
files and call tools, and say:

> "Set up Just Hire Me, the agentic workflow in this repo, for me. Start
> with SETUP-FOR-AGENTS.md, follow it step by step, and pause to ask me
> for everything you need."

[SETUP-FOR-AGENTS.md](SETUP-FOR-AGENTS.md) is written for the agent.
It installs the components, initialises state, starts the MCP server,
runs the conformance harness, starts the local UI, then pauses to ask
you for your master CV, email access, profile, role family, keyword
lists, salary benchmark, hunt times, and approval mode. It must never
invent any of those, never ask for a password in chat, and never run
the first hunt until you confirm.

---

## What it does

- **Hunts five times a day** (06:00, 09:00, 12:00, 15:00, 18:00 your
  time by default). Jobs posted in the last 24 hours come first.
- **Sorts jobs into three freshness rings.** Ring 1: posted under
  24 hours. Ring 2: 1 to 7 days, auto-queued for your approval.
  Ring 3: 8 to 30 days, manual browse only. Over 30 days: dropped.
  The ring comes from the real posting date, never the alert email date.
- **Scores fit and filters wrong-field roles**, with the reason shown.
  A keyword whitelist and blacklist you control sit on top: whitelisted
  titles always reach Review, blacklisted titles never do, and
  blacklist wins.
- **Checks country eligibility before any resume work.** A "remote"
  job that quietly excludes your country is flagged early, not after
  you apply. Tags: home country, your region, worldwide, relocation
  with sponsorship, country-restricted, unclear. Unclear stays visible
  for your call. Eligibility is never guessed.
- **Improves itself daily, safely.** One pass a day measures the
  funnel, triages blockers by frequency times impact, audits filter
  decisions against your approvals and skips, and proposes changes.
  Safe fixes inside documented bounds apply only when asked, each
  logged and reversible. Approval rules never change. Legit roles
  stay in Review: unclear eligibility never hard-filters, a country
  restriction needs explicit evidence in the posting, product title
  variants (Growth PM, Head of Product, Product Owner) count, pay
  under your floor flags instead of filtering unless far below, and
  keyword lists match exact phrases. See
  [SELF-IMPROVE.md](SELF-IMPROVE.md).
- **Tailors your resume by adding only.** True keywords are added,
  existing lines are reworded to carry them, and nothing is ever
  removed from your master resume. The proof is hard: every master
  line, headings and short lines included, must survive (98 percent
  of content tokens per line, numbers and contact details exact, a
  renamed heading counts as removed). Every packet carries the
  proof: "Removed from master: nothing."
- **Uploads your master file, design intact.** Share your CV as PDF
  and Word (DOCX) and both twins are stored as uploaded. Each
  packet uploads the exact file built from your master, named by copying
  your master filename exactly (same stem, PDF extension). Resume
  and cover letter submissions are PDF only. Word uploads only when
  the application page specifically requests Word or DOCX, or states
  Word is allowed and PDF is refused. PDF uploads by default: supported
  keywords are edited into the words inside your DOCX, styles and
  layout untouched (styles.xml byte-identical, headings verbatim),
  and the tailored DOCX converts to PDF for the upload. The DOCX
  itself uploads only when a form asks for Word or DOCX only.
  Conversion is verified first: the converted PDF must match your
  master page count exactly, because a missing font silently
  reflows a CV onto extra pages. A Garamond CV converts with the
  bundled EB Garamond substitute (open font licence, metrics set
  to keep the layout), so it holds its page count on hosts
  without Garamond. A mismatched conversion never
  uploads; your exact PDF master goes up instead, flagged, with
  keywords in the cover letter, and with no PDF twin the packet
  blocks. With a PDF only, your PDF uploads unchanged, hash equal
  to the master,
  keywords go in the cover letter and answers, and the packet is
  flagged to upload the DOCX twin for in-file tailoring. A plain
  regenerated substitute never ships: a packet file under a quarter
  of your formatted master size hard-fails the checklist, and a
  text re-render fails whenever a master file is held. No master
  file means a labelled text fallback only with your consent
  setting on (default off). Over-length against your master pages
  is flagged, never cut. Unsupported keywords are listed as
  missing, never claimed.
- **Maps every requirement to evidence.** Each job requirement points
  at the exact resume line that proves it, or says "Not found, not
  claimed."
- **Writes cover letters in plain words**, with real numbers from your
  own work, and runs an anti-sameness pass so letters do not read like
  stock machine text.
- **Runs a 16-item compliance checklist before anything is sent.**
  Approval, resume proof, writing rules, contact details, external
  apply page, no duplicate, salary answer with its source, knockout
  answers word for word, and more. A hard fail means no send. The card
  says exactly what failed.
- **Answers salary questions from a benchmark you approve.** Floor,
  target, stretch per region and level. If the job posts a range, the
  answer sits inside it, closest to target, never below your floor.
  If it posts none, the benchmark answers. The exact number and its
  source show on the card.
- **Sends on external company pages only. Never inside LinkedIn.**
  LinkedIn is hunt-only: find jobs there, learn posting dates there,
  follow links to the external apply page. No Easy Apply, ever.
- **Builds a six-artifact suite per packet.** Tailored resume PDF
  (the existing DOCX flow, by reference), full CV PDF, cover
  letter, cold email, LinkedIn note (draft only, never sent in
  LinkedIn), and a founder three-liner. No X DM. Every artifact is
  versioned with its hash, the reviewed claims behind it, and
  keyword coverage: matched, missing, and injected-into section
  plus line. Generation failures record transient or permanent
  and never mark ready. One interlock rail names the single next
  blocker. See the Artifacts tab.
- **Tracks referrals.** Your agent finds likely referrers and drafts
  plain 15-minute-chat requests plus a forwardable blurb. You approve
  and send every message yourself. There is no auto-send path.
- **Watches for stuck sends.** A send stuck over 4 hours gets checked
  against your email, then retried once. Every send keeps the exact
  confirmation wording as proof.
- **Keeps immutable submission evidence.** Every submitted
  application stores the CV and cover letter as sent, the uploaded
  CV file hash, size, pages, format, filename, master hash and
  design proof, screening
  questions and answers, the salary answer, apply route and URL,
  timestamp, confirmation receipt and the attempt chain, with a
  content hash. It cannot be edited or deleted. A submission with
  missing evidence is labelled incomplete with the fields named,
  never silently complete. The tracker row expands to show it, with
  a download, and exports carry an evidence manifest. Backfill
  builds records from packets and answers where held.
- **Tells you about every successful submission.** One alert per
  submission, sent promptly in chat by your agent, never batched
  into a digest. It names the company, role, location, submitted
  time in your timezone, route, fit and the confirmation wording,
  and links straight to that submission on the tracker
  (`/tracker?job=<id>#evidence-<evidence_id>`): the tracker jumps
  to the right page, highlights the row, and opens the evidence
  panel. Alerts ship ON in Settings. Quiet hours defer an alert
  until the window ends, a webhook channel can replace chat, and
  failed or discarded roles never notify as success. Backfilled
  history never alerts. Only new live successes do.
- **Email codes fetched for you.** When a site asks for a
  verification code it emailed you mid-application, your
  submission agent checks your connected mailbox, enters the
  fresh code for that exact site and challenge, and carries
  on. The code is never logged or stored. One resend at
  most; locks, rate limits, CAPTCHAs and password resets
  still stop the attempt.
- **One agent per application.** Every approved role creates its own
  dispatch task and agent record. Batch claiming is retired.
  Concurrency is governed by a CPU and load cap, each site takes at
  most 5 starts per hour, and dispatched, running and queued are
  reported apart with wait reasons and ETA. Movement tiles show
  applied today, in flight, oldest queued age, wait reasons,
  submittable now and caps ETA.
- **Prioritises Y Combinator listings and verified recently funded
  startups** inside each ring, with the funding round, date, and
  source recorded. Unverified funding gets no badge.
- **YC no-date exception.** Work at a Startup listings often state
  no posting date. A role from that source whose title matches your
  preferred title family (set Preferred title in Settings, stored as
  `preferred_title` in your profile; the generic starting default is
  Product Manager, and setup replaces it with yours) is not dropped
  or held in manual browse for the missing date. It enters the pipeline with the exception
  labelled on the role, the checklist freshness item passes under
  that label, and held roles like it are released on the next
  workflow pass. The ring stays unknown and no date is guessed, so
  the role never counts as posted within 24 hours. Every other
  gate is unchanged: fit bar, eligibility, blacklist, knockout
  answers, salary rule, external apply page, and the duplicate
  guard by company plus title plus location and by URL, so no role
  is applied to twice. A non-matching title, or a no-date role from
  any other source, keeps the normal manual browse hold.
- **Screens every lead before it costs you time** (`scoring/`): a
  deterministic quality gate (dead URL, age, thin content, red flags,
  seniority mismatch, missing company), a ghost-job risk score with
  its signals named, true-age freshness with date confidence,
  channel and route-realism weighting, proof-fit against your master
  evidence, pay-range parsing and an early pay screen, and an
  explainable fit breakdown that ends in strong / stretch /
  manual-review / skip. Ambiguous data stays reviewable; it is never
  promoted to verified truth.
- **Checks the writing, not just the facts** (`writing/`): a plain-
  writing style checker, a humanizer pass that reports tells found
  and fixed (26-pattern coverage, voice matching from your 2 to 3
  paragraph sample in Settings), per-application variation so
  letters do not converge,
  a specificity gate with a swap test, a parse test on generated
  files, first-15-seconds layout check, and LaTeX/Typst/HTML
  rendering with a text fallback that never blocks on a missing
  renderer. No detector or ATS-score promise, anywhere.
- **Finds roles from official boards and feeds** (`discovery/`):
  public ATS adapters (Greenhouse, Lever, Ashby, Workday,
  SmartRecruiters, Workable, Recruitee, Personio, Breezy, BambooHR,
  JazzHR, Teamtailor, Pinpoint, Rippling, iCIMS, SAP SuccessFactors,
  Oracle HCM, ADP Workforce Now, Phenom, Eightfold), RSS/Atom feeds,
  Hacker News Who is hiring, GitHub hiring issues, Google Alerts
  email, YC Work at a Startup, regional boards, talent platforms, an
  Easy Apply mirror hunt with a blocked list, source health logging,
  and a per-source scheduler. Hunt-only sources stay hunt-only. The
  full channel list, with what is keyed, manual, or hunt-only, is in
  Where roles come from below.
- **Guards the send and follows up** (`pipeline/`): form preflight
  blocks, attempt audit trail, tiered submission, email
  applications only with your approval, follow-up drafts on day 7
  and 14 (close day 21), funnel metrics with a weekly review,
  interview packs, and a fuller tracker. A needs-handoff outcome
  (CAPTCHA, login wall, human verification) discards the role, not
  parks it: out of every active queue, reason kept in the tracker
  and named in the digest, never resubmitted, never counted in
  sitting totals.
- **Automatic applications, only if you switch them on.** One
  Settings toggle, DEFAULT OFF. ON, roles that fit your preset
  parameters (fit threshold, rings, eligibility, whitelist and
  blacklist, salary floor, country rules; all editable) are
  auto-tailored and applied without per-role approval, and every
  auto-approval is audit-logged with its parameter match proof.
  There is no daily application cap or ceiling. The per-site pace
  of 5 starts per hour, the 16-item checklist, LinkedIn hunt-only,
  no duplicates and the CAPTCHA stop still apply. OFF, you approve every role
  yourself, exactly as before. Nobody enables it for you.
- **Per-employer application limits, set by you.** Some employers
  cap how many open applications one person may hold, and pause new
  applications after a rejection. Record that rule once in config
  and every path checks it: auto approve, tailoring, and sending.
  Open means a confirmation receipt is recorded and the application
  is not rejected and not withdrawn, counted inside a rolling
  window. A role at the limit, or inside the pause after a
  rejection, stays queued with a label naming the employer, the
  open count, and the date it can move again. It is never dropped.
  No config means no change. Set it through your agent with
  `update_profile`, or as the `employer_application_limits`
  setting. Example, for an employer that allows 3 open
  applications in 30 days and pauses 30 days after a rejection:

  ```json
  {
    "employer_application_limits": [
      {"employer": "Checkr", "max_open": 3, "window_days": 30,
       "rejection_pause_days": 30}
    ]
  }
  ```

  Swap in any employer and any numbers. The guard only adds a
  block you configured; it never loosens the fit bar, the
  checklist, or any other gate.
- **Matches your resume against aggregator lanes** (`providers/`):
  one interface per capability (jobs, salary, people, posts), many
  interchangeable adapters, never locked to one vendor. Stored jobs
  are the default lane; keyless free feeds, Hirebase direct, and
  Firecrawl fill gaps cheapest first. Rows are deduped, recruiters
  and word-only title matches are skipped, and every row names the
  tier that served it.
- **Shows Top 10 strong fits and best paying tables**: company, role,
  location, salary, date, apply link, and a one-line why-it-fits.
  Fewer than ten qualifying rows is stated plainly instead of padded.
  Best-Paying sorts by the top of the stated range, shows the
  currency on every row, never converts at an invented rate, and
  flags mixed currencies.
- **Benchmarks pay by percentile**: median, p25, p75, confidence and
  sample size from Hirebase direct, pivoting to a self-built corpus
  of your own ingested postings (labelled with its sample size and
  cold-start weakness) when Hirebase is missing or exhausted. The
  market median is compared with your floor-target-stretch table.
- **Finds the execs who own the hire**: the hiring manager and their
  VP/C-level boss (founder at a small company), each with an
  ownership-confidence score and plain-language reasons shown to you.
  Recruiters and staffing staff are skipped. Do-not-contact is a
  hard block at selection, card, email and draft stages.
- **Resolves verified email only**: firecrawl-enrich → Hunter →
  Apollo waterfall, each attempt named. A guessed-pattern address is
  never presented as verified, whatever a provider claims.
- **Researches recent posts and drafts from a real quote**: 90-day
  post research with company news labelled apart from the person's
  own words, then a short outreach draft tying your experience
  bullets to a dated, linked quote. Drafts only, nothing sends;
  you approve and send it yourself. No quote, date or link means no
  draft, stated plainly.
- **Detects capabilities and pivots around spend**: a probe shows
  which providers are connected, each missing provider's connect
  link and free allowance, and what it would add. Spend never
  stalls the hunt: a paid, quota-exhausted, budget-refused or
  unconnected provider pivots automatically to the next free/default
  adapter, the result names the tier that served it, and you are
  told plainly what was skipped and what served instead. Budget
  caps default to zero paid spend.
- **Runs on your terms** (`jaw_platform/`): six extra read-only MCP
  tools, LLM provider adapters with no bundled keys and no hardcoded
  model IDs, a hard cost cap (default zero paid calls), digests
  configurable 1-5 a day, dashboard data, dark mode snippets, an
  eval harness, campaign presets, and playbooks for your LinkedIn
  profile and credential/visa evidence (`docs/playbooks/`).

## Where roles come from

Every channel returns the same job shape, with its source named.
Nothing here scrapes a rendered page, solves a CAPTCHA, or applies
inside a hunt-only platform. Detail and terms notes live in
[discovery/README.md](discovery/README.md).

- **Official employer boards.** Public ATS endpoints for Greenhouse,
  Lever, Ashby, Workday, SmartRecruiters, Workable, Recruitee,
  Personio, Breezy, BambooHR, JazzHR, Teamtailor, Pinpoint, Rippling,
  iCIMS, SAP SuccessFactors, Oracle HCM, ADP Workforce Now, Phenom,
  and Eightfold. Which boards get swept comes from your employer seed
  list. The shipped starter registry,
  `discovery/employer-seeds.json`, holds 60 employers with the board
  each one publishes on. Board tokens are explicit, never guessed.
  Build and validate your own list offline with
  `tools/seed_list.py`. A large validated board list in the
  source-plus-board-slug shape loads without conversion.
- **YC Work at a Startup.** A manual deep-link source for Y
  Combinator listings. Nothing is scraped. A startup found there
  becomes a seed through its own ATS board, and a no-date role that
  matches your preferred title enters under the YC no-date exception
  above, labelled on the card.
- **Feeds and community.** Any board that offers an RSS or Atom feed,
  the Hacker News Who is hiring thread, and GitHub hiring issues.
  Reddit is manual deep-link only, because it requires approved OAuth
  access. Nothing is fetched keyless there.
- **Gmail and email alerts.** Google Alerts mail is parsed into
  leads: the alert date is never dressed up as the posting date, and
  the real date comes from following the link. Mailbox fetching runs
  through your connected Gmail in the reference build, or through the
  IMAP email lane (`email/`), which covers Gmail, Outlook, Yahoo, and
  self-hosted mail with an app password from your secure storage.
- **JSearch, the Google for Jobs aggregator lane.** JSearch
  republishes listings from many publishers, Google for Jobs among
  them. It is the one keyed discovery source, and it is off by
  default, twice over: it refuses to run without your own API key
  (bring your own key, none is bundled or read from a file), and
  every call passes a budget guard whose default limit is zero, so
  even with a key nothing runs until you set a spend budget. Every
  result labels its publisher, a hunt-only publisher stays hunt-only,
  and dates are marked as aggregator dates because republication can
  lag the employer's own board.
- **Regional and field boards.** A weekly manual sweep over a board
  list you configure. The shipped examples are Nigerian boards,
  Jobberman, MyJobMag, and Hot Nigerian Jobs. Setup swaps in the
  boards for your region and field, nursing boards for a nurse,
  sales boards for a salesperson, and so on. Boards that forbid
  crawling stay manual. A board that offers a feed moves to the feed
  lane.
- **Talent platforms and hunt-only platforms.** Andela and Turing
  style platforms are profile-first: you maintain the profile and
  accept matches yourself. LinkedIn and Indeed are hunt-only, always.
  A role found there is a lead for the mirror hunt, which looks for
  the same role on the employer's own page. No mirror means the role
  stops. It never falls back to Easy Apply.

One honest gap, named so nobody reads it into the list above: a
Gemini grounding lane for Google postings is proposed, not built.
Google postings today arrive through JSearch with your own key, or
through Google Alerts mail. Nothing in this package calls Gemini
grounding, and no screenshot or count below claims it.

## Provider lane: aggregators, benchmarks, execs

`providers/` is the data layer behind the tables, the benchmark card
and the referral lane. Seven read-only MCP tools expose it:
`provider_capabilities`, `top10_strong_fits`, `best_paying_jobs`,
`salary_benchmark`, `find_execs`, `exec_posts`,
`draft_exec_outreach`, and the board's Providers tab shows the same
capability table, Top 10 strong fits and best paying tables (from
stored jobs; opening the page spends nothing), the percentile salary
card beside floor-target-stretch in Settings, exec cards in
Referrals, and the outreach draft view. Phone width stacks every
table; no sideways scroll.

How a provider-backed read runs:

1. **Default lane first.** Stored or supplied rows/candidates/posts
   serve first. Provider tiers are called only to fill a gap.
2. **Cheapest adequate tier next.** Keyless free feeds → Hirebase
   direct free tier → Firecrawl credits for jobs; Hirebase → own
   corpus for salary; Hunter → Apollo → Firecrawl for people;
   web search/scrape → Apify → Firecrawl for posts.
3. **Pivot, never stall.** Spend never stalls the hunt: a paid,
   quota-exhausted, budget-refused or unconnected provider pivots
   automatically to the next free/default adapter. The workflow
   keeps working, the result names the tier that served it, and you
   are told plainly what was skipped and what served instead.
4. **Honest unavailable.** When no tier can serve, the tool returns
   `status: "unavailable"` naming the tier and connect link. Results
   are never faked, and missing salary, dates or quotes stay missing.
5. **Budget guard.** Credit spend runs only inside a cap you set in
   the server environment (`JAW_PROVIDER_FREE_CREDIT_CAP` for
   free-tier credits, reported per call). Paid caps
   (`JAW_PROVIDER_PAID_CREDIT_CAP`, `JAW_PROVIDER_PAID_CENT_CAP`)
   default to zero and stay zero until you approve spend. An agent
   tool call cannot raise a cap.

### What is free, what bills, honestly

Vendor-stated figures checked 2026-12-11; treat them as claims until
a capped probe confirms them on your account. Full detail, including
the live probe results, is in
[providers/README.md](providers/README.md).

| Provider | Free allowance | Cost after / per call | Runs on the free tier |
|---|---|---|---|
| Keyless free feeds | Free, no account (remote-leaning) | None | Job rows with salary/apply link where the feed carries them |
| Own posting corpus | Free, built from ingested postings | None | Salary percentiles + sample size |
| Web search + scrape lane | No provider account needed | None | Talks, podcasts, blogs, public posts |
| Hirebase direct | 1,000 jobs + 100 companies + 5 salary benchmarks/mo, no card | Starter $99/mo | Jobs with salary + apply link, percentile benchmarks, hiring-manager lookups |
| Firecrawl + Alexandria | 1,000 credits/mo on the free plan (observed) | Paid plans add credits; provider calls bill credits per rate | `jobs_search`, people search/enrich, Alexandria routes to Hirebase/BlitzAPI/Apollo/HarvestAPI/Hunter |
| Hunter direct | 50 credits/mo, API included | Paid plans after | Domain email find/verify |
| BlitzAPI direct | 1,000 free records, no card | From $99/mo | Jobs + people/email (ghost-risk checks required) |
| Apollo direct | Small free credit allowance; people search may need paid | Basic plan after | People search/match, verified email |
| Apify (HarvestAPI) | Monthly free platform credit | Actors bill per result | Public LinkedIn posts, no-cookie |

Alexandria, precisely: the catalogue search
(`alexandria_library_search`) is free and runs no provider.
Running a provider (`alexandria_library_read`) bills Firecrawl
credits per provider rate, drawn from the plan allowance, free
only while free-plan credits last (1,000/mo on the free plan,
observed). Contract rates read from the library: Hirebase jobs
2 credits per job returned, Hirebase salary benchmark 168 credits
per finished report (the direct Hirebase free tier above is the
cheaper benchmark route), HarvestAPI LinkedIn posts 4 credits per
call, Hunter company emails 10 credits per 10 addresses, BlitzAPI
and Apollo billed per returned record / on a hit (rate not stated
in the contract). A capped live probe on 2026-12-11 returned 3 job
rows for 6 credits and 0 people rows for 0 credits, matching the
stated rates. Direct free tiers beat routing the same provider
through Firecrawl credits where both exist; Firecrawl is the
zero-new-accounts route that reaches all of them with one key.

The headline counts in the hero statement above, 7.5M+ roles,
250M+ people, are the vendor's launch claims, labelled as vendor
claims here and in providers/README.md, not verified figures.
Nothing in this package repeats them as fact. What was verified
live instead is listed in providers/README.md: the hosted MCP tool
list, the Alexandria catalogue contracts and credit rates, and the
capped probe above. Direct Hirebase, Hunter, Apollo, Apify and
BlitzAPI accounts are fixture-tested in this package and remain
untested live until a user connects one and records the result;
per-agent install tests likewise stay UNTESTED (see Agent support).

One harness option, credited: Firecrawl's job-search launch page,
<https://alexandria.firecrawl.dev/go/jobtools>, offers a
plugin/deep-link route for chat harnesses, connect Firecrawl,
paste your resume, run the hunt from one chat. It is one option
among the agnostic adapters here: the same capabilities are
reachable through this package's provider interfaces from any
harness, and each provider keeps its own generalised connect link
in the registry (`provider_capabilities` shows them all).


## The board

A local web UI runs on your own machine. No account, no cloud.
Review, Pipeline, Profile, Artifacts, Instrument, Providers, Referrals, Tracker, Settings, the same board for
every agent family. Reading is open; every change needs your user
token, so automation without the token cannot approve anything.

![Review tab: fresh roles in rings, paged 10 at a time with counts](docs/screenshots/review.png)

![Review tab page 2: the same ring, next 10 roles, pager at top and bottom](docs/screenshots/review-page2.png)

![Review tab in dark mode](docs/screenshots/review-dark.png)

![Review tab closed roles: Closed chip with evidence, no approve button](docs/screenshots/review-closed.png)

![Review tab YC no-date exception card: preferred title family named, ring unknown, no date guessed](docs/screenshots/review-yc.png)

![Pipeline tab: movement tiles, dispatched, running and queued agents](docs/screenshots/pipeline.png)

![Profile tab: proof ledger sources and claims, reviewed and not reviewed apart](docs/screenshots/profile.png)

![Artifacts tab: six-artifact suite, coverage, draft-only LinkedIn note, single next blocker](docs/screenshots/artifacts.png)
![Instrument tab: key numbers with reconciliation, activity stream per source and agent](docs/screenshots/instrument.png)

![Providers tab: capability table in a bounded panel, exec cards paged](docs/screenshots/providers.png)

![Referrals tab: hiring managers, drafts and referral list, each paged](docs/screenshots/referrals.png)

![Tracker tab: movement tiles, 25 rows a page, bounded table with pinned Position column](docs/screenshots/tracker.png)

![Tracker evidence: CV, cover letter, screening answers and receipt under the row](docs/screenshots/tracker-evidence.png)

![Tracker deep link from a submission alert: highlighted row, evidence panel open](docs/screenshots/tracker-deeplink.png)

![Settings tab: profile with preferred title for the YC no-date exception, keyword lists, salary benchmark](docs/screenshots/settings.png)

![Settings: automatic applications toggle off by default, voice sample](docs/screenshots/settings-auto-apply.png)

![Settings: Master CV file, PDF and DOCX twins held](docs/screenshots/settings-master-cv.png)

![Settings: Master cover letter beside the master resume, header block auto-filled](docs/screenshots/settings-master-cover.png)

![Settings: editable Application Form Filling Guide for submission agents](docs/screenshots/settings-form-guide.png)

Screenshots use fictional demo data (`ui/seed_demo.py`, enlarged by
the capture tool with extra fictional rows so the pagers show),
captured with Playwright and Chromium by
`tools/capture_screenshots.py`. No real person, company, or
application appears in them. The capture tool asserts bounded page
height, pagination controls on list tabs, a capped tracker panel,
and no horizontal page overflow on every shot. The board works at
phone width without sideways page scroll:

<img src="docs/screenshots/review-phone.png" alt="Review tab at phone width" width="320">
<img src="docs/screenshots/tracker-phone.png" alt="Tracker tab at phone width" width="320">

### Board design and bounded scroll

No tab scrolls forever. Every list is paged on the server, with no
JavaScript needed: Review per ring, Pipeline per bucket, Tracker
rows (25 a page by default, edit and evidence cards only for the
rows on the page), Referrals, hiring-manager cards and outreach
drafts. Each pager shows "Showing 1-10 of 25", "Page 1 of 3",
First, Previous, Next, Last, and a 10, 25 or 50 per-page choice.
State lives in the URL (`?per=25&p_ring1=2`), other parameters are
preserved, and an out-of-range page clamps to the last real page.
Tables sit in bounded panels with sticky headers; the Tracker also
pins its first two columns. The page header and the counts toolbar
stay put while you scroll.

The design system is plain CSS in `ui/server.py`, built by applying
these design skills concretely: baseline-ui (type scale, 4/8
spacing rhythm, one accent, no gradients, tabular numbers, balanced
headings), fixing-accessibility (skip link, landmarks,
`aria-current` on the active tab, labelled controls, visible
focus rings, WCAG AA contrast in both themes), web-design-guidelines
(URL reflects state, metadata, theme-color, favicon, safe areas),
fixing-motion-performance and emil-design-eng (transform and opacity
only, 150ms ease-out, press scale 0.98, reduced-motion honoured),
fix-layout-shift (stable count tiles, bounded panels, scrollbar
gutter), mobile-native and apple-design (40px touch targets, 16px
inputs so iOS does not zoom, no tap highlight, safe-area insets),
design-taste-frontend and impeccable (restraint: one accent colour,
existing tokens, empty states with a next step). Density
(comfortable or compact) and theme (auto, light or dark) are header
controls saved to a cookie; auto follows your system setting.


### The tracker

The Tracker tab is a detailed human tracker, one row per role, with
every column in one scrollable table and the same columns in the CSV
and JSON export: Position, Company, Industry, Role, Location, Date
Posted, Date Applied, Connections?, Cover Letter (yes, no, website,
no option, or unknown), Resume upload?, Resume variant (light,
simple, extended, or the tailored packet version with its ATS label),
Resume Form? (yes, no, Indeed, or unknown), Salary Range, Notes,
Status (rejection, sent, phone call, pending, interview, or offer),
Latest word with its date, Contact 1 with email, and SHADE, the real
story behind the outcome, written and edited by you. Priority and
Flag sit beside them, plus the workflow extras: fit, ring, ATS score,
eligibility, source, and follow-up date.

Rows fill themselves from data already on the board where it exists:
connections from referrals and exec contacts, cover letter and resume
variant from the packet, resume upload and form from how the
application was sent, salary range from the stated range (a benchmark
figure is labelled as benchmark, never dressed up as the posting),
and the latest word from response tracking. Anything not known reads
"unknown", never a guess. A contact email shows only when it is
verified or you entered it yourself. Every human field is editable on
the board and through `updatetrackerrow`. Discarded needs-handoff
roles keep their row, with the discard reason as the latest word.
Approval stays yours, or your automatic-applications preset when
you have switched it on. LinkedIn stays hunt-only.

---

## Who it is for

- Anyone applying to many roles who wants quality kept high: nurses,
  salespeople, engineers, designers, operators, product managers,
  and every other field. Fit scoring and keyword lists are yours.
- Any location: your home country and regions come from your profile,
  not from a shipped default.
- People who use an always-on AI agent and want it to do the legwork,
  while every approval stays with them.

## Honest requirements

Read this before you start. No part of it is optional fine print.

- You need an AI agent that can: read your email alerts, browse the
  web, fill forms and upload files, run on a schedule, and call tools
  or APIs. If your agent cannot do one of these, that part of the
  workflow runs reduced or not at all. SETUP-AGENTS.md says what each
  agent family needs.
- The reference build runs inside Muse as a Space, using Muse
  services: model inference, connected Gmail, browser agents,
  schedules, and its database. That code does not run outside Muse.
  This package is the portable counterpart: state store, MCP server,
  local UI, browser runner, email lane, conformance harness, and
  export/import, plus the spec and manuals. A Muse Space itself does
  not move between users; it is recreated from SETUP-MUSE.md and
  filled from an exported bundle. See export/README.md.
- **You approve every role, unless you switch automatic
  applications on.** The toggle ships OFF and nobody enables it for
  you. OFF, automation never approves; the guard is enforced in the
  state store, the MCP server, and the UI, and refusals are logged.
  ON, only roles fitting your preset parameters auto-approve, each
  with parameter match proof in the audit log.
- **LinkedIn is hunt-only.** The workflow finds jobs there. It never
  applies there. The browser runner refuses LinkedIn URLs before the
  page even loads.
- **No CAPTCHA is ever solved or bypassed. No portal account is ever
  created for you.** A CAPTCHA, login wall or human-verification
  stop is a needs-handoff outcome: the role is discarded with its
  exact reason, named in the digest, and never resubmitted. It is
  not parked in a queue waiting on you.
- **Salary answers come from a benchmark table you approve and can
  edit.** The shipped table is an example template. Check every floor:
  an employer may treat the low end as the number you would accept.

---

## How it works

```mermaid
flowchart TD
    A[Job Hunter<br/>5 hunts a day] --> B[Freshness rings<br/>under 24h first]
    B --> C[Fit gate + whitelist/blacklist<br/>+ eligibility tag]
    C --> D[Review board<br/>YOU approve roles]
    D --> E[Tailoring<br/>add-only resume, evidence map]
    E --> F[16-item checklist<br/>hard fail = no send]
    F --> G[Browser runner<br/>external apply pages only]
    G --> H[Confirmation wording<br/>kept as proof]
    D -.-> I[Referral lane<br/>you send every message]
    J[State store<br/>one SQLite file] --- D
    J --- E
    J --- H
```

The pieces, and who drives them:

| Piece | What it does | Driven by |
|---|---|---|
| `mcp-server/` | The tool contract: 99 MCP tools (stdio + Streamable HTTP), 77 workflow actions, 15 read-only extras, 7 read-only provider tools. User-only tools need your token plus `user_initiated=true`. | Your agent |
| `providers/` | Aggregator lane: jobs/salary/people/posts interfaces, adapters (free feeds, Hirebase, Firecrawl/Alexandria, Hunter, Apollo, Apify, web, corpus), Top-10/best paying tables, percentile benchmark, exec finder, verified-email waterfall, post research, quote-tied drafts, capability probe, budget guard, pivot-on-spend waterfall. | Your agent |
| `scoring/` | Quality gate, ghost risk, true-age freshness, explainable fit, pay screen, canonical opportunity model. | Your agent |
| `writing/` | Style checker, humanizer, packet checks, rendering with parse test. | Your agent |
| `discovery/` | ATS/feed/community/alert adapters, source registry, health, scheduler. | Your agent |
| `pipeline/` | Consent model, automatic-applications preset, handoff discard, per-application dispatch, queue triage, preflight, audit, follow-up drafts, funnel metrics, tracker, submission-alert format and webhook sender, Phase 0 honesty surface, Phase 1 proof ledger (ingest, explain, fit v2). | Your agent |
| `jaw_platform/` | Extra MCP tools, LLM adapters, cost cap, digest, dashboard data, evals, launcher. | Your agent |
| `docs/playbooks/` | LinkedIn profile rebuild and credential/visa evidence playbooks. You do the profile actions. | You |
| `state/` | Portable state store (schema v14): jobs, packets, profile, referrals, events, cursors, benchmark, immutable submission evidence, dispatch records, submission-alert outbox, gate events, proof ledger (profile sources, claims with FTS5 search, claim edges, requirements and evidence), artifacts, closed-role detection, immutable transition log. One SQLite file. | Everything |
| `ui/` | The board: Review, Pipeline, Profile, Artifacts, Instrument, Providers, Referrals, Tracker, Settings. Instrument shows key numbers with reconciliation, activity per source and agent, the claims graph, provider routing, the delta digest, follow-ups and the transition log, with Ctrl+K and authenticated live updates. Profile shows ledger sources and claims with review state; job cards show the signal strip, gate explanation and fit v2 breakdown. Movement tiles, tracker human-detail columns with SHADE and connections, expandable evidence with download, tracker deep links from submission alerts, automatic-applications toggle and parameters, submission-alert settings. Standard library only. | You |
| `runner/` | Browser submission runner (Playwright/Chromium): form fill and upload on external apply pages only. | Your agent |
| `email/` | Email lane: IMAP alert scan and confirmation checks for Outlook, Yahoo, self-hosted mail. | Your agent |
| `conformance/` | Mock MCP client harness plus one install-test script per agent family. | Setup |
| `export/` | Secret-free JSON bundle export/import with evidence manifest and dispatch records, plus a template bundle. |
| `tools/` | Humanizer skill installer (verified download, labelled offline fallback), submission-alert drain (`tools/notifications.py list/drain/mark-sent/send-webhook/send-telegram`), daily self-improvement CLI (`tools/self_improve.py report/run/calibrate/audit`), screenshot capture on fictional data, doctor (`tools/doctor.py`), installer builder (`tools/build_installers.py`). | You / your agent |
| `self_improve/` | Daily self-improvement loop: metrics, blocker triage, filter audit, bounded calibration, safe fixes with an outcomes log. See [SELF-IMPROVE.md](SELF-IMPROVE.md). | Your agent |

Rules live in [RULEBOOK.md](RULEBOOK.md). Daily practice lives in
[AGENT-MANUAL.md](AGENT-MANUAL.md). The tool contract lives in
[ACTION-API.md](ACTION-API.md). If any file disagrees with the
rulebook, the rulebook wins.

---

## Manual install

You do not need the agent-led setup. By hand:

```sh
git clone https://github.com/ArchibongHQ/just-hire-me-agentic-workflow
cd just-hire-me-agentic-workflow

# 0. Humanizer skill (verified install, labelled offline fallback)
python3 tools/install_humanizer.py
python3 tools/install_humanizer.py --verify-only

# 1. State + MCP server (Python 3.11+, standard library only)
export JAW_DB_PATH="$HOME/just-hire-me.db"
export JAW_USER_TOKEN='choose-a-long-token-only-you-know'
python3 conformance/run_conformance.py --http-port 8765   # prove the contract
./mcp-server/run.sh                                       # stdio, the one default; JAW_TRANSPORT=http opts into HTTP

# 2. The board
python3 ui/server.py        # http://127.0.0.1:8766

# 3. Browser runner (only piece with a dependency)
pip install -r runner/requirements.txt
playwright install chromium
```

Windows (PowerShell; `py -3` avoids the Microsoft Store python stub):

```powershell
py -3 tools\install_humanizer.py
$env:JAW_DB_PATH = "$HOME\just-hire-me.db"
$env:JAW_USER_TOKEN = "choose-a-long-random-token"
py -3 conformance\run_conformance.py --http-port 8765
.\mcp-server\run.bat        # or: powershell -ExecutionPolicy Bypass -File .\mcp-server\run.ps1
py -3 ui\server.py          # http://127.0.0.1:8766
.\jaw-doctor.ps1            # health check, read-only apart from migrations
.\run-jaw.ps1               # start the board (same state file)
```

Autostart (optional, opt-in): the board can start at logon and
restart itself if it dies or stops answering its health ping, with
capped backoff and an off switch in Settings. See
[autostart/README.md](autostart/README.md) for the Windows Task
Scheduler, macOS launchd and Linux systemd installers.

Backups are local only: a nightly consistent copy beside the
database, newest 14 kept, weekly vacuum, restore checked before it
lands. The autostart supervisor runs it when due, or run
`python3 tools/backup.py` from cron or Task Scheduler. Restore with
`python3 tools/backup.py --restore backups/jaw-backup-YYYY-MM-DD.db`.

Then follow [SETUP-AGENTS.md](SETUP-AGENTS.md) for your agent family,
or [SETUP-MUSE.md](SETUP-MUSE.md) inside Muse. Try the board with
fictional data first: `JAW_DB_PATH=/tmp/demo.db python3 ui/seed_demo.py`.

## Configuration

| Variable | Used by | Meaning |
|---|---|---|
| `JAW_DB_PATH` | state, MCP, UI, runner, export | Path to the SQLite state file. Default: `jaw.db` in the package root, shared by MCP, UI and tools. Back this up with its `-wal` and `-shm` sidecars; it is your board. |
| `JAW_USER_TOKEN` | MCP, UI | Your approval token. Unset means every user-only action is refused. Never commit it, never paste it in chat. |
| `JAW_HTTP_PORT` | MCP | Serve MCP over Streamable HTTP on this port instead of stdio. |
| `JAW_UI_HOST` / `JAW_UI_PORT` | UI | Bind address and port. Default `127.0.0.1:8766`. Keep it local. |
| `JAW_STATE_PATH` | MCP | Folder containing the `jaw_state` package, if not the sibling `state/`. |
| `JAW_RUNNER` / `JAW_RUNNER_PATH` | MCP | Disable (`off`) or relocate the browser runner. |
| `JAW_PACKET_DIR` | MCP | Where packet files are written for upload. |
| Email lane variables | email | IMAP host, user, and app password, see email/README.md. Environment only, never logged. |
| `FIRECRAWL_API_KEY` / `HIREBASE_API_KEY` / `HUNTER_API_KEY` / `APOLLO_API_KEY` / `APIFY_API_KEY` / `BLITZAPI_API_KEY` | providers | Provider keys, from secure config / environment only. Unset means that tier is skipped and the hunt pivots to free defaults; `provider_capabilities` shows each connect link. Never commit, never paste in chat. |
| Your JSearch (RapidAPI) key | discovery | Passed by the calling code from your secure storage or environment, never bundled, never read from a file, never logged. Unset means the JSearch lane stays off. A key alone still runs nothing: the paid-source budget defaults to zero until you set one. |
| `JAW_PROVIDER_FREE_CREDIT_CAP` | providers | Cap on free-tier credit spend (reported per call). Default 0: credit providers pivot to free defaults until you set it. |
| `JAW_PROVIDER_PAID_CREDIT_CAP` / `JAW_PROVIDER_PAID_CENT_CAP` | providers | Paid spend caps. Default 0. Only you set these, in the server environment; no tool call can raise them. |

Profile (including Preferred title, the title family the YC no-date
exception matches), keyword lists, salary benchmark, answer bank,
hunt times, timezone, and approval mode live in the state store and
edit in the UI Settings tab. Nothing personal ships in this repo.

---

## Agent support, honestly

The conformance harness proves the MCP server contract against a mock
client. It does not prove any product. Per-agent install tests
(`conformance/per-agent/`) are **UNTESTED for every family** until a
human with an account runs one and records the result.

| Agent family | Path | Install test |
|---|---|---|
| Muse (Meta) | Native Space from SETUP-MUSE.md, or MCP + UI | Untested |
| Claude Code (Anthropic) | MCP over stdio + UI | Untested |
| OpenClaw / Hermes (self-hosted) | MCP stdio or HTTP + UI | Untested |
| Dots (OpenAI) | Action API / MCP where supported | Untested |
| Claude Duet (Anthropic) | Action API / MCP where supported | Untested |
| Gemini Spark (Google) | Action API / MCP where supported | Untested |
| Grok Bot (xAI) | Action API / MCP where supported | Untested |
| Instinct | Action API / MCP where supported | Untested |
| Hark Pro | Action API / MCP where supported | Untested |
| Microsoft 365 Copilot Cowork | Action API / MCP where supported | Untested |
| AGY | Action API / MCP where supported | Untested |

Where a product's features could not be verified, SETUP-AGENTS.md
states the capability requirement instead of asserting the product
has it. An agent with no browser can hunt, score, and prepare
packets; it cannot send. The guide says so per family.

## How it writes

Applications fail on writing as often as on fit. This workflow treats
writing as a checked output, not a hope. The rules below bind every
resume, cover letter, referral draft, and report the agent produces.

### The register

- Plain everyday words. Short sentences. Active voice.
- Answer or claim first. Evidence after. The strongest counterpoint
  faced, not hidden.
- Concrete numbers, names, and dates over adjectives. "Cut triage
  wait from 40 minutes to 12" beats "improved efficiency."
- Specifics from your own record are required: every packet must
  carry at least two or three real details from your master resume.
  Generic praise of yourself is cut.
- No filler. No dead metaphors. No praise for the question.
- No stock machine phrases. A banned-phrase list lives in code
  ("delve", "results-driven", "passionate about", "proven track
  record", "fast-paced environment", and more) and the anti-sameness
  pass rejects them.
- Gaps stated plainly. A guess is never dressed as a fact.

The plain register is the default. Tone is a setting: adjust it in
your profile if your field writes differently. The truth rules below
do not adjust.

### Resume writing: add-only

- Tailoring may **add** truthfully supported keywords from the job
  description and **reword** your existing details to carry them.
- It may **never remove** anything from your master resume: no
  section, role, bullet, metric, or detail. Over-length is flagged
  for your call, never cut behind your back.
- Every packet carries a diff proof: additions and rewordings listed,
  and "Removed from master: nothing", or the removed items named as
  a compliance failure that blocks the send.
- Keywords your record does not support are listed as missing, not
  claimed. Facts are never invented: no employer, date, metric,
  credential, or skill you did not give it.
- A **requirement-evidence map** ties each job requirement to the
  exact resume line that proves it, or marks it unclear or not found.
  That mirrors how hiring teams actually judge the file.

### Cover letters

Every cover letter, and every email application body, is the full
letter in this order. A pitch fragment is never sent.

1. Header: your name and contact details, then the date, in a
   format matching your resume header.
2. Company line and position line.
3. Greeting: a named person when known, else "Dear Hiring
   Manager,".
4. Opening: names the role and the company, and says why the role
   excites you, or names the referral.
5. Body: one or two wins matched to the job description, with real
   numbers. Wins add to the resume; they never repeat it verbatim.
6. Closing: thanks, reiterated interest, and an interview invite.
7. "Sincerely," sign-off, your name, then "Resume Encl.".

- Three to four short **body** paragraphs. The header, company and
  position lines, greeting, sign-off, signature, and enclosure are
  not body paragraphs and do not count: one rule in the rulebook,
  the checklist, and the writing checks. A short mode (200-250
  words) exists only if you opt in. Brief, one page at most.
- Specific to the company and role: the opening names their problem
  or product, not your life story. Openings and structure vary per
  letter, and an opening-copy check stops two letters starting the
  same way.
- No salary unless the posting asks for it. Spelling is checked
  before send.
- Email applications carry the full letter as the body. The subject
  is "Application: <Role> - <Name>" unless the job description
  dictates a subject.
- Logistics handled truthfully in one plain line where they matter:
  location, authorisation, relocation, notice period. Never dressed
  up, never hidden.
- No banned phrases, no template sameness, no claim the resume
  cannot back.
- Enforcement is structural, not advice: the builder in
  writing/jaw_writing/cover_letter.py produces the compliant
  letter, checklist item 4 (the writing item, count stays 16)
  hard-fails a letter missing any element, and the runner and
  email send paths refuse it. Humanizer plus unslop run on every
  letter, and the U+2014 and U+2013 counts end at zero.

### The guides behind it

Five writing guides shape the register. Credit where it is due:

- **George Orwell, ["Politics and the English
  Language"](https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/)**
  plain words over pretentious ones, active over passive, cut every
  word that does no work. The base register.
- **Paul Graham, ["Write Simply"](https://paulgraham.com/simply.html)**
  write the way you talk, short sentences, no fancy vocabulary for
  its own sake. The same plain register, for the internet age.
- **Harvard Writing Center, [Brief Guides to Writing in the
  Disciplines](https://writingcenter.fas.harvard.edu/pages/brief-guides-writing-disciplines)**
  the shape of longer pieces: claim, evidence, counterargument,
  so-what. Cover letters and reports follow it.
- **Maria Popova, [The Marginalian](https://www.themarginalian.org/)**
  the long-form method: open with something concrete, weave real
  connections between ideas, lyricism only where it carries a true
  image. Used for longer writing, never as decoration.

- **ASD-STE100, [Simplified Technical English](https://asd-ste100.org/)**
  countable limits for technical writing only: one instruction per
  sentence, at most 20 words; one topic per descriptive sentence, at
  most 25 words; active voice; one word, one meaning. Technical
  writing means manuals, setup steps, runbooks, API and code docs,
  error text, specifications, test steps, and safety instructions: a
  reader follows it to do or verify a task. It never applies to
  official writing, email, cover letters, resumes, outreach, or
  answers, even when the topic is technical. An email about a server
  outage is official writing. The runbook for fixing it is technical.

Orwell and Graham set the default voice. Harvard sets the structure.
The Marginalian sets the long-form method. ASD-STE100 limits apply to
technical writing only. Plain beats fancy whenever they conflict.
Warmth is bounded: thanks, apology, greeting, or a well-wish only
where the situation entails it and tied to a named thing. Stock
warmth is cut. Warmth never invents a fact, commitment, familiarity,
or praise. Facts stay strict: never invent, ask, simplify, or flag.

### Where writing is enforced

Not advice. Checks:

1. **Packet generation prompts** carry the register, the add-only
   rule, and your master resume as the only fact source.
2. **The anti-sameness pass** scans every packet for banned phrases,
   requires your own specifics, varies structure and openings, and
   runs the opening-copy check.
3. **The mandatory writing pass** runs humanizer plus unslop in
   code on every packet, cover letter, screening answer, outreach
   draft, follow-up, digest, tracker note, UI copy and submission
   text, with your voice sample when set. Setup installs the
   humanizer skill and verifies it; offline,
   the labelled fallback leaves the bundled 26-pattern gate running.
   It is wired into the paths, not left as advice an agent may skip.
4. **The 16-item pre-submission checklist** includes writing items:
   diff proof clean, no banned phrases, specifics present, contact
   details exact, knockout answers word for word, and U+2014 and
   U+2013 counts zero. Those characters are banned, use and mention, in this repo
   and in anything the workflow generates. Sentences use a period,
   comma, colon, or plain hyphen instead. A gate test fails the
   suite if it appears anywhere. A hard fail blocks the send and
   names the item on the card.


## Safety rules

These do not bend per agent. Full text in RULEBOOK.md.

1. **Approval is the user's job, or the user's preset.** Automation
   approval is refused and logged at the store, MCP, and UI layers.
   The automatic-applications toggle ships OFF; only the user turns
   it on, and every auto-approval carries parameter match proof.
2. **LinkedIn is hunt-only.** No application is ever submitted inside
   LinkedIn. External apply pages only.
3. **Resume tailoring is add-only.** Nothing is removed from the
   master resume. Every packet proves it.
4. **The 16-item checklist gates every send.** Hard fail, no send.
5. **No CAPTCHA bypass. No portal accounts created.** A handoff
   outcome discards the role with its exact reason, named in the
   digest, out of every active queue, never resubmitted.
6. **No duplicate applications.** Dedupe by canonical URL and by
   company plus title; applied roles never list as new.
7. **No daily application cap.** There is no daily ceiling on
   applications. The per-site pace holds: at most 5 applications
   per hour per site.
8. **Knockout answers are never guessed.** The answer bank speaks
   word for word; anything ambiguous stops for the user.
9. **Secrets stay out of chat, code, and git.** Environment or vault
   only. Export bundles strip secrets.
10. **Unavailable data is recorded as unavailable**, never invented:
    funding, eligibility, posting dates, salary figures.
11. **Spend never stalls the hunt.** A paid, quota-exhausted or
    unconnected provider pivots to the next free/default adapter;
    the tier that served is named and skipped tiers are told plainly.
    Paid caps default to zero.
12. **Outreach is drafts only.** A draft needs a verified quote
    (dated, linked, the person's own words), do-not-contact clear,
    and a verified email before it is ready. You send it yourself.

## Tests

Every component ships its tests. All use fictional data.

```sh
python3 -m unittest discover -s tests -v              # writing gate, U+2014 ban
python3 -m unittest discover -s state/tests -v        # state store
python3 -m unittest discover -s mcp-server/tests -v   # MCP server
python3 -m unittest discover -s ui/tests -v           # local UI
python3 -m unittest discover -s email/tests -v        # email lane
python3 -m unittest discover -s runner/tests -v       # browser runner (needs Playwright)
python3 -m unittest discover -s scoring/tests -v      # quality gate, ghost risk, fit
python3 -m unittest discover -s writing/tests -v      # style, packet, rendering
python3 -m unittest discover -s discovery/tests -v    # source adapters (offline fixtures)
python3 -m unittest discover -s pipeline/tests -v     # consent, preflight, follow-up
python3 -m unittest discover -s jaw_platform/tests -v # extra tools, digest, evals
python3 -m unittest discover -s providers/tests -v    # providers, tables, pivot rule
python3 -m unittest discover -s self_improve/tests -v # daily self-improvement loop
python3 -m unittest discover -s career/tests -v       # career documents stage
python3 export/test_roundtrip.py                      # export/import
python3 conformance/run_conformance.py --http-port 8765
```

The UI tests include a non-PM role, a Registered Nurse, flowing
through whitelist, eligibility, approval, packet proof, and tracker
export with no product-management assumptions anywhere.

Test counts at v0.19.3, measured from the suites themselves:
1,353 unit tests in the CI suites. Core 217, state 65, MCP server
120, UI 132, email 23, scoring 93, writing 93, discovery 76,
pipeline 271, jaw_platform 55, providers 172, self_improve 9,
career 9, runner 18, plus the export round-trip checks and the
conformance harness against the real MCP server. CI runs every
suite, runner included, on Ubuntu and Windows on every pull request.
Runner tests need
Playwright installed (`pip install -r runner/requirements.txt` and
`playwright install chromium`); without it the browser tests fail
plainly with that message instead of faking a send. Provider tests
use fixture transports only, no live network, no keys, no spend.

## Phase 2 artifact suite (v0.9.0)

Every packet can carry six artifacts, and only six: tailored
resume PDF (the existing DOCX flow, referenced from the packet
file, never re-rendered from text), full CV PDF (referenced from
the master PDF twin), cover letter, cold email, LinkedIn note,
and founder three-liner. There is no X DM kind; asking for one is
refused in code. The LinkedIn note is draft only, labelled in
its own text, and never sent in LinkedIn. You copy and send
outreach yourself.

The artifact table (schema v12, additive) holds kind, version,
sha256, model_or_rules, input_claim_ids and coverage per row.
Existing packet files and cover letters migrate by reference
with hash lineage kept; bytes are never copied. Generation is
rules only, no model and no spend, built from reviewed proof
ledger claims only. Humanizer plus unslop runs on every
artifact with your voice sample honoured, and the banned dash
count ends at zero. Keyword coverage names matched, missing,
and injected keywords with the section and line they landed in.
Missing keywords are listed, never claimed.

Failures are rows too: transient (timeout, rate limit, locked)
or permanent (no PDF twin, no reviewed claims, banned phrase),
and a failed row never counts as ready. A retry takes the next
version. The interlock rail names a single next blocker in kind
order, on the Artifacts tab and in `artifact_list`, so the board
and the agent always agree. The checklist extension folds
artifact presence, banned phrase, removed-content proof and
evidence citations into items 11, 4, 3 and 16 once a suite arms
on first generation. The checklist stays at 16 items, legacy
packets keep the exact gate they had, and nothing is waived.
Tool count is 80 (67 workflow actions, 6 read-only extras, 7
read-only provider tools).
## Phase 3 reach (v0.10.0)

Discovery reaches further, inside each source's terms, checked live
on 14 Dec 2026. The existing Lever, Workable, SmartRecruiters,
Personio and Hacker News lanes sweep through the seed and reach
tools. GitHub hiring issues join as a keyless public lane: the
GitHub REST API allows unauthenticated public-data requests at 60
per hour per IP, one sweep per cadence, attribution kept. Reddit is
manual deep-link only: Reddit blocks unauthenticated API traffic
and requires approved OAuth access, so nothing is fetched or
scraped keyless; a payload from your own approved OAuth client can
be supplied for parsing, with Reddit attribution kept.

Closed roles: a role missing from two consecutive sweeps of its
board gets `closed_at` with sweep evidence and leaves the board
(`list_jobs` and the Review tab agree; `include_closed=true` shows
them). Approval state never changes, a failed board fetch never
closes anything, and a role seen again reopens. The same role in
several cities collapses to one row listing every city.

Profile proof grows three ingest kinds, claims starting unreviewed
as always: GitHub profile (keyless public API or supplied payload),
portfolio crawl (SSRF guarded: private, local, credentialed and
cross-host targets refused, same-host pages only, size capped), and
the LinkedIn export zip you download and supply yourself (profile
files only; connections and messages are never read; LinkedIn is
hunt-only, never scraped, never applied on). Schema v13 is additive
and idempotent.

Onboarding is a six-step wizard (identity, target roles, locations,
sources, profile sources, review) that dry-runs by default, saves
nothing on a dry run, and replays to the same summary from the same
answers. Per-source quality calibration reads outcomes, stays at
zero until five scored outcomes, and is bounded at 5 points with a
plain label; it reorders close calls only. Tool count is 85 (72
workflow actions, 6 read-only extras, 7 read-only provider tools).
## Phase 4 instrument (v0.11.0)

The board can now prove its own numbers. The Instrument tab sits
beside the current pages, never instead of them: key numbers with a
reconciliation block (status, ring and source splits that sum to
the total, discarded apart from approved), an activity stream
attributed per source and per agent, the claims graph with a table
fallback and an honest node cap, provider routing per step, the
delta digest, follow-ups due and missing dates, and the transition
log.

Every job, packet and dispatch status change lands in an immutable
transition log (schema v14, additive): rows can never be edited or
deleted, the same rule as submission evidence. Live updates run
over server-sent events and fail closed: the stream needs your
unlocked session because it names roles and companies as they move,
and with no user token configured it stays off. Ctrl+K opens a
command palette with explicit safety classes. Navigate and read
commands are safe; user_action commands only open the page where
you act unlocked; forbidden commands (submit, approve everything,
turn on automatic applications, delete data) are listed disabled
with the reason. The palette never executes a change.

Provider routing is rules-only by default and spends nothing. The
allowlist is rules plus a local ollama model; a step naming a paid
provider falls back to rules and says why, and secret values are
never rendered on any surface. The delta digest compares against
the previous recorded snapshot; the first run is a baseline, and
recording a snapshot needs your unlocked session. Seven read-only
MCP tools expose the same views to your agent: dashboard_kpis,
activity_stream, claims_graph, provider_routing_status,
delta_digest, followup_queue and transition_log.

`python3 tools/doctor.py` checks Python, database integrity,
schema, the transition log triggers, provider routing, alert
backlog and disk space, reporting secrets as present or absent
only. `python3 tools/build_installers.py` builds installers for
Windows, macOS and Linux: the host platform gets a built bundle
with checksums, the others get installer scripts labelled
script-only-unverified until a person runs each one on its own
platform. No installer asks for admin rights or secrets, and an
existing database is backed up, never overwritten.

## Phase 1 proof spine (v0.8.0)

Every claim about you now traces to a source. The proof ledger
(schema v11, additive and idempotent) holds profile sources, claims
with FTS5 search, claim edges, role requirements and the evidence
linking them. Ingest a file (PDF, DOCX, TXT, MD through the existing
extraction paths), a JSON Resume, or manual text; a repeat ingest
of the same source pulls nothing twice, and the import report names
pulled, skipped and capped counts. Location is detected from a
labelled line or JSON Resume field, or it says not stated. Nothing
is invented, and non-tech CV families parse first-class: clinical,
teaching, legal, finance, operations, sales, hospitality, trades.

Claims start unreviewed, and unreviewed claims never explain a role
or feed fit. `ledger_explain_role` answers why this role, why now
and what is missing, citing at least two reviewed claims plus one
gap, or it says insufficient evidence plainly. Backfill from master
CV twins is dry-run by default and its claims still start
unreviewed. The Profile tab lists sources and claims with review
state; deleting a source cascades its claims, edges and evidence.

Fit v2 is surfacing only: job cards and `list_jobs` show the
component breakdown and `fit_model_version`
(`fit-v2-rules-hash-1`). The semantic component is an offline hash
similarity, labelled rules only, no model download, no network.
Feedback is bounded (5 points per component, 10 total) and never
overrides approval, the 16-item checklist, or your fit bar. The fit
bar itself is your setting: for example, a user might set it at 65,
another at 80; the shipped default preset stays OFF and nobody
changes your bar for you. Tool count at v0.8.0 was 78 (65 workflow actions, 6
read-only extras, 7 read-only provider tools).

## Phase 0 honesty (v0.7.0, includes v0.6.8)

Proof before prose. Gate reason codes are recorded at save time in
a gate_events table, record-only: no decision, threshold or
approval changes. gate_explain shows verdict, rule codes, evidence
and one fix hint per role. source_diagnostics names last attempt,
last success, failures, error class and one repair hint per
source; never-run sources say so. cadence_status names hunt,
pipeline, digest and self-improve slots with last and next times.
list_jobs carries a Fit, Gate, Fresh signal strip; Fresh unknown
stays unknown. Workflow counts reconcile exactly with discarded
apart from approved, and the alert block names due, deferred,
failed, sent and suppressed apart. The board header, job cards and
Providers tab show the same honesty surface. v0.6.8 pipeline stall
fixes ship inside this release; there is no separate v0.6.8
release.

P0 package adoption (v0.12.2): the separately built P0 package was diffed
against v0.11.0 and only its better detail was adopted. gate_explain
now also returns rule-by-rule detail (blocking or warning, label,
meaning, one fix), a human summary and a next step; the recorded
verdict stays authoritative. The signal strip adds gate_signal
(pass, warn, blocked) and fresh_days counted from the posting date
only, never a discovery date. source_diagnostics adds successes,
consecutive failures and a degraded flag at three in a row.
cadence_status reads optional cadence_settings (slot times,
cadence_paused_until) and returns a next-slot summary. The PRD and
its implementation report now live in docs/. Everything else in
the package was an older base and was rejected as regression.

Provider row guards (v0.19.3): pay keeps the period it was stated
in, so hourly or weekly pay is never turned into an invented yearly
figure and only yearly pay fills the yearly fields. Malformed rows
are skipped instead of breaking a sample, a kept row needs a title,
a company, and secure https links, paged samples stop at a hard cap
or a repeating page marker and are labelled partial instead of
discarded, and shared samples are filtered on the user's own
computer so search words and city are never sent. An unsupported
country fails before any network call and keyless lanes send no
secret header. No user interface change, so screenshots stand.

Per-employer application limits (v0.19.2): the user can record an
employer's own cap in config (employer, max_open, window_days,
rejection_pause_days), for example 3 open Checkr applications in
30 days with a 30 day pause after any Checkr rejection. Open means
receipted and not rejected and not withdrawn, counted in a rolling
window. A role at the limit or inside the pause stays queued with a
label naming the employer, the open count, and the opening date,
and the block covers auto approve, tailoring, and sending. No
config means no change. No user interface change in this release,
so the screenshots stand.

README and screenshots refresh (v0.19.1): the board now shows the
YC no-date exception on the job card, with the preferred title
family named, and Settings gains a Preferred title field that saves
to your profile. Screenshots are recaptured from the current board
on fictional demo data, including the YC exception card. The README
names every discovery channel, the JSearch bring-your-own-key lane,
the shipped 60-employer seed registry, the Nigerian board examples,
and Gmail alerts, and states plainly that Gemini grounding is
proposed, not built. Test counts and the roadmap match the shipped
release.

YC no-date exception (v0.19.0): a Y Combinator role matching the
user's preferred title family with no posting date enters the
pipeline instead of manual browse, with labelled evidence stored
on the role, the checklist freshness item passing under the named
exception, held roles released on the next workflow pass, and the
duplicate guard by company plus title plus location and by URL at
application time. No date is guessed and every other gate is
unchanged.

Closeout wiring and proof (v0.18.0): the built rows now close in
the repo, with proof labelled fixture, mock or live in
docs/PROOF-LEDGER.md. Seed lists build and validate offline with
tools/seed_list.py. Optional MiniLM similarity is wired into
scoring behind an opt-in, with TF-IDF still the default and a
labelled fallback when the model is absent. Starter resume
templates compile through the user's own TeX tool when present
and fall back labelled when it is not. ATS apply hosts match by
exact suffix, so lookalikes hand off. Task dispatch wires the
catalog check at config load, catalog pricing into the cost
tracker, provider adapters and CLI routing under their guards.
MCP Streamable HTTP refuses cross-origin browser calls, and the
local UI token matrix plus remote bind guard are test-proven.
The extension install fixture and fill-core tests run in CI.
Landing, demo video and mock demo deploy on any static host per
docs/DEPLOY-STATIC.md. Bring-your-own throughout: each user
supplies their own keys and tools, and no live service is claimed
where proof is a fixture or mock.

Career phases 3 to 5 (v0.17.0): tiered reply classification
(only an exact-match rejection or receipt is auto-eligible, and
even then a status changes only through your approval),
follow-up cadence with a two-draft cap, advisory channel
patterns, a verified story bank feeding cover angles inside
the one-page budget, held interview and offer stages (accept
is never allowed here), a labelled manual outreach draft, and
platform guards: data contract in CI, plugin consent gate,
privacy guard, encrypted backup and restore, and an MCP tool
diet. Guide: docs/PHASES-3-5.md. Optional integrations are
bring-your-own: you supply your own tools and keys through
your own secure storage. Nothing is customised to any one
person, and where a live service needs your key, proof is a
labelled fixture or mock until you run it with your key.

Board parity (v0.17.0): cover letters now start from the template
bank. Agents browse it with `get_cover_template_bank` before
drafting, record the selected template ids and bank version on the
packet, and run humanizer plus unslop after drafting. The checklist
writing item hard-fails a missing or unknown template record, a
stale bank version, and any rendered cover PDF that is not exactly
one page, whatever the master page count is. The automatic
applications preset defaults to fit 60 with ring1, ring2 and
unknown-date roles eligible once the user turns the toggle on.
Movement counts split today's attempts into started, submitted,
blocked and failed beside applied today. Tailoring and submission
passes run every 5 minutes. The employer seed loader also accepts
the board-list shape (source plus board slug, top50 flag), so large
validated board lists load without conversion. CI runs every Python
test suite on every pull request, runner included. Tool count is 99
(77 workflow actions, 15 read-only extras, 7 read-only provider
tools).

Telegram alert channel (v0.15.1): submission alerts can go to a
Telegram bot you own. Settings gains the setup guide steps, Link
Telegram with a one-time /start code, Find my chat, link status,
Send test message, and Unlink. The token lives only in secure
storage and is read at send time; it never enters the database,
link state, logs, or error text. One message per submission, exact
text, rate limited, 429 retry_after honoured. Telegram chosen but
not linked leaves alerts pending with a warning; nothing falls
back silently. The WhatsApp channel option is removed; a stored
legacy value maps to agent chat on read. Guide:
docs/telegram-alerts.md. CLI: tools/notifications.py
telegram-link, telegram-find-chat, telegram-status, telegram-test,
telegram-unlink, send-telegram.

Phase 4 owner slice (v0.14.0): Greenhouse apply URLs must match one
of six exact hosts, or an exact embedded-board host registered for
that company. A lookalike host hands off with the reason named,
never clean. Five more LLM providers (DeepSeek, Mistral, Groq,
Together, xAI) join provider status and routing on the same guards:
keys from the environment only, model from your mapping only, no
live call by default. The task-to-model mapping can be checked
against the live models.dev catalog at config load, and catalog
prices feed the cost tracker, where a $0 cap still refuses every
paid call. CLI-subscription routing is documented opt-in only
(docs/CLI-ROUTING.md): consent, risk warning acknowledged and a
daily cap, with Codex refused by name. Notion publish is one-way,
dry-run first and metadata only; a live run needs your own token
and database, and nothing sends without them. Source health now
labels a source degraded at three failures in a row, with the
failure count shown. New users with no master resume get two
starter LaTeX layouts; a user with a master keeps the master
design and the template path refuses.

Closed roles and Windows helpers (v0.13.4): `detect_closed_roles`
checks active roles for positive evidence only. An ATS record or
apply page answering 404 or 410, or page wording that says closed
or filled, sets `closed_at` with evidence. Timeouts, 403 walls and
login pages are unknown and write nothing. Status is never
rewritten, closed roles cannot be approved through any path, the
Review tab shows a Closed chip with the evidence, and the
two-missed-sweeps rule still applies beside it. Real fetches need
`JAW_ATS_ALLOW_NETWORK=1`; LinkedIn is never fetched. Windows gets
`jaw-doctor.ps1` (health check, tool count read live) and
`run-jaw.ps1` (starts the board) at the repo root. Tool count is
98 (77 workflow actions, 14 read-only extras, 7 read-only
provider tools).

Throughput reverse (v0.13.3): submissions clear faster than hunts
add. Dispatch is priority ordered, Ring 1 first then fit, the
16-item checklist runs at packet approval so no packet sits queued
unchecked, every completed agent slot refills at once up to 10
parallel application agents, and tailoring runs 30 roles with 10
workers every 5 minutes. Hunt reports read live status, so an
auto-approved role is never called awaiting approval. Capacity
planning sizes workers with headroom over arrival rate plus backlog
drain. No daily cap; per-site pace of 5 starts per hour, checklist,
duplicate guard and CAPTCHA stop still apply.

No daily application cap (v0.13.2): the daily limit is removed
everywhere. The automatic-applications preset, the consent ladder,
volume selection and campaign presets carry no daily cap or ceiling,
Settings has no daily-limit field, and a legacy stored daily_limit
or daily_cap key is dropped and ignored, never enforced. The
per-site pace of 5 starts per hour per site, the 16-item checklist,
the duplicate guard and the CAPTCHA stop still apply.

Master cover letter and form guide (v0.13.0): Settings now holds a
master cover letter beside the master resume, plus an editable
Application Form Filling Guide. Tailoring changes employer, role and
ATS slots only; tone, writing style and design format are preserved.
Every dispatch carries the current guide and its version, and agents
log the version in evidence, so edits take effect immediately on
outgoing applications. Submission filenames copy the master stem
exactly and checklist item 3 hard-fails a renamed file. The ATS
guidebook lives at docs/playbooks/ats-guidebook.md with editable
agnostic templates in docs/templates/.

## Pipeline stall fix (v0.6.8, shipped in v0.7.0)

Four stalls fixed, safety gates unchanged. Absence notes such as
"No sponsorship wording shown" are not knockout questions and never
hard-stop a packet; only real explicit wording gates, and ambiguous
means real restriction wording with no country named. Automatic
applications now pass eligibility unclear by default, because unclear
means no restriction evidence; unticking it in Settings records an
explicit exclusion, country-restricted still never passes, the fit
threshold is unchanged, and the same company and title auto-approves
once. Unhealable blocks (knockout review, duplicate, eligibility)
are marked waiting and never requeued; dispatch records and agents
start only for submittable roles. Ready counts exclude discarded
and superseded packets.

## FAQ

**Does it apply for me while I sleep?**
It hunts, scores, and prepares while you sleep. By default it sends
only roles you approved; in Auto packet mode, packets for approved
roles send without a second approval. If you turn automatic
applications ON in Settings, roles fitting your preset parameters
are also auto-tailored and applied while you sleep, each one
audit-logged with its parameter match proof. The toggle ships OFF
and nobody enables it for you.

**What happens when a site needs a human?**
The role is discarded, not parked. A CAPTCHA, login wall or
human-verification stop takes it out of every active queue, keeps
its record with the reason in the tracker, names it in the digest,
and never resubmits it. Your sitting totals never count it.

**Which roles and places does it support?**
Any role, any location. Fit scoring, keyword lists, eligibility,
salary benchmark, and sources are all driven by your profile and
settings. Shipped defaults are labelled examples that setup replaces.

**Why never apply inside LinkedIn?**
Account safety. Automated in-platform applying risks restriction or
suspension. The workflow hunts there and applies on the employer's
own page, where the application also lands better.

**What if a form asks something the answer bank does not cover?**
The send stops as needs-you, with the exact question. Nothing is
guessed, and no other country is picked to pass a form.

**Where does my data live?**
One SQLite file on your machine (`JAW_DB_PATH`), plus packet files
you control. Export a secret-free JSON bundle any time from `export/`.

**Do I have to pay for data providers?**
No. Keyless feeds, your own posting corpus, and stored jobs run the
tables and benchmark for free. Hirebase and Hunter free tiers add
more at no cost. Credit providers spend only inside a free-tier cap
you set; paid caps default to zero. When a paid or exhausted tier
cannot serve, the hunt pivots to the free default and tells you
what was skipped, it never stalls waiting for spend.

**Can I run it without an agent?**
The board, state, and runner work standalone, but hunting, tailoring,
and scheduling are agent work. Without an agent you have a tracker,
not a workflow.

## Roadmap

Releases ship from this repo. The current release is v0.19.3, and
the download link at the top always points at the latest one, with
installers and checksums attached. Open work is tracked in
[GitHub Issues](https://github.com/ArchibongHQ/just-hire-me-agentic-workflow/issues).
What remains unproven, plainly: per-agent install tests are still
untested for every agent family until a person with an account runs
one and records the result. Live IMAP verification, a live JSearch
run on a user's own key, and real-ATS runner hardening still need a
live account or a live board to prove. The Windows and macOS
installer scripts stay labelled script-only-unverified until each is
run once on its own platform. A Gemini grounding lane for Google
postings is proposed, not built. PACKAGING-PLAN.md holds the build
history and the full unproven list.

## Grow insights and openings snapshot (v0.12.1)

The `grow_gaps` tool counts missing proof terms across strong
matches (fit 65 by default), once per role, with example employers.
A gap means "not found in profile evidence", never that you lack
the skill. The hint is always the same honest one: add real
evidence, or practise it, then update your profile. Missing terms
are never claimed in a packet. Skill evidence is weighted by
origin: work proof 1.0, project 0.9, qualification 0.7, a skills
list alone 0.4, so proven work outweighs a list. The openings
snapshot exports public fields only (title, company, location,
posting date, apply link), excludes closed, discarded, applied
and skipped roles, and says "not recorded" for the checked date
until a recheck exists. Privacy in one page: [docs/PRIVACY.md](docs/PRIVACY.md).
Tool count is 98.


## Public face, extension and embeddings (v0.15.0)

- `landing/`: a one-file landing page with a 25 second demo video
  and poster, rendered from mock data. No trackers, no invented
  proof. Design checks and waivers: `docs/DESIGN-GATE.md`.
- `demo/`: a mock review board with fictional roles. Sending is
  disabled and the key field is inert.
- `extension/`: a Manifest V3 autofill extension for LinkedIn,
  Indeed and Workday forms. Fill only: it never submits, never
  touches passwords, salary fields or declarations, and stores your
  profile only in your browser.
- `docs/adapters/` plus `skills/job-sources/`: the thirteen job
  source adapters documented one per page.
- `scoring/embeddings.py`: optional local MiniLM embeddings, off by
  default. Benchmarked against TF-IDF on 1,424 real postings on
  18 December 2026; TF-IDF won the overall ranking on all three test
  profiles, so TF-IDF stays the default. Full record:
  `docs/EMBEDDINGS-BENCHMARK.md`.


## Contributing

Issues and pull requests are welcome. Keep the rules: no approval
automation, no LinkedIn applying, no CAPTCHA bypass, add-only
tailoring, plain language in docs and UI copy, fictional data in
tests and screenshots. Small atomic commits, feature branches, pull
requests against `main`.

## Files in this package

- `README.md`: this file.
- `SETUP-FOR-AGENTS.md`: give this repo to your agent; it sets up the rest.
- `AGENT-MANUAL.md`: how any agent runs the workflow, day to day.
- `ACTION-API.md`: the typed action contract, plus the MCP server spec.
- `SETUP-MUSE.md`: step-by-step setup inside Muse.
- `SETUP-AGENTS.md`: setup per agent family, with honest capability notes.
- `RULEBOOK.md`: every standing rule, generic, no personal data.
- `PACKAGING-PLAN.md`: what is ready now, what still needs building.
- `state/`, `mcp-server/`, `ui/`, `runner/`, `email/`, the portable components.
- `scoring/`, `writing/`, `discovery/`, `pipeline/`, `jaw_platform/`, the
  feature packages: screening, writing checks, sources, guarded
  submission and follow-up, platform extras.
- `providers/`: the aggregator lane: capability interfaces and
  adapters, tables, benchmark, exec finder, post research, drafts,
  capability probe, budget guard. See providers/README.md.
- `docs/playbooks/`: LinkedIn profile and credential/visa evidence playbooks.
- `conformance/`: install-test harness and per-agent scripts.
- `export/`: bundle export/import and template.
- `docs/screenshots/`: board screenshots on fictional demo data.
- `packaging/`: Windows, macOS and Linux installer scripts; see packaging/README.md for the verified and unverified labels.
- `landing/`, `demo/`: the public landing page, demo video and mock board.
- `extension/`: fill-only browser autofill for LinkedIn, Indeed and Workday.
- `docs/adapters/`: one page per job source adapter.
- `LICENSE`: MIT.

## Licence

MIT. See [LICENSE](LICENSE). Use it, fork it, change it. Keep the
copyright notice.

Header block: a small sender header is added once to the master cover template. Company and date auto-fill per application, no per-application approval. Design otherwise stays as the master.
