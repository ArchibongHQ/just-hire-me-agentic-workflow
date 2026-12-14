# PRD: Just Hire Me 1.0 ,  Proof-First Career Engine

| Field | Value |
|---|---|
| Document | Product Requirements Document |
| Version | 1.0 (draft, awaiting approval) |
| Date | 2026-12-14 |
| Owner | You (Peter Archibong) |
| Builder | Your coding agent (this session) |
| Target repo | `just-hire-me-agentic-workflow` (MIT) |
| State DB | `just-hire-me/jaw.db` |
| Status | **P0 implemented 2026-12-14. P1 awaits your go.** |

---

## 0. Approval gate

Status 2026-12-14: rebuild approved for **P0 to P2 only**, with a stop and review
after P2. **P0 is built and green.** The six open questions in §19 are answered
and locked. P1 is the next phase.

---

## 1. Context and problem

`just-hire-me-agentic-workflow` today is a local, single-file, agent-driven job
hunt: 66 MCP tools, ring triage, an approval gate, a 16-item packet checklist,
14 verified employer ATS boards, six keyless job feeds, a local board UI,
schedules, digests, backups and a self-improvement loop.

What it does not do yet, compared to the public JustHireMe workbench
(`vasu-devs/JustHireMe`, AGPL-3.0):

1. It cannot **ingest a profile from many formats** (GitHub, portfolio, LinkedIn
   export, JSON Resume) and turn it into a structured, queryable body of
   evidence.
2. It has no **evidence graph**: a packet's requirement-to-evidence map exists
   per packet, not per person, and nothing else can reuse it.
3. It produces **one tailored artifact** (cover letter) plus the unchanged
   master PDF. The competitor produces six artifacts, each versioned.
4. Its **discovery catalogue is narrower**: ATS seeds plus six feeds, but no
   Lever, Workable, SmartRecruiters, Personio, Hacker News, Reddit or GitHub
   lanes.
5. Its **quality gate** lives partly in title filters and blacklists, with no
   machine-readable "why filtered" reason code shown in the UI.
6. Its **board UI** is functional but not an instrument: no KPI dashboard, no
   per-source activity stream, no graph view, no interlock visual for the
   approval → packet → send chain.
7. It has **no first-run onboarding**, no diagnostics screen, no per-step LLM
   provider routing, and no scheduler surface beyond cron strings.

The goal of 1.0 is feature parity across those areas **with an independent
design and a stronger safety model**, without shipping the competitor's code,
visual language or copy.

---

## 2. Sources audited (evidence table)

| Source | What it gave us | How we used it |
|---|---|---|
| `github.com/vasu-devs/justhireme` (clone, 527 files) | `README.md`, `docs/FEATURE_TEST_MATRIX.md` (ointment of 7 feature groups, 620 backend tests), `docs/ARCHITECTURE.md`, `docs/source-adapters.md`, `docs/MCP.md`, `src/features/*` (activity, apply, dashboard, graph, pipeline, profile, settings), `backend/*` module map, `Designs/JustHireMe (Remix)` prototype | Feature inventory and interaction patterns only. No code, CSS, strings or assets copied. |
| `www.justhireme.ai/how-it-works/` (live) | User-facing promises: 7-30 day window, closed-role removal, profile graph, match overview with evidence and gaps, five drafts, apply-yourself model | Product promises to match or beat, in our own words |
| `www.justhireme.ai/desktop/` + GitHub release `v1.7.0` | Packaging model: thin installer plus first-run runtime pack; Windows/macOS/Linux; auto-update | P4 packaging input only |
| `github.com/ArchibongHQ/REA` (clone, 10,742 files) + `rea-agents` v6.7.0 CLI (installed) | An MIT-licensed reverse-engineering toolkit: CLI and MCP server with `analyze`, `capture-browser-scenario`, `analyze-web-bundle`, evidence bundles and a reconstruction obligation ledger | Used as the **method** for extracting feature evidence (see §2.1); also a design reference for "evidence bundle" concepts |
| Our own repo (66 tools, 20 modules) | Current capability baseline | Gap matrix in §3 |

Licence facts: JustHireMe is **AGPL-3.0-only**; REA is **MIT**; our repo is
**MIT**. See §16.1 for the clean-room rule this forces.

### 2.1 How REA was used, and its limits

REA is a reverse-engineering workbench, not a job tool. Its value here was the
analysis method: capture a surface, produce an **evidence bundle** (what was
observed, where, and what could not be observed), and derive requirements only
from evidence.

