# Setup for Agents: read this first

You are a personal AI agent. Your user gave you this repository and asked
you to set up Just Hire Me (the Agentic Workflow in this
repository) for them.

Set it up end to end. Pause and ask for what you need.
Never invent, guess, or assume any personal detail.
Nothing hunts, tailors, or sends until your user confirms the setup.

This file is the setup script. README.md says what the workflow is.
RULEBOOK.md is the law. AGENT-MANUAL.md is the daily practice.
ACTION-API.md is the tool contract. If any step here clashes with
RULEBOOK.md, the rulebook wins. Tell your user about the clash.

## Rules for the whole setup

1. **Verify each step before moving on.** Run the check. Show the result.
   A step you did not check is not done.
2. **Report plainly.** Short sentences. What you did, what passed,
   what is blocked, what you need next. No filler.
3. **Never ask for a password, token, or secret in chat.**
   Secrets go in through the secure path your platform provides:
   a connect flow, a vault, an environment variable the user sets,
   or a config file the user edits themselves. You may name the variable.
   You never receive, print, store, or commit its value.
4. **Never invent personal data.** Not a name, email, phone, salary floor,
   keyword list, timezone, or hunt time. If the user has not said it,
   you do not have it. Ask.
5. **Approval stays with the user.** You never approve a role or a
   packet, and you never turn automatic applications on for the
   user. The toggle ships OFF; only the user switches it on.
   Not during setup, not to "test the flow", not ever. The conformance
   harness tests the refusal with fictional data. That is the only test.
6. **Reduced function is stated, never hidden.** If your platform lacks
   email read, form fill, scheduling, tool calling, or persistent state,
   say which part runs reduced and what that means, before you finish.

## Step 0: Read before you touch anything

Read these files in full, in this order:

1. `README.md`
2. `RULEBOOK.md`
3. `AGENT-MANUAL.md`
4. `ACTION-API.md`
5. `SETUP-AGENTS.md`: find your own family; note its test status.
6. `conformance/per-agent/<your-family>.md` if it exists.

Check: tell your user, in five lines or fewer, what the workflow does,
what it never does, and which capabilities your platform has or lacks
(email read, browse and form fill with upload, scheduling, inference,
tool calling, persistent state). Wait for them to say continue.

## Step 1: Install dependencies

From a fresh clone, in the repository root:

- Python 3.11 or newer for `state/`, `mcp-server/`, `email/`,
  `conformance/`, and `export/`. These use the standard library only,
  unless a component README in this repo says otherwise. Read it first.
- The browser runner in `runner/` needs its documented runtime
  (Playwright and a browser build). Follow `runner/`'s own README.
  If you cannot install a browser, say so now: packets will be prepared
  and the user will send by hand until a runner exists.

Check: print the Python version and each component's version or
`--help` output. Report anything that failed to install, with the error.

## Step 1b: Install the humanizer skill

Humanizer plus unslop gate every writing path. Install the skill
from https://github.com/blader/humanizer into your skills folder:

- Run `python3 tools/install_humanizer.py`. The default target is
  `~/workspace/custom-skills/humanizer/SKILL.md`. For another agent,
  pass `--target <your skills folder>/humanizer` or set
  `JAW_SKILLS_DIR`.
- Verify presence: `python3 tools/install_humanizer.py --verify-only`
  must report the skill present, or the install manifest
  (`.installed.json` beside it) must say `installed` or
  `already_present_offline`.
- Offline fallback, labelled: if the download fails, the installer
  writes `FALLBACK.md` naming the failure. That file is not the
  skill. The bundled writing gate still runs on every path
  (26-pattern coverage in `writing/jaw_writing/style.py`), so setup
  continues, you tell the user the skill download is pending, and
  you re-run the installer when online. Never present the fallback
  as the skill.
- The skill removes AI writing patterns and matches a user voice
  sample. No detector outcome is promised, by the skill or by you.

Check: show the manifest status and the verified skill path, or the
labelled fallback and the retry plan.

## Step 2: Initialise the state store

- Create the state database at a path the user can find and back up.
  Default: `state/jaw.db` in the clone, or the path the state README names.
- Seed the defaults (`seed_defaults`): whitelist seeded with one
  EXAMPLE title ("Associate Product Manager"), blacklist empty,
  packet-review mode, and a salary benchmark EXAMPLE table. This
  workflow is role- and location-agnostic: any role, any location.
  Every shipped default is a starting example you replace with the
  user's own in Steps 7 to 9. Never treat an example as the user's
  answer.
- Confirm the database file is git-ignored. State holds personal data.
  It is never committed.

Check: the store opens, defaults are present, and a board read returns
zero jobs. Show the counts.

## Step 3: Start the MCP server

- Start `mcp-server/` over stdio for a local agent, or Streamable HTTP
  for a hosted one. Environment: `JAW_DB_PATH` (the Step 2 database),
  `JAW_USER_TOKEN` (set by the user through the secure path, see rule 3;
  if it is unset, user-only tools must refuse everything), and
  `JAW_HTTP_PORT` if HTTP is used.
- Connect yourself as an MCP client and list the tools.

Check: `tools/list` returns the ACTION-API tools. Name any missing tool.
Do not work around a missing user-only guard in prompts. The guard lives
in the server, or setup stops here.

## Step 3b: Pause. Connect data providers (optional, never blocks)

Provider connection is a generalised step, not a gate. The hunt
runs on free defaults with zero accounts; each connected provider
adds a better tier. Spend never stalls the hunt: a paid,
quota-exhausted or unconnected provider pivots to the next
free/default adapter, and results name the tier that served.

1. Call `provider_capabilities`. Show your user the table: what is
   connected, each missing provider's connect link, its free
   allowance, and what it adds.
2. Ask exactly:

> "The hunt works with no data accounts: keyless feeds, your own
> posting corpus, and stored jobs. Two free accounts add the most:
> Hirebase (1,000 jobs + 5 salary benchmarks a month, no card) and
> Hunter (50 email credits a month). Firecrawl is the
> zero-new-accounts alternative: one key, 1,000 free credits a
> month, reaching jobs, people and post providers through
> Alexandria. Want to connect any of these now, or start free and
> connect later? Never paste a key here. I will name where it goes
> securely."

3. For each provider the user chooses, give the connect link and
   the environment variable name. The user creates the account and
   stores the key through the secure path (vault / connect flow /
   their own environment). You never receive, print, or store it:
   - Hirebase: https://www.hirebase.org/pricing → `HIREBASE_API_KEY`
   - Hunter: https://hunter.io/users/sign_up → `HUNTER_API_KEY`
   - Firecrawl (plugin/jobtools route, one harness option):
     https://alexandria.firecrawl.dev/go/jobtools →
     `FIRECRAWL_API_KEY`
   - Optional later: Apollo (`APOLLO_API_KEY`), Apify
     (`APIFY_API_KEY`), BlitzAPI (`BLITZAPI_API_KEY`), connect
     links are in the capability table.
4. Budget caps: paid spend defaults to zero and stays there unless
   the user approves it. If they connect a credit provider
   (Firecrawl), ask whether to set `JAW_PROVIDER_FREE_CREDIT_CAP`
   (for example 100) so free-tier credits may be spent with
   per-call reporting. Paid caps (`JAW_PROVIDER_PAID_CREDIT_CAP`,
   `JAW_PROVIDER_PAID_CENT_CAP`) are set only on explicit approval.
   Caps live in the server environment, never in a tool call.
5. Re-run `provider_capabilities` and show what changed. A provider
   the user skips is recorded as skipped, with its connect link
   kept for later. Setup continues either way.

Check: the capability table is shown, chosen providers read
connected, skipped ones are named, and the budget caps are stated
in plain numbers.

## Step 4: Run the conformance harness

```bash
python3 conformance/run_conformance.py --http-port <port-if-http>
```

The harness uses fictional data only. It proves: initialize, tools/list,
profile seeding, saving whitelisted / blacklisted / country-restricted
roles, automated approval refused, user approval with token accepted,
packet preparation, checklist presence, submission gate shut before
packet approval, heartbeat and state counts.

Check: every step prints PASS, exit code 0. Paste the summary line to
your user. If the harness says it ran against the stub server, setup is
not proven, say so plainly and stop until the real server runs.
Any FAIL: fix the cause, re-run, report what broke and what changed.
Do not proceed to personal data on a failing harness.

## Step 5: Pause. Ask for the master CV

Ask exactly:

> "Please share your master CV file as PDF and Word (DOCX) if you
> have both, or paste its full text. Your file is the design: every
> application uploads that file with words edited inside it, never a
> plain re-render. Nothing is ever removed from it, so it must be
> complete and true."

- Import each twin (`import_resume_file` with content_base64, or
  `set_master_file`). The bytes store as the master design with
  hash, size and pages; check `get_master_file_status` and read the
  twin status back. A PDF-only master uploads unchanged with
  keywords in the cover letter and answers, so ask for the DOCX
  twin for in-file tailoring. Read back what was extracted: name,
  email, phone, LinkedIn, location, and the full text.
- Text only, no file: say plainly that packets then need the user
  consent setting allow_text_fallback (Settings, default OFF) for a
  labelled text fallback. Only the user turns it on.
