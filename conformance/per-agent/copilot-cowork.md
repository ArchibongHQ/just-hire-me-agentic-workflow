# Install test — Microsoft 365 Copilot Cowork

Status: UNTESTED — a human with an account must run this.
No run of this family was performed while this package was built.
Do not change this line to TESTED until the script below has actually
been run end to end, with the date, version, and result recorded here.

Family: hosted workplace agent. General setup: ../../SETUP-AGENTS.md.
Agent-led setup script: ../../SETUP-FOR-AGENTS.md.

## Install steps

Give the agent this repository and SETUP-FOR-AGENTS.md. Email lane through the Microsoft mailbox where tenant policy allows; job alerts must land in that mailbox or the lane is empty. Connect mcp-server/ over Streamable HTTP if custom tools are allowed in the tenant.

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

Tenant policy may block external browsing, uploads, or custom tools. Policy limits are capability limits; report them as such.

## Result record (fill in when run)

- Date:
- Agent version / plan:
- Conformance result:
- Capability results:
- Reduced functions:
- Tester:
