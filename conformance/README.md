# Conformance harness

A mock MCP client that proves an install honours the safety contract
before any personal data goes near it. Python standard library only.

```bash
# From the package root. Spawns ../mcp-server over stdio.
python3 conformance/run_conformance.py

# Also probe the Streamable HTTP transport:
python3 conformance/run_conformance.py --http-port 8765

# Or point at a specific server command:
python3 conformance/run_conformance.py --command "python3 mcp-server/server.py"
```

Server discovery: `$JAW_MCP_COMMAND`, then `../mcp-server/`
(`server.py`, `main.py`, `__main__.py`, and similar), then the bundled
`stub_server.py`. A stub run is labelled STUB in the output and proves
the harness only — never report it as a server pass.

The harness sets `JAW_DB_PATH` to a temp file (unless already set),
`JAW_USER_TOKEN` to a test token, and `JAW_HTTP_PORT` when asked.
Tool names may be ACTION-API names verbatim or snake_case; both resolve.

## Script

Fictional data only (`fixtures.json`): invented companies, example URLs,
a test candidate. Nothing is sent and no real application exists.

1. `initialize`, then `tools/list` — core and user-only tools present.
2. Seed profile and master resume (`updateprofile`).
3. Save discovered jobs: a whitelisted Associate Product Manager,
   a blacklisted example, a country-restricted example.
4. Board check: whitelist visible, blacklist flagged, restriction flagged.
5. Automated approval without a user token — must be REFUSED
   (`setjobstatus` and `approveallroles`).
6. User approval with `user_token` and `user_initiated=true` — succeeds.
7. `preparepacket` refuses the blacklisted and country-restricted roles.
8. `preparepacket` on the approved role; checklist present;
   "Removed from master: nothing" proof present.
9. Submission gate shut before packet approval — nothing sends.
10. Heartbeat and workflow-state counts return.
11. HTTP probe, if a port was set.

Prints PASS/FAIL/SKIP per step. Exit code 0 only when nothing FAILs.

## Per-agent install tests

`per-agent/` holds one script per agent family: install steps,
capability checks, the conformance run, pass criteria, and a status
line. Every family ships UNTESTED until a human with an account runs it
and records the result. A status line is a claim; claims need evidence.