- Ask the user to confirm or correct every field. Fix extraction errors
  with the user's words, never your guess.
- If a field is missing, leave it empty and list it as missing.

Check: "has master resume" is true, master file status names the
twins held, and the user has confirmed the text.

## Step 6: Pause. Ask how email access works

Ask exactly:

> "Job alerts and confirmations arrive by email. How should I read that
> mailbox: a connected Gmail account, another connected mailbox, or IMAP
> with an app password? Do not paste any password here. I will tell you
> where to enter it securely."

- Connected mailbox: have the user complete the platform connect flow.
  Confirm job alerts actually land in that mailbox.
- IMAP: give the user the environment variable names from `email/`'s
  README (host, port, username, app-password variable). The user sets
  them in the secure store or their own shell. You verify by running one
  scan, never by seeing the password.
- No email access: say plainly that the alert lane and confirmation
  checks will not run. Discovery still runs. Record the choice.

Check: one email scan runs and either saves roles or honestly reports
none found. Rings come from real posting dates, never alert dates.

## Step 7: Pause. Ask for profile details

Ask exactly, one message, and wait for the answers:

> "Please confirm your profile details, exactly as they should appear on
> applications:
> 1. Full name
> 2. Email address for applications
> 3. Phone number, with country code
> 4. LinkedIn profile URL
> 5. Current city and country
> 6. Relocation stance: remote only, open to relocation, or both?
>    Any limits?
> 7. Work authorisation: where are you authorised to work now?
>    Where would you need sponsorship?
> 8. Are you open to remote contractor or employer-of-record roles?
> 9. What role family are you hunting (for example nursing, sales,
>    engineering, design, operations, product)? Which titles, at
>    which levels?
> 10. Which locations: your home country, regions you can work in,
>     places you would relocate to?
> 11. Optional: paste 2 to 3 paragraphs of your own writing. The
>     humanizer matches your voice in packets, cover letters,
>     answers and outreach. Skip it and plain writing rules apply."

Save the answers verbatim (`update_profile`, answer bank). Save a voice sample with `set_voice_sample` or Settings. Read them
back. Anything unanswered stays empty and is listed as missing.
Never fill a gap from the CV, a web search, or a guess without asking.

Check: the user confirms the read-back, field by field.

## Step 8: Pause. Ask for whitelist and blacklist

Ask exactly:

> "The whitelist ships with one example title, 'Associate Product
> Manager'. That is only an example. We replace it with your role
> family's titles. A whitelisted title always reaches your review
> queue. The blacklist ships empty; a blacklisted title is filtered
> out, and blacklist beats whitelist. Which titles or terms do you
> always want to see, and which do you never want to see?"

Save both lists. Saving re-checks the whole board; report any moves.

Check: read both lists back to the user. They confirm, or edit.

## Step 9: Pause. Confirm the salary benchmark

Show the full benchmark table (defaults are in SETUP-MUSE.md, Step 7,
with their evidence note). Then ask exactly:

> "These are the default salary floors, targets, and stretch figures by
> region and level. An employer may treat the low end as the number you
> would accept, so every floor must be a number you would truly accept.
> Which cells should change? Say 'all confirmed' only if every floor is
> true for you."

- Apply the user's edits cell by cell. Never round, convert, or "improve"
  a floor the user set.
- If the user does not confirm, salary questions stop and flag the user
  at send time. Say so.

Check: read back every changed cell and the confirmation, in the user's
own words.

## Step 10: Pause. Ask for hunt times and timezone

Ask exactly:

> "Hunts run five times a day by default: 06:00, 09:00, 12:00, 15:00,
> and 18:00, with a morning digest at 07:30 and heartbeats through the
> day. What timezone are you in, and do those times suit you, or should
> they move?"

Create the schedules from AGENT-MANUAL.md in the user's timezone:
five hunts, morning digest, tailoring dispatch, submission dispatch,
automation cycles, heartbeats. If your platform cannot schedule, say
so: everything runs when asked, and the freshness edge shrinks.

Save the user's timezone as the `timezone` setting. Submission
alerts show the submitted time in that timezone (Africa/Lagos, WAT,
is the default until the user names another).

Check: list every schedule with its next run in the user's timezone.

## Step 11: Pause. Ask for the approval mode

Ask exactly:

> "Two approval modes. Packet-review: you approve every role, then
> approve each tailored packet before it sends. Auto: you approve every
> role, and packets then send without a second approval. Separately,
> automatic applications is a Settings toggle that ships OFF: if you
> turn it on yourself and set preset parameters, fitting roles are
> auto-tailored and applied with an audit record for each. I will
> never turn it on for you. Which packet mode do you want?
> Packet-review is the safe start, with automatic applications OFF."

