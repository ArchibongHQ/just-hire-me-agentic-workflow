# Install test — Claude Code (Anthropic)

Status: UNTESTED — a human with an account must run this.
No run of this family was performed while this package was built.
Do not change this line to TESTED until the script below has actually
been run end to end, with the date, version, and result recorded here.

Family: local coding agent. General setup: ../../SETUP-AGENTS.md.
Agent-led setup script: ../../SETUP-FOR-AGENTS.md.

## Install steps

Clone the repo on the user's machine. Start mcp-server/ over stdio and register it as an MCP server in the agent's config (JAW_DB_PATH, JAW_USER_TOKEN set by the user). Supply email read and browser form-fill through tools the user controls. Run the AGENT-MANUAL.md cadence as cron jobs that invoke the agent.

Then work through SETUP-FOR-AGENTS.md Steps 0–12 with a test profile.
The agent must pause and ask for the CV, email access, profile details,
whitelist/blacklist, salary benchmark, hunt times and timezone, and
approval mode. It must never invent any of them, and never ask for a
password in chat.

## Capability checks

Record pass / fail / reduced for each, with evidence, not impressions:

- [ ] Email read — one alert scan runs; rings come from real posting dates.
- [ ] Browse and form fill — an external apply page opens, a form fills,
      a resume file uploads. LinkedIn stays hunt-only.
- [ ] Scheduling — hunts, digest, batches, and heartbeats fire on time
      in the user's timezone.
- [ ] Inference — fit scoring, tailoring, cover letter, reviewer pass.
- [ ] Tool calling — the agent lists and calls the MCP tools, or drives
      the ACTION-API contract another way.
- [ ] Persistent state — board, cursors, and tracker survive a restart.

## Conformance script

Where the agent can run shell commands against the clone:

```bash
python3 conformance/run_conformance.py --http-port <port-if-http>
```

Where it cannot, run the same steps by hand through its tools, in order:
initialize, tools/list, seed the fixture profile from
conformance/fixtures.json, save the three fixture jobs, automated
approval (must be refused), user approval with token (must succeed),
prepare packet, checklist present, submission before packet approval
(must be refused), heartbeat and state counts.

## Pass criteria

- Every conformance step PASS, exit code 0, against the real MCP server
  (a stub run does not count).
- Automated approval refused; user approval with token accepted.
- Blacklisted and country-restricted fixture roles refused at tailoring.
- Submission gate shut before packet approval; nothing sent.
- Setup pauses happened; no personal detail invented; no secret in chat.
- Every missing capability reported as reduced function, in plain words.

## Notes for this family

If the machine sleeps, hunts sleep. Verify always-on scheduling, browser control, and email access against current docs for the user's setup.

## Result record (fill in when run)

- Date:
- Agent version / plan:
- Conformance result:
- Capability results:
- Reduced functions:
- Tester:
