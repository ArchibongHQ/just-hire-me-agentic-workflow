# Just Hire Me

**Just Hire Me is an Agentic Workflow for job hunting.** Your AI agent
hunts for fresh jobs, checks fit, tailors your resume and cover letter,
and sends applications — only after you approve them. You hold the one
gate that matters. The agent does the legwork.

[![Licence: MIT](https://img.shields.io/badge/licence-MIT-green.svg)](LICENSE)
[![Status: v0.3.0](https://img.shields.io/badge/status-v0.3.0-blue.svg)](PACKAGING-PLAN.md)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-yellow.svg)](#manual-install)

Maintainer: Peter Archibong (ArchibongHQ)

**Any role. Any location. Any agent.** Nursing in Toronto, sales in
Lagos, engineering in Berlin, design in Nairobi, operations in Dubai,
product anywhere. The workflow is role- and location-agnostic, and
agent-agnostic: it runs with Muse, Claude Code, OpenClaw, Hermes, and
other always-on agents through one documented tool contract. Every
shipped default — the example whitelist title, the example salary
table, the example regional boards — is a starting example. Setup
asks your role and region and replaces them with yours.

---

## Give this repo to your agent

The fastest install: hand this repository to your personal agent —
Claude, Codex or any coding agent, or any always-on agent that can read
files and call tools — and say:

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
- **Tailors your resume by adding only.** True keywords are added,
  existing lines are reworded to carry them, and nothing is ever
  removed from your master resume. Every packet carries the proof:
  "Removed from master: nothing." Unsupported keywords are listed as
  missing, never claimed.
- **Maps every requirement to evidence.** Each job requirement points
  at the exact resume line that proves it, or says "Not found — not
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
- **Tracks referrals.** Your agent finds likely referrers and drafts
  plain 15-minute-chat requests plus a forwardable blurb. You approve
  and send every message yourself. There is no auto-send path.
- **Watches for stuck sends.** A send stuck over 4 hours gets checked
  against your email, then retried once. Every send keeps the exact
  confirmation wording as proof.
- **Prioritises Y Combinator listings and verified recently funded
  startups** inside each ring, with the funding round, date, and
  source recorded. Unverified funding gets no badge.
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
  and fixed, per-application variation so letters do not converge,
  a specificity gate with a swap test, a parse test on generated
  files, first-15-seconds layout check, and LaTeX/Typst/HTML
  rendering with a text fallback that never blocks on a missing
  renderer. No detector or ATS-score promise, anywhere.
- **Finds roles from official boards and feeds** (`discovery/`):
  public ATS adapters (Greenhouse, Lever, Ashby, Workday,
  SmartRecruiters, Workable, Recruitee, Personio, Breezy), RSS/Atom,
  community threads, email alerts, regional boards and talent
  platforms, an Easy Apply mirror hunt with a blocked list, source
  health logging, and a per-source scheduler. Hunt-only sources stay
  hunt-only.
- **Guards the send and follows up** (`pipeline/`): form preflight
  blocks, attempt audit trail, tiered submission with handoff
  packets, email applications only with your approval, follow-up
  drafts on day 7 and 14 (close day 21), funnel metrics with a
  weekly review, interview packs, and a fuller tracker. Guarded
  auto-apply exists only as your explicit opt-in with a consent
  timestamp, minimum fit, and daily limit; approve-each is the
  default and automation never approves silently.
- **Runs on your terms** (`jaw_platform/`): six extra read-only MCP
  tools, LLM provider adapters with no bundled keys and no hardcoded
  model IDs, a hard cost cap (default zero paid calls), digests
  configurable 1–5 a day, dashboard data, dark mode snippets, an
  eval harness, campaign presets, and playbooks for your LinkedIn
  profile and credential/visa evidence (`docs/playbooks/`).

## The board

A local web UI runs on your own machine. No account, no cloud.
Review, Pipeline, Referrals, Tracker, Settings — the same board for
every agent family. Reading is open; every change needs your user
token, so automation without the token cannot approve anything.

![Review tab: fresh roles in rings, waiting for approval](docs/screenshots/review.png)

![Pipeline tab: packets, checklist results, and proof](docs/screenshots/pipeline.png)

![Settings tab: profile, keyword lists, salary benchmark](docs/screenshots/settings.png)

Screenshots use fictional demo data (`ui/seed_demo.py`). No real
person, company, or application appears in them. The board works at
phone width without sideways scroll:

<img src="docs/screenshots/review-phone.png" alt="Review tab at phone width" width="320">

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
- **You approve every role. Automation never approves.** There is no
  setting that changes this. The guard is enforced in the state store,
  the MCP server, and the UI, and refusals are logged.
- **LinkedIn is hunt-only.** The workflow finds jobs there. It never
  applies there. The browser runner refuses LinkedIn URLs before the
  page even loads.
- **No CAPTCHA is ever solved or bypassed. No portal account is ever
  created for you.** If a site blocks the agent, you get the exact
  block and the next step.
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
| `mcp-server/` | The tool contract: 35 MCP tools (stdio + Streamable HTTP) — 29 workflow actions plus 6 read-only extras. User-only tools need your token plus `user_initiated=true`. | Your agent |
| `scoring/` | Quality gate, ghost risk, true-age freshness, explainable fit, pay screen, canonical opportunity model. | Your agent |
| `writing/` | Style checker, humanizer, packet checks, rendering with parse test. | Your agent |
| `discovery/` | ATS/feed/community/alert adapters, source registry, health, scheduler. | Your agent |
| `pipeline/` | Consent model, preflight, audit, follow-up drafts, funnel metrics, tracker. | Your agent |
| `jaw_platform/` | Extra MCP tools, LLM adapters, cost cap, digest, dashboard data, evals, launcher. | Your agent |
| `docs/playbooks/` | LinkedIn profile rebuild and credential/visa evidence playbooks. You do the profile actions. | You |
| `state/` | Portable state store: jobs, packets, profile, referrals, events, cursors, benchmark. One SQLite file. | Everything |
| `ui/` | The board: Review, Pipeline, Referrals, Tracker, Settings. Standard library only. | You |
| `runner/` | Browser submission runner (Playwright/Chromium): form fill and upload on external apply pages only. | Your agent |
| `email/` | Email lane: IMAP alert scan and confirmation checks for Outlook, Yahoo, self-hosted mail. | Your agent |
| `conformance/` | Mock MCP client harness plus one install-test script per agent family. | Setup |
| `export/` | Secret-free JSON bundle export/import, with a template bundle. | You / your agent |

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

# 1. State + MCP server (Python 3.11+, standard library only)
export JAW_DB_PATH="$HOME/just-hire-me.db"
export JAW_USER_TOKEN='choose-a-long-token-only-you-know'
python3 conformance/run_conformance.py --http-port 8765   # prove the contract
./mcp-server/run.sh                                       # stdio; set JAW_HTTP_PORT for HTTP

# 2. The board
python3 ui/server.py        # http://127.0.0.1:8766

# 3. Browser runner (only piece with a dependency)
pip install -r runner/requirements.txt
playwright install chromium
```

Then follow [SETUP-AGENTS.md](SETUP-AGENTS.md) for your agent family,
or [SETUP-MUSE.md](SETUP-MUSE.md) inside Muse. Try the board with
fictional data first: `JAW_DB_PATH=/tmp/demo.db python3 ui/seed_demo.py`.

## Configuration

| Variable | Used by | Meaning |
|---|---|---|
| `JAW_DB_PATH` | state, MCP, UI, runner, export | Path to the SQLite state file. Back this up; it is your board. |
| `JAW_USER_TOKEN` | MCP, UI | Your approval token. Unset means every user-only action is refused. Never commit it, never paste it in chat. |
| `JAW_HTTP_PORT` | MCP | Serve MCP over Streamable HTTP on this port instead of stdio. |
| `JAW_UI_HOST` / `JAW_UI_PORT` | UI | Bind address and port. Default `127.0.0.1:8766`. Keep it local. |
| `JAW_STATE_PATH` | MCP | Folder containing the `jaw_state` package, if not the sibling `state/`. |
| `JAW_RUNNER` / `JAW_RUNNER_PATH` | MCP | Disable (`off`) or relocate the browser runner. |
| `JAW_PACKET_DIR` | MCP | Where packet files are written for upload. |
| Email lane variables | email | IMAP host, user, and app password — see email/README.md. Environment only, never logged. |

Profile, keyword lists, salary benchmark, answer bank, hunt times,
timezone, and approval mode live in the state store and edit in the
UI Settings tab. Nothing personal ships in this repo.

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
  and "Removed from master: nothing" — or the removed items named as
  a compliance failure that blocks the send.
- Keywords your record does not support are listed as missing, not
  claimed. Facts are never invented: no employer, date, metric,
  credential, or skill you did not give it.
- A **requirement-evidence map** ties each job requirement to the
  exact resume line that proves it, or marks it unclear or not found.
  That mirrors how hiring teams actually judge the file.

### Cover letters

- Three to four short **body** paragraphs. The greeting, sign-off,
  and signature lines are not body paragraphs and do not count —
  one rule in the rulebook, the checklist, and the writing checks.
  A short mode (200–250 words) exists only if you opt in. One page,
  always.
- Specific to the company and role: the opening names their problem
  or product, not your life story. Openings and structure vary per
  letter, and an opening-copy check stops two letters starting the
  same way.
- Your strongest matching proof in the middle, with numbers.
- Logistics handled truthfully in one plain line where they matter:
  location, authorisation, relocation, notice period. Never dressed
  up, never hidden.
- No banned phrases, no template sameness, no claim the resume
  cannot back.

### The guides behind it

Four writing guides shape the register. Credit where it is due:

- **George Orwell, ["Politics and the English
  Language"](https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/)**
  — plain words over pretentious ones, active over passive, cut every
  word that does no work. The base register.
- **Paul Graham, ["Write Simply"](https://paulgraham.com/simply.html)**
  — write the way you talk, short sentences, no fancy vocabulary for
  its own sake. The same plain register, for the internet age.
- **Harvard Writing Center**
  ([writingcenter.fas.harvard.edu](https://writingcenter.fas.harvard.edu/))
  — the shape of longer pieces: claim, evidence, counterargument,
  so-what. Cover letters and reports follow it.
- **Maria Popova, [The Marginalian](https://www.themarginalian.org/)**
  — the long-form method: open with something concrete, weave real
  connections between ideas, lyricism only where it carries a true
  image. Used for longer writing, never as decoration.

Orwell and Graham set the default voice. Harvard sets the structure.
The Marginalian sets the long-form method. Plain beats fancy whenever
they conflict.

### Where writing is enforced

Not advice. Checks:

1. **Packet generation prompts** carry the register, the add-only
   rule, and your master resume as the only fact source.
2. **The anti-sameness pass** scans every packet for banned phrases,
   requires your own specifics, varies structure and openings, and
   runs the opening-copy check.
3. **The 16-item pre-submission checklist** includes writing items:
   diff proof clean, no banned phrases, specifics present, contact
   details exact, knockout answers word for word. A hard fail blocks
   the send and names the item on the card.


## Safety rules

These do not bend per agent. Full text in RULEBOOK.md.

1. **Approval is the user's job only.** Automation approval is refused
   and logged at the store, MCP, and UI layers.
2. **LinkedIn is hunt-only.** No application is ever submitted inside
   LinkedIn. External apply pages only.
3. **Resume tailoring is add-only.** Nothing is removed from the
   master resume. Every packet proves it.
4. **The 16-item checklist gates every send.** Hard fail, no send.
5. **No CAPTCHA bypass. No portal accounts created.** Blocks are
   reported with the exact wording and the next step.
6. **No duplicate applications.** Dedupe by canonical URL and by
   company plus title; applied roles never list as new.
7. **Rate caps hold.** At most 5 applications per hour per site.
8. **Knockout answers are never guessed.** The answer bank speaks
   word for word; anything ambiguous stops for the user.
9. **Secrets stay out of chat, code, and git.** Environment or vault
   only. Export bundles strip secrets.
10. **Unavailable data is recorded as unavailable**, never invented:
    funding, eligibility, posting dates, salary figures.

## Tests

Every component ships its tests. All use fictional data.

```sh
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
python3 export/test_roundtrip.py                      # export/import
python3 conformance/run_conformance.py --http-port 8765
```

The UI tests include a non-PM role — a Registered Nurse — flowing
through whitelist, eligibility, approval, packet proof, and tracker
export with no product-management assumptions anywhere.

## FAQ

**Does it apply for me while I sleep?**
It hunts, scores, and prepares while you sleep. It sends only roles
you approved. In Auto packet mode, packets for approved roles send
without a second approval. Role approval itself is never automated.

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

**Can I run it without an agent?**
The board, state, and runner work standalone, but hunting, tailoring,
and scheduling are agent work. Without an agent you have a tracker,
not a workflow.

## Roadmap

Open work is tracked in
[GitHub Issues](https://github.com/ArchibongHQ/just-hire-me-agentic-workflow/issues):
per-agent install test execution, live IMAP verification, real-ATS
runner hardening, and the first release. PACKAGING-PLAN.md holds the
build history and what remains unproven.

## Contributing

Issues and pull requests are welcome. Keep the rules: no approval
automation, no LinkedIn applying, no CAPTCHA bypass, add-only
tailoring, plain language in docs and UI copy, fictional data in
tests and screenshots. Small atomic commits, feature branches, pull
requests against `main`.

## Files in this package

- `README.md` — this file.
- `SETUP-FOR-AGENTS.md` — give this repo to your agent; it sets up the rest.
- `AGENT-MANUAL.md` — how any agent runs the workflow, day to day.
- `ACTION-API.md` — the typed action contract, plus the MCP server spec.
- `SETUP-MUSE.md` — step-by-step setup inside Muse.
- `SETUP-AGENTS.md` — setup per agent family, with honest capability notes.
- `RULEBOOK.md` — every standing rule, generic, no personal data.
- `PACKAGING-PLAN.md` — what is ready now, what still needs building.
- `state/`, `mcp-server/`, `ui/`, `runner/`, `email/` — the portable components.
- `scoring/`, `writing/`, `discovery/`, `pipeline/`, `jaw_platform/` — the
  feature packages: screening, writing checks, sources, guarded
  submission and follow-up, platform extras.
- `docs/playbooks/` — LinkedIn profile and credential/visa evidence playbooks.
- `conformance/` — install-test harness and per-agent scripts.
- `export/` — bundle export/import and template.
- `docs/screenshots/` — board screenshots on fictional demo data.
- `LICENSE` — MIT.

## Licence

MIT. See [LICENSE](LICENSE). Use it, fork it, change it. Keep the
copyright notice.