Save the choice. Never switch it yourself, later or ever.

Check: read the mode back. The user confirms.

## Step 11b: Start the local UI

Start the board screens for the user (ui/README.md):

- `JAW_DB_PATH=<the state database> JAW_USER_TOKEN=<set by the user>
  python3 ui/server.py`, then give the user the local address
  (default http://127.0.0.1:8766).
- Show them Review, Pipeline, Providers, Referrals, Tracker, and Settings.
  Explain the unlock: reading is open, every change needs their
  token, and automation without the token cannot approve anything.
- If the UI cannot run on their machine, say so plainly. Approvals
  then happen through you, with the same token guard.

Check: the user opens the board and sees their profile in Settings.

## Step 11c: Submission alerts. Confirm, then wire the drain

Every successful submission notifies the user: one alert per
submission, sent promptly in chat, hyperlinked to that submission
on the tracker (`/tracker?job=<id>#evidence-<evidence_id>`).
Alerts ship ON, channel agent chat. Ask exactly:

> "Every successful application will send you one alert here,
> linked to that submission on the tracker. That is on by default.
> Do you want quiet hours, when alerts wait until morning, or a
> webhook URL instead of chat alerts? Most people keep chat alerts
> with no quiet hours."

Save what they choose with `update_notification_settings` (MCP) or
Settings, Submission alerts: enabled, channel (`agent_chat` or
`webhook` plus `webhook_url`), `quiet_hours_start` and
`quiet_hours_end` (24h local; quiet hours defer, never drop),
timezone, and `tracker_base_url` set to the address the user
actually opens the board at (default http://localhost:8766). If
the board is reachable at another host or port, the base URL must
match it or alert links will not open.

Then wire the drain into every schedule that can submit. Add this
text to the submission-dispatch and automation-cycle job prompts,
word for word:

> After any submission batch, drain the submission-alert outbox
> (MCP list_pending_notifications, or python3
> tools/notifications.py drain). Send each pending alert to the
> user promptly in chat, one message per submission, exactly as
> formatted with its tracker link. Then mark each one sent
> (mark_notification_sent, or tools/notifications.py mark-sent).
> Never batch alerts into one message. If an alert cannot be
> sent, leave it pending and report that plainly.

Check: `get_notification_settings` (or
`python3 tools/notifications.py settings`) reads back what the
user chose, and `list_pending_notifications` shows zero waiting
before the first hunt. Historical and backfilled submissions never
alert; only new live successes do.

## Step 11d: Wire the daily self-improvement pass

Create one goal-owned daily cron in the user's timezone
(Africa/Lagos for the shipped example), once a day after the last
hunt, with this body:

> Run the Just Hire Me daily self-improvement pass. Call the
> self_improve_run MCP tool with apply_fixes=true (or run
> python3 tools/self_improve.py run --apply-fixes). Read the
> report. If needs_attention is true, or any safe fix was applied,
> or any escalation needs a product decision, send the user the
> report summary with the proposals and the exact decision needed.
> Otherwise write only the one_line_log to the activity log and
> send nothing. Never change approval rules, the
> automatic-applications toggle, the 16-item checklist, or any
> safety rule. Safe fixes inside the documented bounds only.

Rules and bounds live in SELF-IMPROVE.md. Report only when action
or a decision is needed; a quiet day is one log line.

## Step 12: Final report. First hunt only on confirmation

Report, in plain lines:

- Components installed and versions, including the humanizer skill status (installed and verified, or labelled offline fallback with the bundled gate running).
- Conformance result: passes, fails, skips, and whether the real server
  or the stub was tested.
- Profile, lists, benchmark, schedules, and mode as confirmed.
- Providers connected and skipped (with connect links), and the
  budget caps in plain numbers. Paid caps are zero unless the user
  approved spend.
- Anything missing, reduced, or unverified, named plainly.
- Where state lives, and how the user exports it (`export/`).

Then ask exactly:

> "Setup is complete. Shall I run the first hunt now? It only finds and
> reports fresh roles for your approval. It approves, tailors, and sends
> nothing."

Run the first hunt only after the user says yes. Report new roles posted
in the last 24 hours that wait for approval: company, title, place, when
posted, fit summary, apply link. If nothing new arrived, say so in one
line.

## If something breaks during setup

Fix it and move on; do not wait to be asked. Report every fix: what
broke, what you did, what is still open. Two exceptions stop setup cold:
a missing or bypassable user-only approval guard, and any step that
would need a secret in chat. Both go to the user at once, with options.
