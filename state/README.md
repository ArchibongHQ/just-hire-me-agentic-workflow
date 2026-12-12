# State store

One SQLite file holds all workflow state. Python 3.12, standard
library only. No server, no account, nothing to install.

## Use

```python
from jaw_state import Store

store = Store("jobs.db")        # or set JAW_DB_PATH and call Store()
store.init_db()                 # migrations; safe to call every start
store.seed_defaults()           # whitelist, blacklist, mode, salary table
```

`Store()` with no path reads the `JAW_DB_PATH` environment variable,
and falls back to `jaw.db` in the working directory. `Store(":memory:")`
gives a throwaway database, which the tests use.

## What is stored

| Table | Holds |
|---|---|
| `settings` | Key-value profile and settings. Values keep their type (text, number, list, object). |
| `jobs` | Every role: company, title, links, posting date, ring, fit, status, stage, eligibility tag, keyword matches, badges with evidence, decision, submission outcome and watchdog fields, description, notes, follow-up date, salary fields. |
| `packets` | Tailored resume, cover letter, ATS score, keywords matched and missing, diff proof (additions, rewordings, removed), requirement-evidence map, status, reviewer notes. |
| `referrals` | Who was asked, at which company, for which role, when, status, outcome. |
| `events` | The activity log. Refusals and decisions land here. |
| `scan_runs` | One row per discovery or email scan, with counts and a one-line summary. |
| `checklist_results` | Each 16-item pre-submission checklist run, per packet, with pass and fail counts. |
| `screening_answers` | Screening questions and answers per role, with knockout flags. |
| `salary_benchmark` | Region by level, floor-target-stretch, with currency and period. |
| `cursors` | Batch cursors, so each pass resumes where the last stopped. |
| `master_files` | Master CV twins as uploaded (PDF and DOCX apart): original bytes, sha256, size, page count, headings, uploaded_at. The file is the design. |
| `packet_files` | The exact CV file each packet uploads: clean filename, format, source, file and master hash lineage, size, pages, headings, design proof, flags, bytes. |
| `submission_evidence` | Immutable evidence per submission, including uploaded CV file hash, size, pages, format, filename, master hash and design proof. |
| `dispatch_tasks` | One dispatch record per approved application. |
| `notification_outbox` | One submission-success alert per evidence record. |

The schema lives in `jaw_state/store.py` as versioned migrations.
`jaw_state/schema.sql` is a readable snapshot of the final schema.
Migrations run once each and are recorded in `schema_migrations`.
Calling `init_db()` again changes nothing.

## Rules the store enforces

- **Automation never approves on its own.** `set_job_status(id,
  "approved", ...)` raises `PermissionError` unless
  `decided_by="user"`. The refusal is logged as an
  `approval_refused` event. Saving a job that arrives already
  approved by automation is refused the same way. The one other
  path is `approve_job_automatic(id, audit)`, which needs the
  automatic-applications toggle ON in Settings plus parameter
  match proof, and writes the audit event itself. The toggle
  ships OFF; seeding and import never turn it on.
- **Packet approval is the user's**, except in Auto mode or under
  the automatic-applications preset, where materials auto-approve
  after role approval.
- **Needs-handoff roles discard.** `discard_job(id, reason)` moves
  a role to the terminal `discarded` status with the reason in the
  tracker fields and history. It cannot be approved, applied, or
  resurrected by a later hunt merge.
- **Dedupe.** `save_job` matches on canonical URL first (tracking
  parameters and fragments stripped), then on company plus title.
  A match merges into the existing row and returns its id with
  `merged` set. Merging never overwrites a decision already made:
  an approved, skipped, applied, or discarded role keeps its status.
- **Rings come from the real posting date.** `assign_ring(date)` gives
  `ring1` under 24 hours, `ring2` at 1-7 days, `ring3` at 8-30 days,
  `stale` over 30 days, and `unknown` when there is no usable date.
  `save_job` fills the ring in when you do not pass one.
- **Eligibility tags** are one of `nigeria`, `emea_africa`, `worldwide`,
  `relocation_sponsorship`, `country_restricted`, `unclear`.
  Substitute your home country for the first tag in your own setup.
- **No secrets in exports.** `export_json` strips any key matching
  password, token, secret, or credential, at any depth. Import strips
  them too. Keep real credentials out of the database in the first
  place; this is a safety net, not a vault.

## API

