# MCP server

A standalone Model Context Protocol server for Just Hire Me, the
Agentic Workflow in this repository, the job-application
workflow. Any MCP client can drive the whole pipeline through it:
discovery saves, tailoring, the 16-item checklist, per-application dispatch sending
through the runner hook, and the watchdog.

The rules in `../RULEBOOK.md` and `../AGENT-MANUAL.md` are enforced in
code here, not just described. The user approves every role. Automation
never approves. Nothing is invented.

## Why Python standard library only

Zero install. No pip, no virtualenv, no dependency drift. The server is
one file (`server.py`) using `http.server` for Streamable HTTP and
plain stdin/stdout for stdio. It runs anywhere Python 3.12 runs: a
laptop, a small VPS, a container. Fork it, read it, change it.

State lives in the sibling `jaw_state` package (`../state/`), a SQLite
store. This server codes against that interface through a small adapter
layer, so the store can evolve without rewriting tools.

## Start it

Stdio (default; what most local MCP clients use):

```sh
cd mcp-server
JAW_DB_PATH=/path/to/jaw.db JAW_USER_TOKEN='choose-a-long-secret' \
  python3 -m server
# or
./run.sh
```

Streamable HTTP (`POST /mcp`, JSON-RPC 2.0; `GET /health` for checks):

```sh
JAW_DB_PATH=/path/to/jaw.db JAW_USER_TOKEN='choose-a-long-secret' \
  JAW_TRANSPORT=http JAW_HTTP_PORT=8765 python3 -m server
# equivalent: python3 -m server --http 8765
```

## Configuration (environment)

| Variable | Meaning |
|---|---|
| `JAW_DB_PATH` | SQLite database path. Default: `jaw.db` beside `server.py`. |
| `JAW_USER_TOKEN` | Secret the user sets. User-only tools require it (see below). If unset, user-only tools refuse everything. |
| `JAW_TRANSPORT` | Transport. Default `stdio`, the one default. Set `http` to opt into Streamable HTTP explicitly; a warning prints at startup. |
| `JAW_HTTP_PORT` | HTTP port, used only with `JAW_TRANSPORT=http`. Setting it alone changes nothing. |
| `JAW_HTTP_HOST` | HTTP bind host. Default `127.0.0.1`. Keep it local unless you put your own auth in front. |
| `JAW_STATE_PATH` | Folder containing the `jaw_state` package, if not at `../state/`. |
| `JAW_RUNNER` | Set to `off` to disable the submission runner. Sends then record `runner_not_installed` plainly and roles stay ready. |
| `JAW_RUNNER_PATH` | Folder containing a custom `jaw_runner.py` with `submit(job, packet)`. |
| `JAW_PACKET_DIR` | Where resume/cover text files are written for the runner. Default: `packet-files/` beside `server.py`. |
| `JAW_PLATFORM_PATH` | Folder containing the `jaw_platform` package, if not the package root beside `mcp-server/`. |
| `JAW_ATS_ALLOW_NETWORK` | Set to `1` to let `ats_fetch` fetch a public ATS board over the network. Default off: it parses a supplied payload or returns `status: "unavailable"`. |
| `JAW_PROVIDERS_PATH` | Folder containing the `providers` package, if not the package root beside `mcp-server/`. |
| `FIRECRAWL_API_KEY` / `HIREBASE_API_KEY` / `HUNTER_API_KEY` / `APOLLO_API_KEY` / `APIFY_API_KEY` / `BLITZAPI_API_KEY` | Provider keys from secure config. Unset = that tier is skipped and the hunt pivots to free defaults. Never returned by any tool. |
| `JAW_PROVIDER_FREE_CREDIT_CAP` | Cap on free-tier credit spend, reported per call. Default 0. |
| `JAW_PROVIDER_PAID_CREDIT_CAP` / `JAW_PROVIDER_PAID_CENT_CAP` | Paid spend caps. Default 0; only the user sets them, here in the environment. |

## User-only tools and the token

Nine tools are user-only: `approve_all_roles`, `approve_all_packets`,
`set_job_status`, `decide_packet`, `override_fit`,
`promote_from_manual_browse`, `update_packet`. They carry the
`userOnly: true` annotation in `tools/list`.

A call must include both:

- `user_token`: exactly matching the `JAW_USER_TOKEN` env var, and
- `user_initiated`: `true`.

Automation cannot forge this. The token exists only in the server
process environment, which the user sets. It is never returned by any
tool and never logged. If `JAW_USER_TOKEN` is unset, user-only tools
refuse everything. Every refusal is logged as an `approval_blocked`
event and returned as an error. A refusal is final for that run: log it
and move on.

The state store adds a second lock: it refuses to mark a role approved
unless the decision is recorded as the user's, and refuses packet
approval by automation outside Auto mode.

Only ever pass the token when the call comes from the user's own tap or
message. Never put the token in a prompt, a schedule, or a repo.

## Client configuration

Claude Code (`.mcp.json` in your project, stdio):

```json
{
  "mcpServers": {
    "just-hire-me-agentic-workflow": {
      "command": "python3",
      "args": ["-m", "server"],
      "cwd": "/path/to/just-hire-me-agentic-workflow/mcp-server",
      "env": {
        "JAW_DB_PATH": "/path/to/jaw.db",
        "JAW_USER_TOKEN": "choose-a-long-secret"
      }
    }
  }
}
```

Generic MCP client over HTTP (start the server with
`JAW_TRANSPORT=http JAW_HTTP_PORT=8765` first). Warning: HTTP has
no auth of its own. Keep it on 127.0.0.1 or put your own auth in
front. A non-local host is refused without `JAW_HTTP_ALLOW_REMOTE=1`:

```json
{
  "mcpServers": {
    "just-hire-me-agentic-workflow": {
      "url": "http://127.0.0.1:8765/mcp"
    }
  }
}
```

Any agent that speaks MCP over stdio or Streamable HTTP works the same
way: `initialize`, `tools/list`, `tools/call`, `ping`.

## Tools

99 tools: one per action in `../ACTION-API.md` (77 workflow actions,
15 read-only extras, 7 read-only provider tools). Names are
snake_case; the server also accepts the action spellings
(`approveallroles`, etc.).

| Tool | Action | Notes |
|---|---|---|
| `get_workflow_state` | `getworkflowstate` | Counts, ring-ordered queues, stuck, checklist blocks |
| `list_jobs` | `listjobs` | Full board with packets and recent events |
| `refresh_discovery` | `refreshdiscovery` | Honest stub: records the request, returns hunt instructions |
| `refresh_digest` | `refreshdigest` | Honest stub: email-scan instructions |
| `save_discovered_jobs` | `savediscoveredjobs` | Dedupe, rings, keyword lists, eligibility at save time |
| `save_scan_results` | `savescanresults` | Email-scan roles; no date means ring `unknown` |
| `save_job_description` | `savejobdescription` | Full text + real posting date earns the ring |
| `save_external_apply_link` | `saveexternalapplylink` | External URL validated non-LinkedIn, or not-found |
| `drive_workflow` | `driveworkflow` | Watchdog, preset auto-approve when the toggle is ON, one dispatch record per approved role, tailor and send per application under the caps |
| `get_automatic_applications` | `getautomaticaapplications` | Read the toggle and preset; ships OFF |
| `evaluate_automatic_application` | `evaluateautomaticaapplication` | Read-only preset evaluation with parameter match proof |
| `discard_handoff_role` | `discardhandoffrole` | Discard a needs-handoff role with its reason; never resubmitted |
| `set_automatic_applications` | `setautomaticaapplications` | **User-only**: toggle and preset parameters; nobody enables it for the user |
| `run_automation_cycle` | `runautomationcycle` | Full pass, one-line summary |
| `get_cover_template_bank` | read-only extra | Template bank agents browse before drafting; selected ids recorded on the packet |
| `prepare_packet` | `preparepacket` | Deterministic add-only stub, no LLM call |
| `save_packet` | `savepacket` | Agent-supplied packet, same reviewer fields |
| `submit_all_ready` | `submitallready` | One agent per ready role, checklist per role, CPU and load cap, 5 starts per hour per site, queued wait reasons and ETA |
| `request_submission` | `requestsubmission` | One role; checklist hard fail names the items |
| `check_stuck_submissions` | `checkstucksubmissions` | Over 4 hours: failed + one queued retry |
| `save_submission_result` | `savesubmissionresult` | Confirmation wording, exact block reason, or a handoff outcome that discards the role |
| `refresh_application_status` | `refreshapplicationstatus` | Honest not-configured without an email lane |
| `list_pending_notifications` | `listpendingnotifications` | Drain submission alerts after every batch; one message per submission, never batched |
| `mark_notification_sent` | `marknotificationsent` | Mark one alert delivered; idempotent |
| `get_notification_settings` | `getnotificationsettings` | Alert settings and outbox counts; alerts ship ON |
| `update_notification_settings` | `updatenotificationsettings` | Enabled, channel, webhook URL, quiet hours, timezone, tracker base URL |
| `send_heartbeat` | `sendheartbeat` | Builds and logs the digest, naming discarded roles with reasons; sends nothing itself |
| `update_profile` | `updateprofile` | Contact, master resume, mode, keyword lists, answers |
| `import_resume_file` | `importresumefile` | Master CV import: PDF/DOCX bytes store as the design, twins apart; text extracts for analysis |
| `set_master_file` | `setmasterfile` | Store one master twin (PDF or DOCX bytes) |
| `get_master_file_status` | `getmasterfilestatus` | Twins, size, pages, hash, consent; read-only |
| `download_master_file` | `downloadmasterfile` | One master twin as base64; read-only |
| `get_packet_file` | `getpacketfile` | Exact packet CV file to upload, with lineage; never re-render |
| `set_allow_text_fallback` | `setallowtextfallback` | **User-only** consent for labelled text fallback, default OFF |
| `set_application_details` | `setapplicationdetails` | Method + proof link; applied only with proof |
| `update_tracker_row` | `updatetrackerrow` | Notes, follow-up, salary answer, knockout Q&A, connections, cover letter mode, resume variant/upload/form, latest word, contact, SHADE, priority, flag |
| `approve_all_roles` | `approveallroles` | **User-only** |
| `approve_all_packets` | `approveallpackets` | **User-only**; sends nothing itself |
| `set_job_status` | `setjobstatus` | **User-only**: approve, skip, pending |
| `decide_packet` | `decidepacket` | **User-only**: approved or rejected |
| `override_fit` | `overridefit` | **User-only**; moves to approval, does not approve |
| `promote_from_manual_browse` | `promotefrommanualbrowse` | **User-only**; does not approve |
| `update_packet` | `updatepacket` | **User-only**; edits return packet to ready |
| `score_job_fit` | `scorejobfit` | Read-only explainable fit score + band; never approves |
| `evaluate_lead_quality` | `evaluateleadquality` | Read-only lead-quality / ghost-risk screen, deductions listed |
| `extract_lead_intel` | `extractleadintel` | Read-only structured facts from a posting; missing stays null |
| `get_pending_approvals` | `getpendingapprovals` | Read-only roles/packets awaiting the user |
| `get_tracker_summary` | `gettrackersummary` | Read-only funnel counts, response rate, status-pill counts |
| `ats_fetch` | `atsfetch` | Read-only public ATS board parse; no network unless `JAW_ATS_ALLOW_NETWORK=1`, else honest `unavailable` |
| `provider_capabilities` | `providercapabilities` | Read-only probe: connected/missing, connect links, free allowances, budget caps. Calls no provider |
| `top10_strong_fits` | `top10strongfits` | Read-only Top 10 strong fits table; stored jobs first, provider tiers fill gaps, tier named |
| `best_paying_jobs` | `bestpayingjobs` | Read-only Best-Paying table; currency per row, mixed currencies flagged |
| `salary_benchmark` | `salarybenchmark` | Read-only percentile benchmark; Hirebase → own corpus pivot, floor-target-stretch comparison |
| `find_execs` | `findexecs` | Read-only exec finder: ownership confidence, verified-email waterfall, do-not-contact hard block |
| `exec_posts` | `execposts` | Read-only 90-day post research; company news labelled apart |
| `draft_exec_outreach` | `draftexecoutreach` | Quote-tied outreach draft. Draft only; nothing is sent, ever |
| `ledger_ingest` | `ledgeringest` | Ingest file, JSON Resume or manual text; dedup, pulled/skipped/capped, location detected or not stated, claims unreviewed |
| `ledger_upsert_claim` | `ledgerupsertclaim` | Add or update one claim; reviewed never flips back |
| `ledger_link` | `ledgerlink` | Link two claims; idempotent |
| `ledger_query` | `ledgerquery` | FTS5 search plus one-hop neighbours. Read-only |
| `ledger_explain_role` | `ledgerexplainrole` | Why this role, why now, what is missing; cites reviewed claims plus a gap or insufficient evidence. Record-only |
| `ledger_profile` | `ledgerprofile` | Sources, claims, edges, counts. Read-only |
| `ledger_delete_source` | `ledgerdeletesource` | Delete a source; claims, edges, FTS and evidence cascade |
| `ledger_backfill_master` | `ledgerbackfillmaster` | Master CV twins only; dry-run by default; claims unreviewed |
| `record_fit_feedback` | `recordfitfeedback` | Bounded fit feedback; never overrides approval or the fit bar |
| `artifact_generate` | `artifactgenerate` | Six artifacts, no X DM; rules only from reviewed claims, coverage, failure classes, interlock |
| `artifact_list` | `artifactlist` | Versions, coverage, hash lineage, single next blocker, checklist extension |
| `dashboard_kpis` | `dashboardkpis` | Key numbers with reconciliation. Read-only, rules only |
| `activity_stream` | `activitystream` | Activity per source and agent, newest first. Read-only |
| `claims_graph` | `claimsgraph` | Claims graph data with honest node cap. Read-only |
| `provider_routing_status` | `providerroutingstatus` | Allowlist routing, rules-only default, secrets never rendered. Read-only |
| `delta_digest` | `deltadigest` | Change since the previous snapshot; record_snapshot stores it |
| `followup_queue` | `followupqueue` | Due, upcoming and missing-date follow-ups. Read-only |
| `transition_log` | `transitionlog` | Immutable status transitions. Read-only |
| `self_improve_report` | `selfimprovereport` | Daily metrics and blocker triage. Read-only |
| `self_improve_run` | `selfimproverun` | Daily self-improvement pass; safe fixes only with apply_fixes=true, logged and reversible. Never changes approval or safety rules |
| `self_improve_calibrate` | `selfimprovecalibrate` | Bounded fit-threshold suggestion from your labels, or insufficient_data. Read-only |
| `self_improve_audit` | `selfimproveaudit` | False-filter labels, skip-in-fit signals, filtered-unclear risks. Read-only |

