# Action API

The typed contract an agent drives. These are the reference board's real actions.
Names are exact. Inputs are described in plain terms.
An agent that can call these actions, on a schedule, with the safety rules
in AGENT-MANUAL.md, can run the whole workflow.

## User-only actions

These refuse automated or scheduled calls. The refusal is logged.
Only the user's own tap or message may invoke them.

| Action | Purpose | Inputs |
|---|---|---|
| `approveallroles` | Approve every pending auto-queue role (rings 1-2, or user-promoted) that passes the fit bar, in ring order. Never blacklisted, never manual-browse. | none |
| `approveallpackets` | Approve every packet waiting on materials approval. Moves roles to ready-to-submit. Sends nothing itself. | none |
| `setjobstatus` | Record the user's decision on one role: approve, skip, or back to pending. | role id, decision |
| `decidepacket` | User's materials decision: approved unlocks sending; rejected returns the role to the tailoring queue. | packet id, decision |
| `overridefit` | "Move to approval anyway" for one filtered or skipped role. Moves it to awaiting approval. Does not approve it. | role id |
| `promotefrommanualbrowse` | Move one manual-browse role (ring 3, unknown, stale) into the approval queue. Does not approve it. | role id |
| `updatepacket` | User edits a packet still at "ready". Editing an approved packet returns it to "ready" for re-approval. | packet id, edited resume and/or cover letter |
| `setallowtextfallback` | User consent for a labelled text fallback when no master CV file is held. DEFAULT OFF. Nobody enables it for the user. With a master file held it changes nothing: packets upload the file built from the master. | allowed boolean |
| `setautomaticaapplications` | Turn the automatic-applications toggle on or off and edit its preset parameters (fit threshold, rings, eligibility, whitelist/blacklist, salary floor, country rules). There is no daily application cap or ceiling. DEFAULT OFF. Nobody enables it for the user. ON, fitting roles auto-tailor and apply; the per-site hourly pace (5 starts per hour per site), the 16-item checklist, LinkedIn hunt-only, no duplicates and the CAPTCHA stop still apply, and every auto-approval is audit-logged with parameter match proof. | settings object |

## Read actions

| Action | Purpose | Inputs |
|---|---|---|
| `getworkflowstate` | Counts per stage and ring, plus queue triage with no double counting (submittable now headlines; caps-deferred with 5-per-hour-per-site ETA, knockout awaiting review, writing/eligibility, duplicate; heal queue covering the ready stage; needs-handoff roles counted once as discard candidates, discarded roles out of every active queue and sitting total; applied today apart from attempts started today; in flight, oldest age and wait reason per queue), plus the exact ring-ordered lists an agent needs, sitting totals, and the automatic-applications preset. Workable routes as a clean ATS like Greenhouse, Lever and Ashby. | none |
| `listjobs` | The full board: every role with stage, packets, profile and master resume, recent events, scan history. The main read for chat-driven work. | none |
| `getautomaticaapplications` | Read the automatic-applications toggle and preset parameters, plus auto-approvals today. Ships OFF; only the user turns it on. | none |
| `evaluateautomaticaapplication` | Evaluate one role against the preset and return the parameter match proof. Read-only; approves nothing. | role id |

## Extra read actions

Read-only. None approves, sends, or mutates state, so none is
user-only. They are served by `jaw_platform/mcp_extras.py` through
the MCP server; if that package is missing they return
`status: "unavailable"` plainly instead of inventing a result.

| Action | Purpose | Inputs |
|---|---|---|
| `scorejobfit` | Explainable 0-100 fit score and band (strong/stretch/manual-review/skip) with per-factor breakdown and caps. Advisory only. | role id, or a job dict; optional profile |
| `evaluateleadquality` | Deterministic lead-quality / ghost-risk screen; every deduction listed with its reason. | role id, or a job dict |
| `extractleadintel` | Structured facts from one posting: pay, work mode, deadline, requirements, sponsorship wording. Missing facts stay null. | role id, or a job dict |
| `getpendingapprovals` | Roles awaiting the user's approval and packets awaiting materials review, with counts. | optional limit |
| `gettrackersummary` | Funnel counts by stage, ring, and source; response rate; fit summary. | none |
| `dashboardkpis` | Phase 4 key numbers with reconciliation: status, ring and source splits sum to the total; applied, responses, response rate, packets, evidence, alerts, follow-ups due. Read-only, rules only. | none |
| `activitystream` | Merged activity, newest first, per source and per agent: events, scan runs, immutable transitions, submission alerts. Read-only. | optional limit |
| `claimsgraph` | Proof ledger graph data: nodes with degree and reviewed state, edges, orphans, honest node cap. Read-only. | optional cap |
| `providerroutingstatus` | Per-step provider routing against the allowlist (rules, local ollama). Rules-only default, paid providers fall back to rules with the reason, secrets never rendered. Read-only. | none |
| `deltadigest` | What changed since the previous KPI snapshot. First run is a baseline. record_snapshot=true stores the numeric snapshot; otherwise read-only. | optional record_snapshot |
| `followupqueue` | Follow-ups due, upcoming, and applied roles missing a date with a suggested date. Read-only. | none |
| `transitionlog` | Immutable job, packet and dispatch status transitions. Read-only; rows can never be edited or deleted. | optional entity, entity_id, job_id, limit |
| `atsfetch` | Parse one employer's public ATS board (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, Recruitee, Personio, Breezy) from a supplied payload. No network call unless the server runs with `JAW_ATS_ALLOW_NETWORK=1`; otherwise returns `status: "unavailable"` with the endpoint it would use. Saves nothing. | provider, board token, optional payload |

## Provider read actions

Read-only. None approves, sends, or mutates state, so none is
user-only. They are served by `providers/service.py` through the MCP
server; if that package is missing they return
`status: "unavailable"` plainly instead of inventing a result.
Spend never stalls the hunt: stored/supplied data serves first,
provider tiers fill gaps cheapest first, and a paid,
quota-exhausted, budget-refused or unconnected tier pivots to the
next free/default adapter. Every result names the tier that served
it (`tiers_used`), lists each attempt, and says plainly what was
skipped (`skipped`, `pivot_note`). Budget caps come from the server
environment only and default to zero paid spend.

| Action | Purpose | Inputs |
|---|---|---|
| `providercapabilities` | Probe every data provider: connected/missing, connect link, free allowance, what it unlocks, budget caps. Calls no provider, returns no key. Missing providers never block. | optional capability (jobs/salary/people/posts) |
| `top10strongfits` | Top 10 strong fits table (company, role, location, salary, date, link, why it fits) from stored jobs merged with provider rows when the board cannot fill it. Fewer than ten is stated, never padded. | optional titles, city, country_code, remote, days, limit, fetch (false = stored/supplied only), rows |
| `bestpayingjobs` | Best-Paying table: highest salary-stated roles, currency shown per row, never converted at an invented rate, mixed currencies flagged. | optional titles, city, country_code, remote, days, limit, fetch, rows |
| `salarybenchmark` | Percentile benchmark (median, p25, p75, confidence, sample size) by title or posting URL: Hirebase direct free tier, pivoting to the own-posting corpus. Compared with floor-target-stretch when one matches. No figure invented when no tier serves. | optional title, url, region, level, currency |
| `findexecs` | The two execs who own a hire (hiring manager + VP/C-level/founder) with ownership confidence and reasons; verified email via the firecrawl-enrich/Hunter/Apollo waterfall; do-not-contact hard block. Sends nothing. | company and/or domain, role, optional company_size, limit, fetch, resolve_email, candidates, do_not_contact |
| `execposts` | 90-day post research for one exec: dated, linked own-words posts, company news labelled apart, plain statement when nothing is recent. Not searched returns unavailable, never "no posts". | person (or person_name), company, linkedin_url, days, fetch, posts, do_not_contact |
| `draftexecoutreach` | Quote-tied outreach draft tying the user's experience bullets to a dated, linked quote. **Draft only, nothing is sent, ever.** Refuses without quote+date+link, on company news, or when do-not-contact. Returns the outreach checklist. | person, company, role_title, post, experience_bullets, fetch_posts, do_not_contact |

