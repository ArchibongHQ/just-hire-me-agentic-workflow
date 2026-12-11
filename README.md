# Just Hire Me

Just Hire Me is an Agentic Workflow for job hunting: a job-hunting and
application workflow you run with your own AI agent.
It finds fresh jobs, checks fit, tailors your resume and cover letter,
and sends applications only after you approve them.

Maintainer: Peter Archibong (ArchibongHQ)

## Give this repo to your agent

The fastest install: hand this repository to your personal agent —
Claude, Codex or any coding agent, or any always-on agent that can read
files and call tools — and say:

> "Set up Just Hire Me, the agentic workflow in this repo, for me. Start with
> SETUP-FOR-AGENTS.md, follow it step by step, and pause to ask me for
> everything you need."

[SETUP-FOR-AGENTS.md](SETUP-FOR-AGENTS.md) is written for the agent.
It installs the components, initialises state, starts the MCP server,
runs the conformance harness, then pauses to ask you for your master CV,
email access, profile details, keyword lists, salary benchmark, hunt
times, and approval mode. It must never invent any of those, never ask
for a password in chat, and never run the first hunt until you confirm.

## What it does

- Hunts for jobs five times a day. Jobs posted in the last 24 hours come first.
- Sorts jobs into three freshness rings. Fresh jobs queue for your approval.
  Older jobs wait in manual browse. Jobs over 30 days old are dropped.
- Scores fit. Filters out wrong-field roles. Keeps a keyword whitelist and blacklist you control.
- Checks country eligibility before any resume work. A "remote" job that
  quietly excludes your country is flagged early, not after you apply.
- Tailors your resume by adding true keywords only. Nothing is ever removed
  from your master resume. Every packet proves it.
- Writes a cover letter in plain words, with real numbers from your own work.
- Runs a 16-item compliance checklist before anything is sent.
  A hard fail means no send. The card says exactly what failed.
- Sends applications on external company pages only. Never inside LinkedIn.
- Tracks referrals, follow-ups, and every send, with the confirmation wording kept as proof.
- Watches for stuck sends. A send stuck over 4 hours gets checked, then retried once.

## Who it is for

- Job seekers who apply to many roles and want quality kept high.
- Product managers first. The rules are written for product roles.
  Other fields can adapt the fit scoring and keyword lists.
- People who use an always-on AI agent and want it to do the legwork,
  while every approval stays with them.

## Honest requirements

Read this before you start. No part of it is optional fine print.

- You need an AI agent that can: read your email alerts, browse the web,
  fill forms and upload files, run on a schedule, and call tools or APIs.
  If your agent cannot do one of these, that part of the workflow
  runs reduced or not at all. SETUP-AGENTS.md says what each agent family needs.
- The reference build runs inside Muse as a Space. It uses Muse services:
  model inference, connected Gmail, browser agents, schedules, and its database.
  That code does not run outside Muse. This package is the portable
  counterpart: state store, MCP server, browser runner, email lane,
  conformance harness, and export/import, plus the spec and manuals.
  A Muse Space itself does not move between users; it is recreated from
  SETUP-MUSE.md and filled from an exported bundle. See export/README.md.
- You approve every role. Automation never approves. There is no setting that changes this.
- LinkedIn is hunt-only. The workflow finds jobs there. It never applies there.
- No CAPTCHA is ever solved or bypassed. No portal account is ever created for you.
  If a site blocks the agent, you get the exact block and the next step.
- Salary answers come from a benchmark table you approve and can edit.
  The defaults ship with their evidence note. Check every floor.
  An employer may treat the low end as the number you would accept.

## Install paths

1. **Give it to your agent.** SETUP-FOR-AGENTS.md, as above. Recommended.
2. **Muse users.** Follow SETUP-MUSE.md. Create the Space from this spec,
   connect Gmail, upload your master resume, set your lists and benchmark,
   create the schedules, run the first-run checklist.
3. **Other agents, by hand.** Follow SETUP-AGENTS.md for your agent family,
   AGENT-MANUAL.md for how the agent must behave,
   and ACTION-API.md for the tool contract it drives.
4. **Rules.** RULEBOOK.md holds every standing rule in one place.
   If a setup step and the rulebook disagree, the rulebook wins.

## Components

| Folder | What it is |
|---|---|
| `state/` | Portable state store (`jaw_state`): jobs, packets, profile, referrals, events, cursors, benchmark. |
| `mcp-server/` | MCP server (Python standard library, stdio + Streamable HTTP) exposing the ACTION-API tools. User-only tools need a user token plus `user_initiated=true`. |
| `runner/` | Browser submission runner (Playwright): form fill and upload on external apply pages only. |
| `email/` | Email lane: IMAP alert scan and confirmation checks, configured by environment. |
| `conformance/` | Mock MCP client harness plus one install-test script per agent family. |
| `export/` | Secret-free JSON bundle export/import, with a template bundle. |

## Test status, honestly

- The conformance harness runs the full safety script against the MCP
  server with fictional data. Run it yourself:
  `python3 conformance/run_conformance.py --http-port 8765`.
- Per-agent install tests (`conformance/per-agent/`) are UNTESTED for
  every family until a human with an account runs one and records the
  result. SETUP-AGENTS.md carries the status table. No family is claimed
  proven on the strength of this package alone.

## Files in this package

- `README.md` — this file.
- `SETUP-FOR-AGENTS.md` — give this repo to your agent; it sets up the rest.
- `AGENT-MANUAL.md` — how any agent runs the workflow, day to day.
- `ACTION-API.md` — the typed action contract, plus the MCP server spec.
- `SETUP-MUSE.md` — step-by-step setup inside Muse.
- `SETUP-AGENTS.md` — setup per agent family, with honest capability notes.
- `RULEBOOK.md` — every standing rule, generic, no personal data.
- `PACKAGING-PLAN.md` — what is ready now, what still needs building.
- `state/`, `mcp-server/`, `runner/`, `email/` — the portable components.
- `conformance/` — install-test harness and per-agent scripts.
- `export/` — bundle export/import and template.
- `LICENSE` — MIT.

## Licence

MIT. See LICENSE. Use it, fork it, change it. Keep the copyright notice.