The extra tools delegate to `../jaw_platform/mcp_extras.py` and
`../jaw_platform/instrument.py`. If
that package is missing they return `status: "unavailable"` plainly;
the other tools keep working. The seven provider tools delegate to
`../providers/service.py` the same way. Spend never stalls the
hunt: stored/supplied data serves first, provider tiers fill gaps
cheapest first, and a paid, quota-exhausted, budget-refused or
unconnected tier pivots to the next free/default adapter. Every
provider result names the tier that served it and what was skipped;
when no tier can serve it returns `status: "unavailable"` with the
connect link instead of faking a result.

## How the rules show up in code

- **Rings** come from the real posting date: `ring1` under 24 hours,
  `ring2` 1-7 days, `ring3` 8-30 days (manual browse), `unknown` when
  no date is known, over 30 days dropped at save time.
- **Stages**: the store keeps job status as
  pending/approved/skipped/filtered/applied; the finer stage
  (`awaiting_approval`, `manual_browse`, `ready_to_submit`,
  `submitting`, `blocked`, `failed`) lives in `workflow_stage`.
- **Whitelist/blacklist** apply at save time, title first, description
  second, case-insensitive. Blacklist wins. Saving either list
  re-checks the board; a role the user skipped stays skipped.
- **Eligibility** is tagged from posting text: home country named,
  Africa/EMEA, worldwide, relocation with sponsorship,
  country-restricted, or unclear. Unclear is never guessed.
  Country-restricted roles are refused at `prepare_packet`.