```python
store.get_setting(key, default=None) / store.set_setting(key, value)
store.get_whitelist() / store.set_whitelist([...])
store.get_blacklist() / store.set_blacklist([...])
store.get_submit_mode() / store.set_submit_mode("packet_review" | "auto")

result = store.save_job({...})   # int id; result.merged says if it merged
job_id, merged = store.save_job({...})   # same thing, unpacked
store.get_job(id)
store.list_jobs(status=None, ring=None)
store.set_job_status(id, status, decided_by)   # approval needs "user"
store.discard_job(id, reason)                  # needs-handoff discard
store.approve_job_automatic(id, audit)         # preset ON + proof only
store.get_automatic_applications()             # OFF by default
store.set_automatic_applications(settings)     # user action only
store.update_job(id, **fields)

packet_id = store.save_packet({...})   # diff_proof dict or diff_* fields
store.get_packet(id)
store.list_packets(job_id=None, status=None)
store.set_packet_status(id, status, decided_by)

store.save_checklist_result(packet_id, items)  # list of {item, passed, detail}
store.latest_checklist(packet_id)

store.add_event(type, message, job_id=None)
store.list_events(limit=50)
store.add_referral({...}) / store.list_referrals()
store.add_scan_run({...}) / store.list_scan_runs()
store.save_screening_answer({...}) / store.list_screening_answers(job_id=...)
store.get_cursor(name) / store.set_cursor(name, value)
store.get_salary_benchmark(region=None)
store.set_salary_benchmark(region, level, currency, period, floor, target, stretch)
store.export_json(path) / store.import_json(path, replace=False)
```

Job statuses: `pending`, `approved`, `skipped`, `filtered`, `applied`,
`discarded`.
Packet statuses: `ready`, `approved`, `submitted`, `rejected`.
Timestamps are stored in UTC as ISO 8601 text. Convert for display.

## Defaults

`seed_defaults()` inserts only what is missing. It never overwrites
your edits. It seeds:

- Whitelist: `["Associate Product Manager"]`. Blacklist: empty.
- Submit mode: `packet_review`.
- Automatic applications: OFF, with editable preset parameters.
  Nobody enables it for the user.
- The salary benchmark: 7 regions by 5 levels, floor-target-stretch.
  Regions are Nigeria, US, UK, EU, UAE, Saudi, and Remote-global.
  Levels are Associate, PM, Senior, Lead/Principal, and Director/VP.
  Approve every floor as a number you would truly accept, then edit
  any cell with `set_salary_benchmark`.

## Move your data

```python
store.export_json("backup.json")
other = Store("new.db")
other.import_json("backup.json")            # merge into existing data
other.import_json("backup.json", replace=True)  # start clean, then import
```

The bundle holds settings, jobs, packets, referrals, events, scan
runs, checklist results, screening answers, the salary benchmark, and
cursors. Approved roles stay approved on import; that is your own
data coming back, not automation approving. Discarded roles stay
discarded. The automatic-applications preset travels, but its ON
state does not: import always lands OFF.

## Tests

From this directory:

```bash
python3 -m unittest discover -s tests -v
```

## Submission evidence and dispatch (schema v5)

`submission_evidence` holds one immutable record per submitted
application: CV and cover letter as sent, screening questions and
answers, salary answer, apply route and URL, timestamp,
confirmation receipt, attempt chain, completeness, missing fields
and a content hash. Triggers refuse update and delete. Recording a
submission without evidence is refused, or labelled incomplete when
the caller explicitly allows it. `backfill_submission_evidence()`
builds records from packets, answers and events where held.
`dispatch_tasks` holds one task and agent record per approved
application, with status, site, wait reason, ETA and attempts.
Exports carry both tables plus an evidence manifest. The voice
sample setting (`get_voice_sample` / `set_voice_sample`) feeds
humanizer voice matching.

## Submission alerts (schema v6)

`notification_outbox` holds one alert per successful submission,
unique on evidence id: status (pending, sent, suppressed, failed),
channel (agent_chat or webhook), the formatted message and tracker
deep link in the payload, suppressed reason, quiet-hours
deferred_until, attempts and last error. Recording evidence with a
confirmation receipt enqueues the alert; no receipt, no alert.
Backfilled, imported and other historical evidence lands
suppressed, as does every submission while alerts are switched
off. `list_pending_notifications()` is the drain,
`mark_notification_sent()` clears a delivered alert, and
`attempt_webhook_delivery()` posts to the configured webhook,
keeping failures pending. Settings live under `submission_alerts`
(ON by default) with `tracker_base_url` and `timezone` alongside.
Exports carry the outbox; imports never re-alert history.