Applied to JustHireMe:

1. `analyze` and `analyze-web-bundle` were the intended entry points for the
   packaged desktop app.
2. In practice the installed source tree plus the published `FEATURE_TEST_MATRIX`
   is stronger evidence than binary analysis: it names every feature, the test
   that proves it, and the module that owns it.
3. Decision: use source + live-site promises as primary evidence; use REA as the
   **evidence-bundle discipline** we adopt internally (`§10.6 gate_events`,
   `§11.6 evidence bundles`), not as a binary-analysis step.

The Windows installer `JustHireMe_1.7.0_x64-setup.exe` was downloaded for
reference and checksum verification only. It is **not installed** and will not
be, because the source tree already documents the feature set and installing a
111 MB Tauri app plus its ~380 MB runtime pack would consume the machine's
remaining memory for no additional evidence.

---

## 3. Capability gap matrix

Verdicts: **EXISTS** (already good, leave alone), **EXTEND** (we have it, grow
it), **BUILD** (new), **REJECT** (deliberately not doing it).

| # | Capability | JustHireMe evidence | Our state | Verdict |
|---|---|---|---|---|
| 1 | Résumé PDF/DOCX/TXT/MD text extraction | Feature 1, `test_ingestor_documents` | `import_resume_file`, `writing/jaw_writing/import_cv.py` | EXTEND |
| 2 | Deterministic parse of non-tech CV | Feature 1, `test_field_location_agnostic` | Product-only title vocabulary | BUILD |
| 3 | JSON Resume import | Feature 1 | none | BUILD |
| 4 | LinkedIn export zip | Feature 1 | none | BUILD |
| 5 | GitHub profile ingest | `/ingest/github` | none | BUILD |
| 6 | Portfolio crawl with SSRF guard | `/ingest/portfolio`, `test_url_guard` | none | BUILD |
| 7 | Import report (pulled / skipped / capped) | README | partial (counts only) | EXTEND |
| 8 | Location auto-detection from CV | README | manual profile field | BUILD |
| 9 | Profile graph (Kuzu) | Feature 6 | none | **ADAPT**: SQLite adjacency + FTS5 instead (§10.1) |
| 10 | Vector store (LanceDB) | Feature 3 | none | **ADAPT**: SQLite BLOB + cosine, optional model (§10.2) |
| 11 | Keyless sources on by default | Feature 2 | six feeds always on | EXISTS |
| 12 | ATS: Greenhouse/Lever/Ashby/Workable/SmartRecruiters/Recruitee/Personio | Feature 2 | Greenhouse, Ashby, Recruitee | EXTEND |
| 13 | Workday | site copy | none | REJECT in P0 (fragile, per-employer tenant) |
| 14 | Hacker News / Reddit / GitHub lanes | Feature 2 | none | BUILD |
| 15 | Canonical URL dedup | Feature 2 | dedupe on canonical URL + location | EXISTS |
| 16 | Closed-role removal | site copy | none | BUILD |
| 17 | Quality gate before save | Feature 2 | title gate, blacklist, eligibility | EXTEND |
| 18 | Machine-readable reason codes | Feature 2 | free-text `fit_reason` | BUILD |
| 19 | Per-source quality calibration | `docs/source-adapters.md` | health log only | BUILD |
| 20 | Deterministic weighted fit | Feature 3 | `scoring/fit.py` components + caps | EXISTS |
| 21 | Semantic similarity | Feature 3 (MiniLM ONNX) | none | BUILD (optional, §10.2) |
| 22 | GraphRAG proof in the score | README | evidence map per packet | EXTEND |
| 23 | Feedback learning | Feature 3 | `self_improve_calibrate` (insufficient data) | EXTEND |
| 24 | Explainable criteria breakdown | Feature 3 | breakdown exists, not surfaced in UI | EXTEND |
| 25 | Résumé PDF generation | Feature 4 | master file unchanged (PDF-only) | BUILD |
| 26 | Full CV variant | Feature 4 | none | BUILD |
| 27 | Cover letter | Feature 4 | `jaw_writing/cover_letter.py` | EXISTS |
| 28 | Cold email | Feature 4 | none | BUILD |
| 29 | LinkedIn note | Feature 4 | none | BUILD |
| 30 | Founder 3-line message | Feature 4 | none (`draft_exec_outreach` is close) | EXTEND |
| 31 | X / DM draft | website | none | BUILD |
| 32 | Keyword coverage report | Feature 4 | `keyword_coverage_percent` only | EXTEND |
| 33 | Artifact versioning | Feature 4 | packet versions implicit | BUILD |
| 34 | No silent degradation on LLM failure | Feature 4 | master-file honesty | EXISTS (extend) |
| 35 | Lead lifecycle + transitions | Feature 5 | job status + workflow_stage | EXISTS |
| 36 | Live UI updates (WebSocket) | Feature 5 | server-rendered pages | BUILD (SSE) |
| 37 | Apply view + scheme guard | Feature 5 | `save_external_apply_link`, guards | EXISTS |
| 38 | Dashboard KPIs | Feature 6 | counts only | BUILD |
| 39 | Activity stream per source/agent | Feature 6 | `show_events`, health jsonl | EXTEND |
| 40 | Graph/knowledge view | Feature 6 | none | BUILD |
| 41 | Settings: location, remote, templates | Feature 6 | settings page | EXTEND |
| 42 | Light/dark/system + density | Feature 6 | density + theme presets | EXISTS |
| 43 | Onboarding wizard | Feature 6 | none | BUILD |
| 44 | Diagnostics | Feature 6 | logs only | BUILD |
| 45 | Auto-update | Feature 6 | manual restart | REJECT for 1.0 |
| 46 | Provider allowlist + per-step routing | Connectors | provider tiers, no routing | BUILD |
| 47 | Keyless LLM (Ollama / CLI) | Connectors | none (zero-budget rule) | BUILD (optional) |
| 48 | MCP server + agent skill | Feature 7 | 66 tools + `jhm-tailor-packet` skill | EXISTS |
| 49 | Browser automation / auto-apply | Feature 7 (experimental) | runner + manual gate | EXISTS (keep OFF default) |
| 50 | SSRF / scheme / WS auth guards | Cross-cutting | token gate, ACL, URL guards | EXTEND |
| 51 | Installer / sidecar packaging | Cross-cutting | PowerShell launchers | BUILD (P4) |
| 52 | Help chat | `HelpChat.tsx` | none | REJECT (offline help index instead) |

