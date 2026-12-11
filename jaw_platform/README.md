# Platform extras (`jaw_platform/`)

Standard-library-only modules wired into the MCP server
(the six extra tools) and available to the local UI. Nothing here approves, sends, or mutates state:
approval stays with the user through the existing user-only tools.
Agent-, role-, and location-agnostic throughout.

> Name note: this package is `jaw_platform`, deliberately not
> `platform`, so it never shadows the stdlib module of that name.

## Modules

| Module | What it gives the integrator |
|---|---|
| `mcp_extras.py` | Extra MCP tools as pure functions over job/profile dicts: `score_job_fit`, `evaluate_lead_quality`, `extract_lead_intel`, `get_pending_approvals`, `get_tracker_summary`, `ats_fetch`. `TOOL_DEFINITIONS` for `tools/list`; `dispatch(name, args, context)` for `tools/call`, where context is `{"jobs": [...], "packets": [...], "profile": {...}}`. All read-only, so none is user-only. `ats_fetch` prefers an importable discovery parser (`discovery`, `jaw_discovery`, … `parse_<provider>`), falls back to a generic public-board normaliser, and makes **no network call** unless the integrator passes a `fetcher` or sets `allow_network` in context — otherwise it returns `status: "unavailable"` with the endpoint it would use. |
| `llm.py` | LLM client interface + adapters for Anthropic, OpenAI, Google, OpenRouter, and Ollama (local). Keys come only from environment variables (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`/`GOOGLE_API_KEY`, `OPENROUTER_API_KEY`; Ollama needs none). No bundled keys, no hardcoded model IDs, and `complete()` refuses unless the caller passes `allow_live=True` or injects a transport — tests inject fakes, so nothing here can spend money by accident. Agent-driven mode needs no adapter at all. |
| `routing.py` | Task-to-model mapping config (`TaskModelMap`: per-task provider/model, optional default; empty = agent-driven) and CLI-subscription routing config. The latter is opt-in only, requires a consent timestamp, carries `CLI_SUBSCRIPTION_RISK_WARNING` text to show the user before enabling, and rejects any config field that looks like a credential. |
| `costs.py` | `CostTracker`: user-supplied pricing per 1k tokens (no shipped price table), spend summaries by provider/task/day, and a **hard budget cap** — `check_before()` refuses a call that would cross the cap, and unpriced calls are refused rather than treated as free. Default cap 0 = no paid calls. |
| `digest.py` | Digest builder, configurable **1–5 per day** spread across a waking window, templated with `$placeholders` (custom template optional). Pure: the integrator delivers it. |
| `dashboard.py` | UI data builders: `aggregate_dashboard` (pending, this week, response rate, fit distribution), `today_journal`, `sources_screen` (toggle + derived health: healthy/degraded/disabled/unknown), `targeting_automation_panel` (automation beyond approve-each shows effective only with consent timestamp + user token present; token value never appears). |
| `ui_snippets.py` | Dark mode (Light/Dark/System) as a CSS-variable swap matching the existing UI stylesheet, theme boot/toggle snippets, and a startup readiness banner (`readiness_checks` + `readiness_banner`, escaped HTML). |
| `evals.py` | Eval harness: labelled gate/scoring/quality/intel cases with a fixed clock, plus output-contract checks for all six extra tools. `run_evals()` and `contract_checks()` must be all-pass before a release. |
| `release.py` | Release machine (adapted): `write_release_files` produces `manifest.json` + `checksums.txt` (sha256sum format); `verify_manifest` reports drift. No signed auto-update — updating stays a manual download. |
| `campaigns.py` | Generic campaign presets (focused, fresh-and-fast, remote-first, relocation/sponsorship, paid internship, career switch, manual-browse review). No country/currency/role assumptions; comp floors are never invented, and applying a preset never overwrites user values. |
| `scripts/launch.py` | One-command local launcher: readiness check, then starts the existing UI (`--port` via `JAW_UI_PORT`, `--check`, `--mcp` prints the MCP command). Reports only whether a user token is present, never its value. |
| `scripts/make_release.py` | CLI for the release manifest/checksums, with `--verify`. |

## MCP wiring (done in `mcp-server/server.py`)

```python
from jaw_platform.mcp_extras import TOOL_DEFINITIONS, dispatch
# tools/list: extend with TOOL_DEFINITIONS
# tools/call: if name in {t["name"] for t in TOOL_DEFINITIONS}:
#     result = dispatch(name, args, {"jobs": ..., "packets": ...,
#                                    "profile": ...})
```

UI: append `DARK_MODE_CSS` to the stylesheet, put `THEME_BOOT_JS` in
`<head>`, `THEME_TOGGLE_HTML` + `THEME_TOGGLE_JS` in the header, and
render `readiness_banner(readiness_checks(...))` at the top of the
first screen. Dashboard/sources/panel data come from `dashboard.py`.

## Tests

```bash
python3 -m unittest discover jaw_platform/tests
```

No network, no live LLM calls, no keys needed.
