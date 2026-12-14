# Local web UI

Screens for Just Hire Me on your own machine. No account, no cloud.
Python standard library only, nothing to install.

## Run

```sh
JAW_DB_PATH=~/just-hire-me.db JAW_USER_TOKEN='choose-a-long-token' \
  python3 ui/server.py
# open http://127.0.0.1:8766
```

Try it with fictional data first:

```sh
JAW_DB_PATH=/tmp/demo.db python3 ui/seed_demo.py
JAW_DB_PATH=/tmp/demo.db JAW_USER_TOKEN=demo python3 ui/server.py
```

## Tabs

- **Review**: roles waiting for your decision, in freshness rings.
  Fit score, eligibility tag, YC and recently-funded badges,
  whitelist badge. Approve or skip one by one, move manual-browse
  roles to the queue one at a time, or Approve All the auto-queue
  (Ring 1 and Ring 2 only; manual browse and blacklisted roles are
  never bulk-approved).
- **Pipeline**: awaiting tailoring, ready, checklist-blocked,
  blocked, applied, and discarded (needs handoff) counts. Discarded
  roles show their reason, sit out of every active count, and offer
  no approve action. Packet cards show ATS score,
  the requirement-evidence map, the "Removed from master: nothing"
  diff proof, checklist results, and the salary pick with its source.
- **Instrument**: key numbers with reconciliation, activity stream
  per source and agent, claims graph with table fallback, provider
  routing (rules-only banner, allowlist, secrets never rendered),
  delta digest, follow-ups, immutable transition log. Ctrl+K opens
  the command palette with safety classes; it navigates and reads,
  never executes a change. Live updates use server-sent events and
  need the unlocked session; locked, the stream stays off.
- **Providers**: capability table with connect links and free
  allowances, Top 10 strong fits and best paying tables from stored
  jobs, percentile salary card, exec cards, and outreach drafts.
  Read-only and spends nothing: provider fetches run through the
  MCP provider tools, where a paid/quota-exhausted/unconnected tier
  pivots to the next free/default adapter instead of stalling.
  Tables stack at phone width; no sideways scroll.
- **Referrals**: exec cards (ownership confidence, do-not-contact
  state), outreach draft view, tracker and drafts. You send every
  message yourself; nothing sends from here.
- **Tracker**: every role in one scrollable detailed table (connections, cover letter, resume variant/upload/form, salary range, status pill, latest word, contact, SHADE, priority, flag, plus fit, ring, ATS, eligibility, source, follow-up), editable human fields, CSV and JSON export with every column. Submission alerts deep-link here (`/tracker?job=<id>#evidence-<evidence_id>`): pagination jumps to the row, row and card highlight, evidence panel opens.
- **Settings**: profile and master resume, master CV file card
  (PDF/DOCX twins with size, pages and hash, upload and download,
  text fallback consent OFF by default), keyword whitelist and
  blacklist, packet mode (approve each, or Auto after role approval),
  automatic applications (toggle OFF by default, confirm tick to
  turn on, preset parameters editable), submission alerts (ON by
  default; channel, webhook URL, quiet hours, timezone, tracker
  base URL), hunt times and timezone,
  screening answer bank, and the salary
  benchmark table, with the market percentile benchmark card beside
  floor-target-stretch (own-corpus only on page render, so opening
  Settings spends no provider quota). The benchmark ships as an
  editable example; replace it with your role and region.

## Safety

- Binds `127.0.0.1` by default (`JAW_UI_HOST`, `JAW_UI_PORT` to change).
- Reading needs no token. Every change needs the user token:
  unlock once per browser session. The token stays server-side in
  memory; the cookie holds only a random session id.
- If `JAW_USER_TOKEN` is not set, every change is refused: the same
  rule the MCP server applies to user-only tools. Automation that
  reaches this UI without the token cannot approve anything or turn
  automatic applications on, and refusals are logged as events.

## Tests

```sh
python3 -m unittest discover -s ui/tests -v
```

## Board parity (v0.4.7)

Tabs: Review, Pipeline, Providers, Referrals, Tracker, Settings.
Pipeline and Tracker show movement tiles: applied today, in flight,
dispatched, running, queued, oldest queued age, submittable now,
wait reasons and caps ETA. The tracker keeps the human-detail
columns (connections, cover letter, resume variant, upload and
form, latest word and date, contact, SHADE, priority, flag) plus
evidence and dispatch status. Each tracker row expands to its
immutable submission evidence with a JSON download, and the
evidence manifest downloads from the Tracker header. Settings holds
the automatic-applications toggle and parameters and the voice
sample for humanizer matching.