Result: **18 BUILD, 14 EXTEND, 11 EXISTS, 4 REJECT, 3 ADAPT** across 52 rows.

---

## 4. Product principles (ours, not theirs)

1. **Proof before prose.** No score, shortlist or sentence ships without a link
   to the observation that produced it.
2. **One file, one machine.** `jaw.db` remains the whole brain. No graph server,
   no vector service, no cloud account.
3. **Gates, not toggles.** Safety is expressed as hard state transitions with
   recorded reasons, not preference switches.
4. **Honest degradation ladder.** Every optional component declares what happens
   when it is missing, and the UI shows which rung you are on.
5. **Agent-native, human-decided.** Agents do the labour; approval stays human.
6. **Boring technology.** Standard library first; new dependency = written
   justification, licence check, size budget.

---

## 5. Personas and jobs to be done

| Persona | Job | Success looks like |
|---|---|---|
| The candidate (you) | Decide which 5 of 100 roles deserve a packet this week | One screen, 3 signals per row, approve in under 2 minutes |
| The reviewer (also you) | Trust a packet without rereading the CV | Evidence drawer shows the exact proof per requirement |
| The operator | Know the machine is hunting, backing up, and not silently broken | Cadence panel + diagnostics with last success per board |
| The agent | Execute without inventing facts | Typed tools with refusal messages that state the missing input |

---

## 6. Information architecture

Seven surfaces. Each has one job, one primary action, and one empty state that
teaches the next step.

| # | Surface | Job | Primary action |
|---|---|---|---|
| 1 | **Today** (dashboard) | What needs me now | Approve / open the top row |
| 2 | **Ledger** (review table) | Triage every role on 3 axes | Approve, skip, promote, filter-explain |
| 3 | **Packet** (interlock) | Build and prove one application | Generate, review checklist, approve packet |
| 4 | **Pipeline** (tracker) | Know where each application stands | Update outcome, add receipt |
| 5 | **Profile** (evidence) | Own the source of truth | Ingest, edit a claim, inspect the graph |
| 6 | **Cadence** (schedule + activity) | Trust the machine | Run a slot now, pause a lane |
| 7 | **Settings** (wiring) | Configure without foot-guns | Set routes, seeds, thresholds |

A persistent **command palette** (`Ctrl+K`) exposes any MCP tool by name. This
replaces deep menus and is the keyboard-first spine of the app.

---

## 7. UX system: "Ledger" design language

Deliberately not the competitor's warm cream, rounded-card, sidebar-and-KPI
dashboard. Ours is a **working ledger**: cool paper, ink type, hairline rules,
tabular numbers, square corners, one accent used only for state.

### 7.1 Differentiation matrix

| Dimension | JustHireMe | Just Hire Me 1.0 |
|---|---|---|
| Ground | Warm cream `#F4F3EE` | Cool paper `#F7F8FA`, ink `#12161C` |
| Shape | Rounded 12-16 px cards | Square 2 px corners, hairline 1 px rules |
| Density | Card grid, generous whitespace | Dense table, 32/40 px rows, two densities |
| Colour | Multi-hue accents | One accent (emerald `#0F7B5A`) + 3 semantic inks |
| Navigation | Left sidebar + top tabs | Left rail with per-surface counters + ⌘K palette |
| Score display | Numeric + chips | **Three-glyph signal strip** (fit / gate / freshness) |
| Primary object | Card | **Row with evidence drawer** |
| Motion | Page-level transitions | State-change only, 120 ms, no page animation |
| Type | Sans throughout | Sans for UI, **tabular mono for all numbers and dates** |

### 7.2 Tokens

```css
--paper:#F7F8FA; --panel:#FFFFFF; --rule:#DCE1E7; --ink:#12161C;
--ink-2:#4A5563; --ink-3:#7C8896;
--accent:#0F7B5A; --accent-weak:#E6F2ED;
--warn:#8A5A00; --danger:#A3231F; --info:#1F4E79;
--r:2px; --space:4px; --row:32px; --row-comfy:40px;
--font-ui:ui-sans-serif,"Segoe UI",system-ui; 
--font-num:ui-monospace,"Cascadia Mono",Consolas,monospace;
```

Rules: 4 px spacing rhythm; 12/13/15/20 px type scale; numbers always tabular;
contrast ≥ 4.5:1; focus ring 2 px `--accent` with 2 px offset; no gradients, no
shadows except one 1 px inset rule; dark theme derived from the same tokens
(`--paper:#0E1216`, `--panel:#151A20`, `--rule:#26303A`).

### 7.3 Signature components

1. **Signal strip**: three glyphs per row, each with a text fallback and a
   tooltip: `fit 82` / `gate pass` / `fresh 1d`. Colour is never the only cue.
2. **Evidence drawer**: right-side 420 px panel; each claim shows quote, source,
   date, and a copy button. Empty state says exactly which input is missing.
3. **Interlock rail**: vertical chain of gates (Approved → Packet → Checklist →
   Receipt → Sent) with a lock glyph on unmet gates; clicking a locked gate
   explains the one thing blocking it.
4. **Cadence ledger**: the day's slots as a table with last run, next run,
   duration, outcome, and a "run now" that is clearly labelled as manual.
5. **Command palette**: fuzzy tool search, showing each tool's safety class
   (read-only / writes / user-only) before it runs.

### 7.4 Accessibility

Keyboard reachable in every surface; visible focus; `aria-live="polite"` for run
results; no time-limited interactions; phonetic-free icon labels; 200% zoom
without horizontal scroll on the ledger.

---

## 8. Functional requirements

Each requirement has an ID, a plain-English statement, acceptance criteria, and
the module it lands in.

### FR-1 Profile ingestion (multi-format)

Ingest from PDF, DOCX, TXT, MD, JSON Resume, LinkedIn export zip, GitHub handle,
portfolio URL, or manual text.

Acceptance:
1. Re-ingesting the same source updates rather than duplicates (dedup key =
   source + normalised content hash).
2. Import report lists counts per section: work, projects, skills, education,
   certifications, and a `skipped[]` array with reasons.
3. A portfolio crawl refuses private hosts, non-http schemes and IP literals
   (SSRF guard) and records the refusal as an event.
4. No field is invented: missing values stay `null` and the UI shows "not
   stated".
5. Every ingested item gets a stable id usable as evidence.

Module: `writing/jaw_writing/import_cv.py`, new `profile/ingest.py`,
`state` tables in §10.1.

### FR-2 Evidence ledger

Every claim in the profile becomes a node; every job requirement becomes a
claim; edges carry a relation and a confidence.

Acceptance:
1. `ledger_upsert_claim` is idempotent on (kind, normalised text, source_id).
2. FTS5 search returns matches in under 50 ms for 10k claims.
3. A fit explanation cites at least 2 supporting claims and 1 gap when one
   exists; when fewer than 2 exist it says "insufficient evidence" instead of
   padding.
