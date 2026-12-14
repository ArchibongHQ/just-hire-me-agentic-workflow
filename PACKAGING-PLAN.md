# Packaging Plan

One page. What is ready, what still needs building, what waits on approval.

## Ready now

- This package: README, agent setup script (SETUP-FOR-AGENTS.md), agent
  manual, action API contract, Muse setup guide, per-agent setup guide,
  rulebook, MIT licence, and the six components below.
- The reference board proves the design daily on real jobs:
  hunts, rings, approval gate, add-only tailoring, checklist,
  eligibility gate, answer bank, salary benchmark, referral lane,
  batched sending, watchdog, tracker, digest.
- The design is user-agnostic. No personal data ships in this package.
  The scrub check results are reported with the package.
- Another Muse user can create their own Space from this spec today,
  following SETUP-MUSE.md, with their own Gmail, resume, and lists.
- Any agent that can call tools can be pointed at ACTION-API.md
  and AGENT-MANUAL.md today, with reduced function where a
  capability is missing, as SETUP-AGENTS.md states.

## The six build items: status

All six now have code or scripts in this package. "Built" means present
in the tree with its own README or tests. It does not mean proven on a
live account; the honest gaps are named per item.

1. **Space export/import, bundle built; Space move still impossible.**
   `export/` ships a secret-free JSON bundle (settings, benchmark,
   whitelist/blacklist, jobs, packets, referrals, tracker), export and
   import tools, a template bundle, and a round-trip test.
   A Muse Space itself still does not move between users: the receiving
   side recreates it from SETUP-MUSE.md and imports the bundle.
   One-click install still needs a platform export/import path or a
   published template.
2. **Standalone MCP server, built.** `mcp-server/` (Python standard
   library, stdio + Streamable HTTP) exposes the ACTION-API tools.
   User-only tools need `user_token` plus `user_initiated=true`;
   automated approval is refused in code, not by prompt.
3. **Portable state store, built.** `state/` (`jaw_state`) holds jobs,
   packets, profile settings, referrals, events, cursors, and the salary
   benchmark, with `seed_defaults` and JSON export/import.
4. **Browser submission runner, built, unproven on a real application.**
   `runner/` (Playwright) fills external apply pages and uploads files.
   Automated sends are promised only after one real application succeeds
   end to end under a user's approval. Until then: prepared packets,
   manual sends, stated plainly.
5. **Email lane outside Gmail, built for IMAP.** `email/` scans alerts
   and checks confirmations over IMAP, configured by environment
   variables the user sets through a secure path. Connected-mailbox
   setups (Gmail in Muse) keep working as before.
6. **Install tests per agent family, harness built; family runs pending.**
   `conformance/` ships a mock MCP client harness (full safety script,
   fictional data) and one install-test script per family in
   `conformance/per-agent/`. Every family is UNTESTED until a human with
   an account runs its script and records the result. See the status
   table in SETUP-AGENTS.md.

7. **Local web UI, built.** `ui/` (Python standard library) serves the
   board on the user's machine: Review, Pipeline, Referrals, Tracker,
   Settings, mirroring the reference Space. Changes need the user
   token; automation without it is refused and logged. Tests include
   a non-PM role end to end. Screenshots in `docs/screenshots/` use
   fictional demo data.
8. **Role- and location-agnostic defaults.** The whitelist seed and
   salary table ship as labelled examples; setup asks the user's role
   family and region and replaces them. Eligibility tags are generic
   (home country, region) with legacy aliases kept for old databases.
   Regional boards are optional source examples any region can swap.

9. **Feature-import packages, built (v0.3.0).** Five packages land
   the importable feature set, each with its own README and tests:
   `scoring/` (quality gate, ghost risk, true-age freshness,
   explainable fit, pay screen, canonical opportunity model),
   `writing/` (style checker, humanizer, packet checks, rendering
   with parse test), `discovery/` (ATS/feed/community/alert
   adapters, source registry, health, scheduler), `pipeline/`
   (guarded auto-apply consent, preflight, audit, follow-up drafts,
   funnel metrics, tracker), and `jaw_platform/` (six extra
   read-only MCP tools wired into the server (35 tools total then; 42 at v0.4.0),
   LLM adapters with no bundled keys, hard cost cap, digest,
   dashboard data, evals, launcher). Playbooks live in
   `docs/playbooks/`. Honest limits stay: adapters are
   fixture-tested offline, `ats_fetch` makes no network call unless
   the user enables it, auto-apply is opt-in only with approve-each
   the default, and no detector or ATS-score outcome is promised.

10. **Provider lane, built (v0.4.0).** `providers/` lands the
    aggregator lane: one interface per capability (jobs, salary,
    people, posts), adapters for keyless free feeds, Hirebase
    direct (jobs + salary), Firecrawl/Alexandria, Hunter, Apollo,
    Apify HarvestAPI posts, web search/scrape posts, and the
    self-built salary corpus; Top 10 strong fits and Best-Paying
    tables; percentile benchmark compared with floor-target-stretch;
    exec finder with ownership confidence and do-not-contact hard
    block; verified-email waterfall; 90-day post research;
    quote-tied outreach drafts (drafts only); capability probe with
    generalised connect links; budget guard (paid caps default
    zero); and the pivot rule, spend never stalls the hunt, a
    paid/quota-exhausted/unconnected tier pivots to the next
    free/default adapter and the result names what served and what
    was skipped. Seven read-only MCP provider tools (46 tools
    total at v0.4.6) and the UI Providers tab wire it to the board. Honest
    limits: vendor headline counts are labelled vendor claims;
    Alexandria catalogue search is free but provider calls bill
    credits (Hirebase jobs 2/job, benchmark 168/report via
    Firecrawl vs direct free 1,000 jobs + 5 benchmarks/mo; Hunter
    free 50/mo; keyless feeds free); Firecrawl rates/probe verified
    live 2026-12-11, direct provider accounts fixture-tested and
    untested live until a user connects one.

Plus the front door: SETUP-FOR-AGENTS.md. A user gives the repo to their
personal agent, Claude, Codex or any coding agent, and the agent sets
the workflow up end to end, pausing to ask for the CV, email access,
profile, lists, benchmark, hunt times, and approval mode.

## Writing gate (v0.4.1)

- U+2014 banned, use and mention, across repo files and generated
  output. Humanizer plus unslop run in code on every packet,
  outreach draft, follow-up, digest, and submission text
  (writing_gate.py). Gate test: tests/test_writing_gate.py.

## Throughput and checklist precision (v0.4.2)

- Passes take at least 15 items, run at most 5 workers in parallel,
  and repeat every 10 minutes in working hours (submission offset
  5 minutes). Per-item claims stop double processing. Resumable
  cursors persist between passes. A timeout leaves items queued,
  never failed. Scheduler defaults: pipeline/throughput.py.
- Checklist checkers are precise: normalised contact match, LinkedIn
  apply URLs route to an external-link hunt instead of a permanent
  packet fail, anti-sameness ignores shared greetings, the writing
  item judges the cover letter, and the nothing-removed proof uses
  normalised comparison. Real fails route to re-tailor or reword,
  then a fresh checklist run. Nothing is waived. Legacy packets with
  the banned dash are cleaned and rechecked before any send.
- Pipeline page shows queue ages, items per hour, oldest age, and
  ETA to drain. Safety caps unchanged: 5 applications per hour per
  site, no duplicate apply, CAPTCHA stop, LinkedIn hunt-only,
  approval by the user only, 16-item checklist, add-only resume.

## Tracker detail columns (v0.4.3)

- The tracker matches a detailed human tracker: position, company,
  industry, role, location, dates posted and applied, connections,
  cover letter (yes/no/website/no option/unknown), resume upload,
  variant, and form (yes/no/Indeed/unknown), salary range, notes,
  status pill (rejection/sent/phone call/pending/interview/offer),
  latest word with date, contact 1, SHADE, priority, and flag, plus
  fit, ring, ATS score, eligibility, source, and follow-up.
- State migration v3 adds the human-detail columns to jobs and
  backfills empty fields from packets and referrals. Existing
  databases migrate in place. Contact email is verified or
  user-entered only, never guessed. SHADE is user-written.
- Board tracker shows every column in one scrollable table, edits
  every human field, and exports every column to CSV and JSON.
  updatetrackerrow accepts the new fields. Checklist stays at 16,
  approval stays with the user, LinkedIn stays hunt-only.

## CV add-only hardening (v0.4.5)

- Sequenced after the v0.4.4 cover-letter branch; based on it while
  it is unmerged, so this branch carries both.
- `resume_removed` and the packet proof: 98 percent content-token
  survival per master line, numbers/metrics/contact tokens exact,
  headings and short lines verbatim-normalised with no length
  exemption. A renamed heading or a cut line fails checklist item 3;
  the diff proof lists removals exactly.
- Rendering from the master structure: headings verbatim, section
  order preserved. Unpreservable master formats (PDF, DOCX) fall
  back labelled, never silently plain. Page check against the
  master page count (default 2): over-length warns in the diff
  proof, never cut. Plain tiny regenerated CV (byte collapse plus
  missing headings) hard-fails `verify_pdf` and item 3.
- Checklist stays at 16 hard items, approval stays with the user,
  LinkedIn stays hunt-only, humanizer plus unslop stay mandatory,
  U+2014 and U+2013 stay at zero.

## Queue triage and Workable tier (v0.4.6)

- Workable is a clean ATS tier, like Greenhouse, Lever and Ashby. It
  was parked as manual handoff; that was wrong. Caps, CAPTCHA and
  account walls still stop the run.
- Queue counts never double count: only submittable-now headlines as
  ready; caps-deferred carries a 5-per-hour-per-site ETA and the time
  the cap frees, never batch-capacity maths; knockout, writing,
  eligibility and duplicate buckets are named; the heal queue covers
  the ready stage.
- Applied today (confirmed) and attempts started today are separate
  labelled numbers. In flight is submitting plus claimed.
- Placeholder employer names ("partner company") no longer trip the
  other-company writing check against their own aggregator name.
- Checklist stays at 16 hard items, LinkedIn stays hunt-only, caps
  stay 5 per hour per site.

## Handoff discard and automatic applications (v0.4.6 addendum)

- Needs-handoff roles are discarded, not parked: out of every
  active queue, reason in the tracker and history, never
  resubmitted, never counted in sitting totals, named in the
  digest. A future handoff outcome auto-discards the same way.
  Classifying roles already at needs-handoff on a live board is
  board-side; the package ships the mechanism and its tests.
- Automatic applications: one Settings toggle, DEFAULT OFF, never
  enabled for the user. ON, roles fitting the preset parameters
  (fit threshold, rings, eligibility, whitelist/blacklist, salary
  floor, country rules; editable) auto-tailor and apply without
  per-role approval. Caps, the 16-item checklist, LinkedIn
  hunt-only, no duplicates and the CAPTCHA stop still apply.
  Every auto-approval is audit-logged with parameter match proof.
  OFF, the manual approval guard is unchanged.
- 46 MCP tools (33 workflow, 6 extra read, 7 provider read), 8 of
  them user-only. State schema v4 adds the discarded status and
  discard columns; an import carries the preset, never the ON
  state.

## Evidence, dispatch, humanizer, UI parity (v0.4.7)

- Submission evidence: schema v5 `submission_evidence`, one
  immutable record per submitted application (CV and cover letter
  as sent, screening Q and A, salary answer, route, URL, timestamp,
  confirmation receipt, attempt chain, content hash). Triggers
  refuse update and delete. Recording without evidence is refused
  or labelled incomplete. Backfill from packets and answers labels
  missing fields. Tracker rows expand to the evidence with a
  download; exports carry the evidence manifest.
- One agent per application: `dispatch_tasks` plus
  `pipeline/dispatch.py` replace batch claiming. CPU and load
  concurrency cap, 5 starts per hour per site, dispatched, running
  and queued reported apart with wait reasons and ETA. A simulated
  90-approval test proves 90 records, site-cap queueing and no
  duplicates, with no real submissions.
- Humanizer: audit across packets, cover letters, answers,
  outreach, follow-ups, digests, tracker notes and UI copy; gaps
  closed in tracker notes, weekly review and Notion export prose.
  Setup downloads blader/humanizer SKILL.md into the skills folder
  with `tools/install_humanizer.py`, verifies presence, and labels
  the offline fallback while the bundled 26-pattern gate runs.
  Voice sample setting wired for matching. No detector promise.
- UI parity: tabs, tracker human-detail columns with SHADE and
  connections, movement tiles, automatic-applications toggle and
  parameters, evidence view. 50 MCP tools (37 workflow, 6 extra
  read, 7 provider read), 8 user-only. Checklist stays 16 hard
  items, U+2014 and U+2013 stay at zero.

## Submission-success notifications (v0.5.0)

- Every successful submission (confirmation receipt recorded,
  evidence captured) queues exactly one alert in the notification
  outbox: state schema v6 `notification_outbox`, unique on
  evidence id so retries never double-notify. One alert per
  submission, never batched away. Failed, blocked, unconfirmed and
  discarded roles never notify as success.
- Alert content: company, role, location, submitted time in the
  user timezone (Africa/Lagos WAT default), route, fit,
  confirmation summary, and a tracker deep link
  (`/tracker?job=<id>#evidence-<evidence_id>`). The tracker jumps
  pagination to the row, highlights row and card, and opens the
  evidence panel. Format lives in `pipeline/notifications.py` and
  runs the mandatory humanizer plus unslop gate.
- Delivery is agent-agnostic: MCP `list_pending_notifications`,
  `mark_notification_sent`, `get_notification_settings`,
  `update_notification_settings` (54 tools: 41 workflow, 6 extra
  read, 7 provider read), plus `tools/notifications.py`
  list/drain/mark-sent/send-webhook/settings. The agent MUST drain
  after every submission batch and send each alert promptly in
  chat; the wiring text ships in AGENT-MANUAL.md and
  SETUP-FOR-AGENTS.md for cron and agent prompts.
- Settings: alerts ON by default, channel agent_chat or webhook
  (stdlib urllib POST, failure stays pending with attempts
  counted), quiet hours defer never drop, tracker_base_url for
  alert links. Toggle off enqueues suppressed with the reason.
  Existing, backfilled and imported evidence is suppressed
  historical and never alerts; only new live successes do.

## Master CV file preservation (v0.5.1)

- The uploaded master CV file is the design. PDF and DOCX twins
  store as bytes in state schema v7 (`master_files`: hash, size,
  page count, headings, uploaded_at), apart per format. Import
  extracts text for analysis and never discards the file; a PDF
  with a thin text layer still stores and uploads unchanged.
- Packets carry the exact CV file to upload (`packet_files`:
  clean First-Last-Role-Resume name, hash lineage, design proof,
  flags). DOCX tailoring edits only word/document.xml text runs:
  supported keywords join the expertise or skills section in the
  neighbouring run style, every other zip entry byte-identical,
  styles.xml included, headings verbatim, removed: nothing. PDF
  uploads by default (PDF accepted or formats unspecified): the
  tailored DOCX converts via LibreOffice when installed and the
  converted page count must match the master exactly, or the
  exact PDF master uploads flagged and the packet blocks with
  no PDF twin. DOCX uploads only for a Word or DOCX only form.
  PDF master only uploads unchanged with the flag
  "PDF master uploaded unchanged, keywords in cover
  letter/answers, upload DOCX twin for in-file tailoring." No
  master file means a labelled text fallback only under the user
  consent setting allow_text_fallback (default false, user-only).
