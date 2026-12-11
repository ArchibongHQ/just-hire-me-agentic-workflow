# Local web UI

Screens for Just Hire Me on your own machine. No account, no cloud.
Python standard library only — nothing to install.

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

- **Review** — roles waiting for your decision, in freshness rings.
  Fit score, eligibility tag, YC and recently-funded badges,
  whitelist badge. Approve or skip one by one, move manual-browse
  roles to the queue one at a time, or Approve All the auto-queue
  (Ring 1 and Ring 2 only; manual browse and blacklisted roles are
  never bulk-approved).
- **Pipeline** — awaiting tailoring, ready, checklist-blocked,
  needs-your-hand, and applied counts. Packet cards show ATS score,
  the requirement-evidence map, the "Removed from master: nothing"
  diff proof, checklist results, and the salary pick with its source.
- **Referrals** — tracker and drafts. You send every message
  yourself; nothing sends from here.
- **Tracker** — every role, editable fields, CSV and JSON export.
- **Settings** — profile and master resume, keyword whitelist and
  blacklist, packet mode (approve each, or Auto after role approval),
  hunt times and timezone, screening answer bank, and the salary
  benchmark table. The benchmark ships as an editable example;
  replace it with your role and region.

## Safety

- Binds `127.0.0.1` by default (`JAW_UI_HOST`, `JAW_UI_PORT` to change).
- Reading needs no token. Every change needs the user token:
  unlock once per browser session. The token stays server-side in
  memory; the cookie holds only a random session id.
- If `JAW_USER_TOKEN` is not set, every change is refused — the same
  rule the MCP server applies to user-only tools. Automation that
  reaches this UI without the token cannot approve anything, and
  refusals are logged as events.

## Tests

```sh
python3 -m unittest discover -s ui/tests -v
```