4. Deleting a profile source removes its claims and edges in one transaction.

### FR-3 Discovery catalogue expansion

Add keyless lanes: Lever, Workable, SmartRecruiters, Personio, Hacker News
"Who is hiring", Reddit hiring threads, GitHub job repos.

Acceptance:
1. Each new adapter implements the existing normalised row contract and has a
   recorded fixture test plus a live smoke test that is skipped when offline.
2. Canonical dedupe collapses the same role across ≥2 sources into one row whose
   `location` lists every city.
3. A role that disappears from its source for two consecutive sweeps is marked
   `closed_at` and leaves the board without changing approval state.
4. Attribution terms per source are documented and shown in the activity stream.

### FR-4 Quality gate with reason codes

Pre-save gate: missing URL, thin posting (< 120 words of description), stale
(> 30 days true first-published), seniority mismatch for the configured track,
unpaid/commission, spam markers, country-restricted, duplicate.

Acceptance:
1. Every rejection writes one `gate_events` row: `rule`, `evidence`, `source`,
   `job_id_or_null`, `at`.
2. `gate_explain(job_id)` returns `{shown: bool, rules: [...], human: "..."}`.
3. Dashboard shows rejection counts per rule for the last 7 days.
4. Gate thresholds are settings, not code constants, and are always visible next
   to the number they change.

### FR-5 Explainable fit v2

Keep the deterministic weighted fit, add the semantic component as optional and
a three-part explanation.

Acceptance:
1. `fit_breakdown` returns each component with weight, cap, points, and reason
   (already true in `scoring/fit.py`; now surfaced in UI).
2. Explanation trio per role: **why this role**, **why now**, **what is
   missing**, each with evidence ids.
3. Semantic component is labelled `offline-hash` or `model:<name>` so the user
   knows which rung of the ladder produced it.
4. Score changes are versioned (`fit_model_version`) so historical scores stay
   interpretable.

### FR-6 Artifact suite

Six artifacts per packet: tailored résumé PDF, full CV PDF, cover letter PDF,
cold email, LinkedIn note, founder three-liner; plus X DM as a seventh when the
contact is on X.

Acceptance:
1. Each artifact has `kind`, `version`, `content_sha256`, `created_at`,
   `model_or_rules`, and `input_claims[]`.
2. Keyword coverage report per artifact: matched / missing / injected-into
   (section + line).
3. When the master is PDF-only, résumé tailoring produces a **companion
   tailoring sheet** naming each injected keyword and where it went; the PDF
   itself is never silently rewritten.
4. A generation failure never marks a packet ready; it records
   `generation_error` with transient/permanent classification.
5. All artifacts pass a banned-phrase and removed-content check before approval.

### FR-7 Packet interlock

Extend the 16-item checklist with the artifact suite and evidence requirements;
nothing is added that weakens a safety check.

Acceptance:
1. Checklist items are individually inspectable and each shows pass/fail plus
   the evidence it used.
2. A packet cannot move to approved while any blocking item fails.
3. The interlock rail shows the single next blocking item, not a wall of red.

### FR-8 Pipeline board and tracker

Acceptance:
1. Statuses: `discovered → filtered | manual_browse → awaiting_approval →
   approved → packet_ready → packet_approved → sending → applied | blocked →
   interview | offer | rejected | withdrawn`.
2. Every transition appends to an immutable event log with actor (`user` or
   `agent`) and reason.
3. Tracker rows show next follow-up date and the last evidence attached.
4. Live updates via Server-Sent Events; no polling loop, no ghost rows.

### FR-9 Cadence and scheduler surface

Acceptance:
1. Cadence ledger shows the five hunt slots, four pipeline slots, digest and
   self-improve, each with last/next/outcome/duration.
2. Missed-slot detection uses the schedule, not a fixed hours constant (already
   fixed in `ops/hunt-gap-check.py` this week).
3. "Run now" is explicit, logged as user-initiated, and cannot enable
   auto-approval.
4. A lane can be paused for N hours without editing cron strings.

### FR-10 Notifications and digest

Acceptance:
1. One message per submission, never batched.
2. Alerts are marked sent only after delivery is recorded.
3. Digest states what changed since the previous digest, and refuses to repeat a
   stale summary (timestamped read).

### FR-11 Diagnostics

Acceptance:
1. Per source: last attempt, last success, error class, consecutive failures,
   rate-limit state.
2. Per component: DB size, WAL size, backup age, token configured yes/no (never
   the value), master file status.