- **Tailoring** (`prepare_packet`) is a deterministic stub: it adds
  job keywords only where the master resume truly supports them,
  lists unsupported keywords as missing, builds a
  requirement-evidence map, checks banned phrases, and proves
  `removed: []`. No LLM call. Agents may supply better packets through
  `save_packet`; the same checks run on those.
- **The 16-item checklist** runs before any send. A hard fail blocks
  the send and names the exact failed items. Results are saved.
- **One agent per application**: every approved role gets its own dispatch task and agent record. Concurrency is governed by a CPU and load cap; dispatched, running and queued are reported apart with wait reasons. Rate cap: at most 5 sends per hour per site.
- **Submission evidence** is immutable: CV and cover letter as sent, screening Q and A, salary answer, route, URL, timestamp, confirmation receipt, attempt chain. Missing fields are labelled incomplete. Read it with `get_submission_evidence`, backfill with `backfill_submission_evidence`, watch dispatch with `dispatch_report`, set voice matching with `set_voice_sample`.
- **LinkedIn is hunt-only.** External apply URLs are validated
  non-LinkedIn. An internal-only apply is recorded plainly.

## The runner hook

Actual browser submission is the runner's job (`../runner/`). When a
role passes the checklist, the server marks it `submitting` and calls
the runner:

- `../runner/submit.py`: `submit_application(job, packet_files,
  profile, checklist, answer_bank=..., salary_answer=...)`. The server
  writes resume/cover text files and passes their paths.
- Or a custom `jaw_runner.py` (see `JAW_RUNNER_PATH`) with
  `submit(job, packet)` returning
  `{"outcome": "submitted", "confirmation": "<exact wording>"}` or a
  blocked/failed outcome with a reason.

A send counts as submitted only with confirmation wording. An
unconfirmed send is recorded as blocked, never claimed. If no runner
is installed or `JAW_RUNNER=off`, the outcome is recorded plainly as
`runner_not_installed`, nothing is sent, and the role stays ready.

## Honest limits

- Discovery and email scanning are agent-driven. `refresh_discovery`
  and `refresh_digest` record the request and return instructions;
  they never fake results. Save real findings with
  `save_discovered_jobs` / `save_scan_results`.
- This server does not read email. `refresh_application_status`
  reports not-configured until an email lane exists, and the watchdog
  says so when it fails a stuck send.
- `send_heartbeat` builds and logs the digest. Delivery is the
  agent's job.
- PDF resume import is not built in (standard library only). Paste the
  text or import `.txt`/`.md`/`.docx`.
- The tailoring stub is deliberately simple. It proves the add-only
  contract; quality packets come from the agent via `save_packet`.
- HTTP transport has no auth of its own. Bind to localhost (the
  default) or put your own authenticated proxy in front. The user
  token still guards user-only tools either way.

## Tests

```sh
cd mcp-server
python3 -m unittest discover -s tests -v
```

Tests use a temp database and the real `../state/jaw_state` store when
present, else the stub in `tests/stub_jaw_state/` (force it with
`JAW_TEST_USE_STUB=1`). They cover stdio and HTTP transports, the full
save → refused automation approval → user approval → packet → checklist
→ submission flow, keyword lists, country-restricted refusal, batch
limits, and the runner hook.

## Licence

MIT. See `../LICENSE`.
