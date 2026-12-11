# Setup per Agent Family

The workflow is agent-agnostic. The rules do not change per agent.
What changes is which capabilities the agent supplies itself,
and which parts run reduced when a capability is missing.

## Capabilities the workflow needs

1. **Email read** — scan job alerts, follow links, check confirmations.
2. **Web browse and form fill** — open apply pages, fill forms, upload files.
3. **Scheduling** — run hunts, batches, digests, and heartbeats on time.
4. **Model inference** — fit scoring, tailoring, cover letters, reviewer pass.
5. **Tool calling** — drive the action contract in ACTION-API.md,
   directly or through the MCP spec.
6. **Persistent state** — board data, cursors, tracker, activity log.
   In the reference build this is the Space database.
   Elsewhere it is whatever store the implementation provides.

Missing capability means reduced function, stated plainly:
- No email read: no alert lane, no confirmation checks. Discovery still runs.
- No form fill: packets are prepared and downloadable. The user sends by hand.
- No scheduling: everything runs when the user asks. Freshness advantage shrinks.
- No tool calling: the agent follows AGENT-MANUAL.md by hand against
  whatever board or files exist. Slow, but the rules still hold.

Product features change often. Where this file is unsure, it says
"verify against current docs" and states the capability requirement instead.
Do not treat a requirement as proof the product has the feature.

## Muse (Meta) — native

The reference build. The board is a Muse Space.
Model inference, connected Gmail, browser submission agents,
schedules, and the database are Muse services.
Setup: SETUP-MUSE.md, start to finish. Nothing runs reduced.

## Claude Code (Anthropic)

A coding agent. Strong at tool calling, files, and scheduled work
on the user's own machine, subject to how it is hosted.
Verify against current docs for: always-on scheduling, browser control,
and email access in your setup.

Setup shape:
- Connect the shipped MCP server in `mcp-server/` (stdio), backed by `state/`.
- Supply email read and browser form-fill through tools you control.
- Run the cadence from AGENT-MANUAL.md as cron jobs that invoke the agent.
- State lives in your implementation's store, not in chat history.

Reduced notes: if the machine sleeps, hunts sleep. Freshness is the cost.
Form filling depends entirely on the browser tool you attach.

## OpenClaw and Hermes — self-hosted

Self-hosted always-on agents. The natural fit after Muse:
your machine, your tools, your data.
Verify against current docs for: MCP client support, browser automation,
email connectors, and scheduler behaviour in your version.

Setup shape:
- Connect the shipped MCP server in `mcp-server/` (Streamable HTTP or stdio), backed by `state/`.
- Wire email read and a real browser with file upload.
- Create the six schedule groups from AGENT-MANUAL.md.
- Keep the user-only action guard in the server, not in prompts.

Reduced notes: you own uptime, updates, and credential storage.
Secrets live in your vault or environment, never in the package files.

## Dots (OpenAI)

An always-on agent. Verify against current docs for: scheduled runs,
email access, web browsing with form fill and upload,
and custom tool or MCP support.

Setup shape:
- If custom tools or MCP are supported: connect the action contract
  and run the full cadence.
- If not: give the agent AGENT-MANUAL.md and RULEBOOK.md as standing
  instructions, and drive the board through whatever interface exists.

Reduced notes: without form fill and upload, sending is manual.
Without scheduling, hunts run when asked. Say so in every report.

## Claude Duet (Anthropic)

An always-on agent alongside the coding line.
Verify against current docs for: scheduling, email, browsing,
form fill, and tool/MCP support in your plan.

Setup shape: same as Dots. MCP if supported, manual contract if not.
Reduced notes: same capability table applies. Missing form fill
means prepared packets and manual sends.

## Gemini Spark (Google)

Built for Google users across Gmail, Calendar, and Docs.
That shape suits the email lane. Verify against current docs for:
scheduled agent runs, web form fill with upload, and custom tool support.

Setup shape:
- Email scan and confirmation checks through the Google account,
  where the product allows agent access.
- Discovery, tailoring, and reporting as agent tasks on the cadence.
- Sending needs a browser that can fill forms and upload files.
  Verify that capability before promising automated sends.

Reduced notes: strong inbox, uncertain form fill.
Plan for manual sends until form fill is proven on a real application.

## Grok Bot (xAI)

An always-on agent. Verify against current docs for: scheduling,
email access, browsing with form fill, and tool/MCP support.

Setup shape: MCP or action API if supported; manual contract otherwise.
Reduced notes: capability table applies in full.
No email access means no alert lane and no watchdog confirmation check.

## Instinct

A text-first personal agent. Verify against current docs for:
scheduling, email, browsing, file handling, and tool support.

Setup shape: standing instructions from AGENT-MANUAL.md and RULEBOOK.md,
reports by message, board driven through any interface it can reach.
Reduced notes: text-first likely means no form fill or upload.
Expect hunting, scoring, drafting, and reporting to work;
sending stays with the user. Verify before assuming more.

## Hark Pro

Focused on browsing the web. That suits discovery and apply pages.
Verify against current docs for: scheduling, email access,
form fill with file upload, and tool/MCP support.

Setup shape:
- Discovery and posting-date checks through its browsing.
- Apply-page work only after the checklist passes and the user approved.
- Email lane and schedules from another tool if Hark Pro lacks them.

Reduced notes: browsing strength does not imply email or scheduling.
A hunt that cannot run at 06:00 is not a 06:00 hunt. State the real cadence.

## Microsoft 365 Copilot Cowork

Built for Microsoft Teams workflows. Verify against current docs for:
scheduled agent runs, mailbox access scope, web form fill,
and custom tool or MCP support in your tenant.

Setup shape:
- Email lane through the Microsoft mailbox where policy allows.
  Job alerts must land in that mailbox, or the lane is empty.
- Reports into Teams if that is where the user reads.
- Sending needs proven form fill and upload. Verify on a test application.

Reduced notes: tenant policy may block external browsing, uploads,
or custom tools. Policy limits are capability limits. Report them as such.

## AGY

Grouped in recent agent comparisons. Verify against current docs for
everything: scheduling, email, browsing, form fill, tools, state.
This package asserts nothing about AGY's features.

Setup shape: run the capability table top to bottom.
Connect what exists. Mark what is missing as reduced function.
Reduced notes: until verified, assume manual sends and asked-for hunts.

## Install-test status per family

One script per family lives in `conformance/per-agent/`: install steps,
capability checks, the conformance run, and pass criteria.
Status is honest: a family is TESTED only after a human with an account
ran its script end to end and recorded the result in that file.
As shipped, every family is UNTESTED. The conformance harness itself
is runnable today against the MCP server with fictional data:
`python3 conformance/run_conformance.py --http-port 8765`.

| Family | Script | Status |
|---|---|---|
| Muse (Meta) | `conformance/per-agent/muse.md` | UNTESTED — reference build exists; this script not yet run and recorded |
| Claude Code | `conformance/per-agent/claude-code.md` | UNTESTED — human with an account must run it |
| OpenClaw | `conformance/per-agent/openclaw.md` | UNTESTED — human with an account must run it |
| Hermes | `conformance/per-agent/hermes.md` | UNTESTED — human with an account must run it |
| Dots | `conformance/per-agent/dots.md` | UNTESTED — hosted product, no account available to the builders |
| Claude Duet | `conformance/per-agent/claude-duet.md` | UNTESTED — hosted product, no account available to the builders |
| Gemini Spark | `conformance/per-agent/gemini-spark.md` | UNTESTED — hosted product, no account available to the builders |
| Grok Bot | `conformance/per-agent/grok-bot.md` | UNTESTED — hosted product, no account available to the builders |
| Instinct | `conformance/per-agent/instinct.md` | UNTESTED — hosted product, no account available to the builders |
| Hark Pro | `conformance/per-agent/hark-pro.md` | UNTESTED — hosted product, no account available to the builders |
| Copilot Cowork | `conformance/per-agent/copilot-cowork.md` | UNTESTED — hosted product, no account available to the builders |
| AGY | `conformance/per-agent/agy.md` | UNTESTED — hosted product, no account available to the builders |

Agent-led setup for every family: SETUP-FOR-AGENTS.md.

## The board, for every family

Whichever agent drives the workflow, the user gets the same screens:
`python3 ui/server.py` serves Review, Pipeline, Referrals, Tracker,
and Settings locally against the same state store. Changes need the
user token. See ui/README.md. This workflow is role- and
location-agnostic; shipped defaults are examples setup replaces.

## Rules that do not bend per agent

- User-only actions stay user-only, enforced in code or server,
  never by prompt politeness.
- LinkedIn stays hunt-only on every agent, including browsing-strong ones.
- No CAPTCHA solving, no account creation, no duplicate sends, on any agent.
- Every report states what ran, what was reduced, and what is unverified.
  An agent that hides a missing capability breaks the workflow's trust.