3. One "repair" action per row, each idempotent and logged.

### FR-12 Settings and provider routing

Acceptance:
1. Per-step routes: `ingest`, `score`, `write`, `review`, each `provider` or
   `rules-only`.
2. Zero-provider configuration is a valid, first-class state with an explicit
   banner: "Rules only. Writing is deterministic."
3. Secrets never render; the UI shows `configured` / `not configured` only.
4. Provider capability table lists side effects and cost class per provider.

### FR-13 Onboarding

Acceptance:
1. Six steps: import profile → confirm targets → verify employer seeds → set
   cadence → dry-run one hunt → review the first row.
2. Dry run saves nothing; it reports what it would have saved.
3. Onboarding creates no fabricated data and can be replayed safely.

### FR-14 Agent surface

Acceptance:
1. New tools documented in `ACTION-API.md` with safety class and plain-English
   purpose.
2. User-only tools keep the token + `user_initiated` gate.
3. The `jhm-tailor-packet` skill gains the artifact suite and the ledger
   workflow, still refusing to invent facts.

### FR-15 Packaging (P4, optional)

A single Windows installer (or signed portable zip) plus a "JHM Doctor" command
that verifies Python, ports, ACLs, tasks and DB integrity. Auto-update is out of
scope for 1.0.

---

## 9. States and empty states

Every surface must define: empty, loading, partial, error, and success. Empty is
never a blank panel; it names the next action and the reason the surface is
empty. Errors always name the cause and the fix, never "something went wrong".

---

## 10. Data model (additive, idempotent migrations)

All tables live in `jaw.db`. Migrations are `CREATE TABLE IF NOT EXISTS` plus a
`meta.schema_version` step counter; no destructive change in 1.0.

### 10.1 Evidence

```sql
profile_source(id, kind, uri, sha256, imported_at, report_json)
claim(id, kind, text_norm, text_raw, source_id, section, confidence, created_at)
claim_edge(id, from_claim, to_claim, relation, confidence, created_at)
claim_fts(text_norm)                      -- FTS5 virtual table
requirement(id, job_id, text_norm, kind, must_have)
requirement_evidence(requirement_id, claim_id, strength, note)
```

No graph server: adjacency via `claim_edge`, traversal two hops deep in SQL.

### 10.2 Optional vectors

```sql
embedding(claim_id, model, dim, vec BLOB, vec_sha256, created_at)
```
Cosine in Python. Default model is a deterministic hashing projection
(`offline-hash`, 256 dims, no download). A local ONNX model is opt-in and
reported by name when present.

### 10.3 Artifacts

```sql
artifact(id, packet_id, kind, version, content, content_sha256,
         created_at, model_or_rules, input_claim_ids JSON, coverage_json)
```

### 10.4 Gate and health

```sql
gate_event(id, job_id, rule, evidence, source, at)
source_health(source, last_attempt, last_success, error_class,
              consecutive_failures, rate_limited_until)
closed_role(job_id, first_seen_missing_at, closed_at, confirmed_by)
```

### 10.5 Cadence and routing

```sql
cadence_slot(name, kind, expression, tz, last_run_at, last_outcome,
             next_due_at, paused_until)
provider_route(step, provider, fallback, updated_at)
onboarding_step(step, completed_at, payload_json)
```

### 10.6 Evidence bundles (REA discipline)

Every automated run writes one bundle row: inputs, parameters, observations,
outputs, limitations. Django-free: `run_bundle(id, kind, started_at,
finished_at, inputs_json, outputs_json, limitations)`.

---

## 11. Tool contract additions (14 new, 4 extended)

| Tool | Class | Purpose | Refuses when |
|---|---|---|---|
| `ingest_profile_source` | user-only | Ingest github / portfolio / linkedin_zip / json_resume / file | URI private or non-http; file unreadable |
| `get_ingest_report` | read | Report for a source import | source missing |
| `ledger_upsert_claim` | write | Add or merge a claim | empty text; unknown source |
| `ledger_link` | write | Edge between claims | unknown claim; self-link |
| `ledger_query` | read | FTS + one-hop expansion | empty query |
| `ledger_explain_role` | read | Why this role / why now / what's missing | job not found |
| `generate_artifact` | write | One artifact of a given kind | packet not approved; missing inputs |
| `list_artifacts` / `get_artifact` | read | Versions and bodies | unknown packet |
| `keyword_coverage` | read | Matched / missing / injected-into | no artifact |
| `gate_explain` | read | Shown or filtered, with rule evidence | job not found |
| `source_diagnostics` | read | Per-source health + repair hints | source unknown |
| `cadence_status` / `run_slot_now` | read / user-only | Slot ledger; manual run | slot unknown; already running |
| `get_provider_routes` / `set_provider_routes` | read / user-only | Per-step routing | provider not allowlisted |
| `onboarding_state` / `complete_onboarding_step` | read / user-only | Wizard state | step unknown |