- Checklist item 3 (still 16) gates the file: same format family
  or converter proof, headings verbatim, converted pages exactly
  equal to the master (a conversion page mismatch hard-fails),
  hash lineage recorded, under 25 percent of a
  formatted master byte size hard-fails, text re-render fails
  whenever a master file exists. The runner refuses a text
  re-render or hash mismatch before navigation and hashes the
  uploaded bytes into evidence. Evidence records file hash, size,
  pages, format, filename, master hash and design proof.
- MCP: 59 tools (46 workflow, 6 extra read, 7 provider read), 9
  user-only. New: set_master_file, get_master_file_status,
  download_master_file, get_packet_file, set_allow_text_fallback.
  Settings shows the master file card with upload, download and
  consent; packet cards show the exact file with a download.

## Self-improvement and filter fix (v0.6.0)

- Filter safety: eligibility tags need posting evidence; unclear
  never hard-filters; explicit restriction phrases only. Product
  title variants recognised. Pay under floor flags, hard only far
  below (range top under 65 percent of floor). Keyword lists match
  exact phrases, whitelist title-only, negated blacklist mentions
  ignored. Dedupe never merges distinct URL or location roles.
  Every role carries fit_reasons and eligibility evidence (state
  schema v8).
- Self-improvement loop (`self_improve/`, `tools/self_improve.py`,
  SELF-IMPROVE.md): daily metrics, blocker triage by frequency
  times impact, filter audit from user labels, weekly bounded
  calibration (max 5 points, insufficient_data when labels are
  few), safe fixes inside documented bounds only, outcomes log
  table, escalations for product decisions. Approval and safety
  rules are refused by name.
- MCP: 92 tools (72 workflow, 13 extra read, 7 provider read), 9
  user-only. Phase 4 adds dashboard_kpis, activity_stream,
  claims_graph, provider_routing_status, delta_digest,
  followup_queue and transition_log, all read-only.
- Phase 4 packaging (v0.11.0): doctor command plus Windows,
  macOS and Linux installers. The Linux bundle is built,
  checksummed and install-tested; macOS and Windows scripts are
  labelled script-only-unverified until run on their own
  platforms. See packaging/README.md.

## Pipeline stall fix (v0.6.8)

- Knockout extraction and checklist item 13 share one classifier:
  absence statements are dropped and never gate; explicit no-sponsor
  or right-to-work wording still hard-fails until answered; ambiguous
  is real restriction wording with no country named.
- Automatic applications pass unclear eligibility by logic, so presets
  saved without unclear keep working. excluded_eligibility is the
  explicit opt-out. Fit thresholds do not move. Same company and
  title auto-approves once per board.
- Self-heal and dispatch mark unhealable blocks waiting (state schema
  v9 adds the waiting dispatch status). Dispatch records are created
  only for submittable roles; passing roles still get their agent.
- Ready counts use the latest active packet per job and exclude
  discarded owners and superseded packets on every surface.

## GitHub release steps

Repo: just-hire-me-agentic-workflow, public, MIT (owner approved
11 Dec 2026). Package lands by feature branch and pull request.
The release itself is a manual owner step: the connector can read
releases but cannot create one or upload assets.

1. Releases, Draft a new release, tag `v0.6.0`.
2. Attach `just-hire-me-agentic-workflow-v0.6.0.zip`.
3. Publish. Anyone can then download and install without a login.
4. Branch protection on main and a project board are also manual.
5. No GitHub Pages, no deploy workflow. GitHub holds code and releases.

## Decisions the owner still owes

- Per-agent install-test runs: who runs each family script, and when.