## Discovery actions

| Action | Purpose | Inputs |
|---|---|---|
| `refreshdiscovery` | Start multi-source discovery in ring order: Tier A ATS APIs, Tier B feeds and Google for Jobs, direct LinkedIn crawl (hunt-only), YC listings, recently funded startups. Runs in the background. | none |
| `refreshdigest` | Start an email-alert scan. Follows LinkedIn links from email to capture real posting dates. Saves what it finds. Runs in the background. | none |
| `savediscoveredjobs` | Save roles found by discovery, with dedupe, ring assignment from real posting dates, whitelist/blacklist and eligibility applied at save time. | list of roles with source, dates, links |
| `savescanresults` | Save email-scan roles. Dedupe by message and company+role. No posting date means ring "unknown". Over 30 days dropped. | list of roles from the scan |
| `savejobdescription` | Save full job description text and the real posting date found on the page. This is how an alert role earns its ring. | role id, description text, posting date |
| `saveexternalapplylink` | Record a LinkedIn hunt-only check: the external apply URL found (validated non-LinkedIn), or not-found when the posting offers only an internal apply. | role id, external URL or not-found flag |
| `setemployerseeds` | Store the employer seed list (company plus ATS plus that ATS's board key). Validated, never guessed: a wrong token fetches another company's board. Seeds expand to fetchable board instances for `runatssweep`. | seeds list, or text plus format json/csv |
| `getemployerseeds` | Read the stored seeds, their board instances, last run times and honest source health (healthy, degraded, stale, unknown). Empty means no seeds yet. | none |
| `runatssweep` | Sweep every due employer ATS board through its public endpoint, save real roles with the board's own posting dates, and record source health to a JSONL log. One row per company and title, every city listed. Filters to real product-role titles unless an explicit title list or `filter_titles=false` is passed. Board fetch only with `JAW_ATS_ALLOW_NETWORK=1`; without it the due list returns and nothing is invented. Never approves or applies. | force flag, limit, per-board limit |

## Pipeline actions

| Action | Purpose | Inputs |
|---|---|---|
| `driveworkflow` | One agent per application: watchdog, then, only when the automatic-applications toggle is ON, auto-approve preset-fitting roles with audit proof; one dispatch record per approved role, tailor each, then dispatch sends under the CPU and load cap and 5 starts per hour per site. Dispatched, running and queued reported apart. OFF, the manual approval guard is unchanged. | none |
| `runautomationcycle` | One full self-driving pass: per-application dispatch, email scan, discovery, watchdog, one-line summary. | none |
| `preparepacket` | Tailor one approved role: add-only resume edit, cover letter, reviewer pass, requirement-evidence map, anti-sameness pass, diff proof, and the exact packet CV file built from the master file (words inside the DOCX, or PDF master unchanged with the flag). Refuses non-approved and country-restricted roles. | role id, optional accepted CV formats |
| `savepacket` | Save a packet produced outside the board (for example by an agent in chat) with the same reviewer fields. Pass added_keywords so words are edited inside the DOCX master; the packet carries the exact CV file to upload. Lands at "ready"; still needs materials approval unless Auto mode is on. | role id, tailored resume, cover letter, scores, notes, added keywords |
| `submitallready` | Per-application dispatch: watchdog first, one dispatch record and agent per ready role, checklist per role, CPU and load concurrency cap, 5 starts per hour per site, queued roles carry wait reasons and ETA. Auto mode auto-approves materials; packet-review mode sends only approved packets. | none |
| `requestsubmission` | Start the browser agent for one role whose packet is approved and checklist-clean. Records confirmation wording as proof. Blocks are recorded, never bypassed. | role id |
| `checkstucksubmissions` | Watchdog: roles submitting over 4 hours get an email confirmation check; none found means failed plus one queued retry. | none |
| `savesubmissionresult` | Record a submission outcome: submitted with confirmation wording and immutable evidence (missing fields labelled incomplete), blocked/failed with the exact reason, or a handoff outcome (needs_handoff, captcha, needs_user), which discards the role with its reason: out of every active queue, record kept, never resubmitted, named in the digest. | role id, outcome, confirmation or reason, evidence |
| `discardhandoffrole` | Discard one needs-handoff role with its reason. Removes work only; never approves or sends. | role id, reason |
| `getsubmissionevidence` | Read immutable submission evidence for one role, with completeness and content hash. | role id |
| `backfillsubmissionevidence` | Backfill evidence from packets, answers and events where held; missing labelled. | none |
| `dispatchreport` | Per-application dispatch report: dispatched, running, queued, wait reasons, every record. | none |
| `setvoicesample` | Save the user writing sample (2 to 3 paragraphs) for humanizer voice matching. No detector promise. | voice sample |
| `listpendingnotifications` | Drain step for submission alerts. Every successful submission queues one alert, unique on evidence id. Call after every submission batch, send each alert promptly in chat (one message per submission, tracker deep link included), then mark each sent. Never batch alerts away. Quiet hours defer, never drop. | optional include_deferred, limit |
| `marknotificationsent` | Mark one submission alert delivered, after the user has it. Idempotent. | notification id or evidence id, optional channel |
| `getnotificationsettings` | Read submission-alert settings and outbox counts. Alerts ship ON, channel agent_chat. | none |
| `updatenotificationsettings` | Update submission-alert settings: enabled, channel (agent_chat or webhook), webhook_url, quiet_hours_start/end (24h local), timezone, tracker_base_url. | settings object |
| `refreshapplicationstatus` | Background check of the inbox for confirmations, replies, invitations on submitted roles. Records what it finds. | none |
| `sendheartbeat` | Build and log the heartbeat digest: queue counts and sitting totals (discarded roles never count), automatic-applications state, sends and blocks, and every discarded needs-handoff role named with its reason. | none |

## Profile and tracker actions

| Action | Purpose | Inputs |
|---|---|---|
| `updateprofile` | Save profile: contact details, master resume text, submit mode, target companies, keyword lists, answer bank, salary benchmark. | profile fields |
| `importresumefile` | Import the master CV. PDF and DOCX bytes store as the master design, twins apart, with hash, size, pages and headings; text extracts for tailoring analysis. A PDF with a thin text layer still stores and uploads unchanged. Plain text imports as text only. Nothing invented; missing fields stay empty. | file |
| `setmasterfile` | Store one master CV twin (PDF or DOCX bytes). The file is the design; packets edit words inside it or upload the PDF unchanged. | filename, file bytes |
| `getmasterfilestatus` | Master twins held, filename, size, pages, hash, twin status, allow_text_fallback consent. Read-only. | none |
| `downloadmasterfile` | Download one stored master twin with metadata. Read-only. | format |
| `getpacketfile` | The exact CV file a packet uploads, with filename, format, hash lineage and design proof. Upload this exact file; never re-render from text. | packet id or role id |
| `setapplicationdetails` | Record how an application was sent and the proof link. Can mark a role applied when a real confirmation exists. | role id, method, proof link |
| `ledgeringest` | Ingest a profile source (file, JSON Resume, manual text) into the proof ledger. Dedup, pulled/skipped/capped report, location detected or not stated, claims unreviewed. | kind, label, filename, text, json_resume, content_base64 |
| `ledgerupsertclaim` | Add or update one claim under a source; reviewed flag never flips back. | source id, kind, text, section, reviewed |
| `ledgerlink` | Link two claims with a relation. Idempotent. | from claim id, to claim id, relation |
| `ledgerquery` | FTS5 claim search plus one-hop neighbours. Read-only. | query, limit, reviewed_only |
| `ledgerexplainrole` | Why this role, why now, what is missing, citing reviewed claims plus a gap, or insufficient evidence. Persists requirements and evidence. Record-only. | role id |
| `ledgerprofile` | Sources, claims, edges and counts. Read-only. | optional limit |
| `ledgerdeletesource` | Delete one source; claims, edges, FTS rows and evidence cascade. | source id |
| `ledgerbackfillmaster` | Backfill from master CV twins only. Dry-run by default; claims unreviewed. | dry_run |
| `recordfitfeedback` | Bounded fit feedback signal. Never overrides approval or the fit bar. | signal, role id or components |
| `updatetrackerrow` | Edit tracker fields: notes, follow-up date, salary, industry, role family, work mode, location, connections, cover letter mode (yes/no/website/no option/unknown), resume variant, resume upload, resume form (yes/no/Indeed/unknown), latest word and date, contact name, contact email (verified or user-entered only, never guessed), SHADE, priority, flag. | role id, fields |

## Rules every caller obeys

- User-only actions are never called by automation. A refusal is final
  for that run. Log it and move on. That includes turning automatic
  applications on: nobody enables the toggle for the user.
- Tailoring refuses roles the user has not approved, roles the
  preset has not auto-approved, and discarded needs-handoff roles.
- A handoff outcome discards the role with its reason. It is never
  parked, retried, or resubmitted, and never counted in sitting
  totals. The digest names it.
- Sending refuses packets that fail the 16-item checklist.
- Upload the exact packet CV file (`getpacketfile`). The master
  file is the design: DOCX words edited in place, PDF master
  unchanged with the flag, never a plain re-render. A text fallback
  needs the user consent setting and no master file held.
- Packet save, packet update, outreach drafts, and heartbeat
  digests, tracker notes and UI copy run the mandatory humanizer plus unslop pass (mandatory_writing_pass) in code, with the user voice sample when set. U+2014 and U+2013 are banned, use and mention: checklist item 4 fails unless both counts are zero.
- Dispatch shape is part of the contract: one agent per application, one dispatch record per approved role, CPU and load concurrency cap, 5 starts per hour per site. Dispatched, running and queued reported apart. A timeout leaves a role queued, never failed.
- Every outcome is recorded: confirmation wording, block reason,
  checklist failures, one-line run summary. Silence is a bug.
- Every successful submission notifies the user: one alert per
  submission in the notification outbox, drained after every
  submission batch and sent promptly in chat with its tracker deep
  link. Never batched, never marked sent before delivery, and
  failed or discarded roles never notify as success.

## MCP server spec

For agents that speak MCP (Model Context Protocol), the shipped
server in `mcp-server/` exposes this contract as MCP tools over
stdio and Streamable HTTP: 98 tools, the 77 workflow actions, the
14 extra read actions, and the 7 provider read actions above. See
PACKAGING-PLAN.md.

- One tool per action above, same purpose. Tool names are the
  snake_case form (`score_job_fit`); the action spellings
  (`scorejobfit`) are also accepted.
- Tool input schemas mirror the plain-terms inputs in the tables.
  IDs are integers. Decisions are enums. Text fields are strings.
- User-only tools carry an annotation: `userOnly: true`.
  The server refuses calls without a user-action token.
  The token comes from the user's own UI action, never from the agent.
- Phase 1 proof ledger actions: `ledgeringest` (file, JSON
  Resume or manual text; dedup by kind plus content hash; pulled,
  skipped and capped report; location detected or not stated;
  claims start unreviewed), `ledgerupsertclaim`, `ledgerlink`,
  `ledgerquery` (FTS5 plus one-hop neighbours), `ledgerexplainrole`
  (why this role, why now, what is missing, citing at least two
  reviewed claims plus one gap or insufficient evidence),
  `ledgerprofile`, `ledgerdeletesource` (cascades claims, edges,
  FTS rows and evidence), `ledgerbackfillmaster` (master CV twins
  only, dry-run by default, claims unreviewed until reviewed), and
  `recordfitfeedback` (bounded: 5 points per component, 10 total).
  Fit v2 surfacing carries `fit_model_version`
  `fit-v2-rules-hash-1`; its semantic component is an offline hash
  labelled rules only, no model. It never changes the stored fit
  score, the fit bar, or approval.
- Phase 2 artifact actions: `artifactgenerate` (one kind or all
  six: tailored resume PDF by reference to the packet file, full
  CV PDF by reference to the master PDF twin, cover letter, cold
  email, LinkedIn note draft only and never sent in LinkedIn,
  founder three-liner; no X DM kind exists), `artifactlist`
  (versions, coverage, hash lineage, interlock single next
  blocker, checklist extension subchecks). Rules only from
  reviewed claims, humanizer plus unslop with the voice sample
  on every artifact, keyword coverage matched, missing and
  injected-into section plus line. Generation failures record a
  transient or permanent class and never mark ready. The
  checklist extension folds presence, banned phrase,
  removed-content proof and evidence citations into items 11, 4,
  3 and 16 once a suite arms on first generation; the checklist
  stays at 16 items.
- Phase 0 honesty read tools: `gateexplain` (verdict, rule codes,
  rule-by-rule blocking or warning detail with label, meaning and
  fix, human summary, next step, evidence, recorded gate events;
  the recorded verdict stays authoritative), `sourcediagnostics`
  (last attempt and success, successes, failures, consecutive
  failures, degraded at three in a row, error class, repair hint,
  never-run named), `cadencestatus` (hunt, pipeline, digest and
  self-improve slots, last and next, outcome, pause state,
  optional cadence_settings times and cadence_paused_until,
  next-slot summary). list_jobs signal strips add gate_signal and
  fresh_days from the posting date only.
  Record-only: gate codes never change a decision.
- Read tools (`getworkflowstate`, `listjobs`,
  `getautomaticaapplications`, `evaluateautomaticaapplication`,
  the thirteen extra read
  tools, and the seven provider read tools) never approve, send, or
  mutate state. Provider tools may call a provider tier to fill a
  gap inside the budget caps, so poll them per hunt, not in a loop;
  `fetch=false` reads stored data only.
  Suggested poll: once per hunt, once per heartbeat. Not in a tight loop.
- Long actions (`refreshdiscovery`, `refreshdigest`, `preparepacket`,
  `requestsubmission`) return a task id at once and finish in the background.
  Results land on the board and in the activity log. Poll state, not the task.
- Errors are plain and final for the run: reason, role id, next step.
  No silent retries inside the server. Retries follow the manual:
  dispatch records resume queued roles, one watchdog retry for stuck sends.
- Auth: one bearer token per user, scoped to that user's board only.
  The token never grants user-only actions by itself.
- Transport: Streamable HTTP, JSON-RPC 2.0, standard MCP tool listing.
  A stdio variant suits self-hosted agents on the user's own machine.
- Phase 3 reach actions: `runreachsweep` (HN Who is hiring and
  GitHub hiring issues keyless public lanes; Reddit manual
  deep-link under current terms, payload from your own approved
  OAuth client accepted with attribution; multi-city roles collapse
  to one row listing cities), `recordsweeppresence` (two missed
  sweeps mark closed_at with evidence, role leaves the board,
  approval unchanged, seen again reopens), `detectclosedroles`
  (positive evidence only: ATS record or apply page 404 or 410, or
  closed or filled wording, sets closed_at with evidence; timeout,
  403 and login walls are unknown and write nothing; status never
  rewritten; closed roles cannot be approved; needs
  JAW_ATS_ALLOW_NETWORK=1; LinkedIn never fetched; dry_run writes
  nothing), `profileingest` (GitHub
  profile, SSRF-guarded same-host portfolio crawl, or the LinkedIn
  export zip the user supplies; claims start unreviewed; LinkedIn
  hunt-only, never scraped or applied on), `onboardingrun` (six
  steps, dry-run saves nothing, replayable), and
  `sourcecalibration` (per-source outcome quality, bounded at 5
  points, labelled, zero until five scored outcomes).