Extended: `evaluate_lead_quality` (+reason codes), `score_job_fit` (+explanation
trio, +model version), `get_workflow_state` (+interlock summary, +cadence),
`list_jobs` (+signal strip fields). Total after 1.0: **80 tools**.

---

## 12. Non-functional requirements

| Area | Requirement |
|---|---|
| Board latency | p95 < 200 ms for 200 roles on this machine |
| Sweep budget | One sweep < 90 s wall clock with 14 boards; per-board timeout 15 s |
| Memory | No new resident process by default; optional worker capped at 150 MB |
| Disk | New tables < 20 MB for 5k roles and 10k claims |
| Offline | Every read surface works offline; writes queue and say so |
| Privacy | No telemetry, no external call without an explicit source URL in code |
| Secrets | Never rendered, never logged, never in prompts; `jaw.env` ACL holds |
| Auth | Local board token gate stays; all user-only tools gated |
| Licences | MIT-only dependency set; AGPL sources are read-only references |

---

## 13. Safety invariants (unchangeable)

1. No role is approved by an agent. (`approve_all_roles` stays user-only.)
2. Automatic applications default OFF and only a user can enable it, with an
   explicit confirm.
3. The 16-item checklist cannot be reduced; only extended.
4. Never apply inside LinkedIn; never solve a CAPTCHA; never upload anything but
   the exact packet file.
5. Every fit score, filter decision and packet carries its evidence.
6. A failed component degrades honestly and says which rung it fell to.

---

## 14. Testing and acceptance gates

1. Unit tests per new module; target ≥ 90% line coverage on `profile/`,
   `ledger/`, `writing/artifacts/`.
2. Integration: ingest → claim → requirement → fit → artifact → checklist →
   packet approval, one end-to-end test with fixtures only.
3. Conformance suite extended: new tools must appear in `ACTION-API.md` and the
   conformance run (`20 passed` baseline must not drop).
4. UI tests: every surface has empty / loading / error / success snapshots.
5. No suite may regress: baseline after P0 is `mcp-server 68`,
   `jaw_platform 21`, `providers 166`, `discovery 61`, `pipeline 139`,
   `scoring 85`, `state 40`, `writing 76`, `self_improve 9`, `ui 25`, `root 6`,
   `conformance 20/0/2`. The former `writing` PDF-text-layer failure was a
   34-word fixture under the 40-word ATS threshold; the fixture now carries a
   real summary line and the suite is green.
6. Every PR runs `typecheck → tests → conformance` before review.

---

## 15. Phasing and estimates

Estimates are working days at this machine's constraints, not calendar promises.

| Phase | Scope | FRs | Days |
|---|---|---|---|
| P0 ,  Honesty and surface | Gate reason codes + `gate_explain`; diagnostics basics; cadence status; board signal strip; fix known failure | FR-4, FR-9, FR-11 (basic) | 2 |
| P1 ,  Proof spine | Evidence tables, ingestion of file/JSON/manual, ledger query, explanation trio, profile surface | FR-1 (file/JSON/manual), FR-2, FR-5 | 4 |
| P2 ,  Artifact suite | Four sendable artifacts (résumé, cover letter, cold email, LinkedIn note), versions, keyword coverage, tailoring sheet, checklist extension | FR-6, FR-7 | 5 |
| P3 ,  Reach | Lever/Workable/SmartRecruiters, closed-role detection, GitHub/portfolio/LinkedIn ingest with SSRF guard, onboarding, long-form CV and founder three-liner | FR-1 (rest), FR-3, FR-13 | 6 |
| P4 ,  Instrument | Dashboard KPIs, activity stream, graph view, SSE live updates, provider routing, launcher pair + doctor | FR-8, FR-10, FR-12, FR-14, FR-15 | 5 |
| **Total** | | | **22** |

Sequencing rule: later phases may not start while an earlier phase's tests are
red. P0 lands first because it makes every later number trustworthy.

---

## 16. Risks and mitigations

### 16.1 Licence contamination (highest)

JustHireMe is AGPL-3.0. Copying its code, CSS, strings, or assets would force our
repo to AGPL and would be visible in a diff.

Mitigation: clean-room rule. Only this PRD's behaviour descriptions are inputs to
implementation. No file from that clone is opened while writing our code except
to confirm a behaviour, and never with an editor buffer copy. No identical file
names, function names, class names, CSS class names or copy. A differentiation
review (§7.1) runs before P4 UI work ships.

### 16.2 Scope explosion

52 capability rows, 22 days. Mitigation: phase gates, and P2 is the only phase
that must be complete before the product is useful.

### 16.3 Semantic matching without a model

A 90 MB ONNX model plus tokenizer on a machine with ~700 MB free memory is a
real risk. Mitigation: hashing projection default; ONNX opt-in with a memory
probe and a visible `model:` label; never block the pipeline on it.

### 16.4 PDF-only master

In-file résumé tailoring is impossible without a DOCX twin. Mitigation: the
tailoring sheet (§FR-6.3) is honest and useful; the app asks once for a DOCX and
remembers "declined".

### 16.5 UI differentiation drift

Incremental UI work tends to converge on whatever was studied. Mitigation: the
§7.1 matrix is a checklist in the P4 review; screenshot comparison against the
competitor is allowed, side-by-side visual matching is not.

### 16.6 Machine limits

Free RAM is tight. Mitigation: no resident services, bounded concurrency, one
sweep at a time, and an explicit refusal message when a second heavy job is
requested.

---

## 17. Metrics

Leading: roles discovered per day by source, gate rejection rate per rule,
time-to-decision on the board, artifacts generated per approved role,
checklist first-pass rate.

Lagging: application-to-response rate, interviews per 100 applications, duplicate
applications (target 0), claims cited per packet (target ≥ 2 per requirement).

Instrumentation is local only: rows in `gate_event` and `run_bundle`. No
telemetry leaves the machine.

---

## 18. Non-goals for 1.0

1. Cloud sync or multi-user accounts.
2. Hosted job catalogue or public job board.
3. Auto-update and code signing.
4. LinkedIn in-app application.
5. Workday support.
6. Help chat with a hosted model.
7. Any feature that auto-approves or auto-submits without a human decision.

---

## 19. Decisions (answered by the user, 2026-12-14)

These were open questions; they are now locked scope. Each answer names the
trade-off accepted, so a later change is a documented decision, not drift.

1. **Résumé generation: a real generated PDF.** P2 renders a new tailored
   résumé from the master's own text plus add-only insertions. The diff proof
   (added lines, reworded lines, removed lines) is shown before save, and
   nothing is removed from the master. Accepted limit: the master is PDF-only,
   so new text is bounded by what the PDF text layer carries; a supplied DOCX
   twin later raises that ceiling without changing the contract.
2. **Artifact set: the four that get sent.** Résumé, cover letter, cold email,
   LinkedIn note. The long-form CV and the founder three-liner are deferred to
   P3 and reuse the same schema, so no rework.
3. **Semantic matching: rules-only.** Keyword, phrase and evidence rules with
   stored reasons. No ONNX model on this machine (about 690 MB free of 8 GB).
   The `model_version` field on `score_job_fit` stays, so an embedding lane can
   be added later without a schema change.
4. **P3 sources: Lever, Workable, SmartRecruiters.** Three keyless ATS APIs.
   Personio, HN, Reddit and GitHub are out of 1.0 scope and become manual-browse
   territory if they ever come back.
5. **Board UI: one-pass Ledger rewrite.** The current pages are replaced, not
   duplicated. The 25 UI tests plus visual snapshots are the guardrail; there is
   no second visual language left running.
6. **Packaging: the PowerShell launcher pair only.** No installer, no updater,
   no signing in 1.0. P4 keeps the doctor command and drops the installer row.

---

## 20. Deliverable index

1. This PRD: `%USERPROFILE%\Desktop\PRD-2026-12-14-proof-first-upgrade.md`
   (moved out of the repo on 2026-12-14; the repo copy is gone by design).
2. Implementation report:
   `%USERPROFILE%\Desktop\PRD-IMPLEMENTATION-REPORT-2026-12-14.md`
3. Evidence: two read-only clones under `%TEMP%\opencode\`, REA CLI installed,
   installer downloaded and checksum-verified.
4. Built so far: P0 only (`gate_explain`, `cadence_status`,
   `source_diagnostics`, signal strip, 69 tools, green suites).
