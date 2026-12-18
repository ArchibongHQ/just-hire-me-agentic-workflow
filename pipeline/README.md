# Pipeline: submission, follow-up, tracker

Stdlib-only Python package for the submission half of the workflow:
guarded auto-apply consent, the automatic-applications preset,
handoff discard, queue triage, form preflight, attempt audit trail,
per-user serialization, email applications, tiered submission,
screenshot receipts, actuator guards, retry policy,
follow-up heartbeat, funnel metrics and weekly review, interview
packs, tracker fields/status/next actions, inbox status proposals,
and a Notion-ready export.

Agent-neutral: any coding agent (Claude, Codex, or another) or a plain
script can import it. Python 3.10+. No dependencies. The existing
Playwright runner is untouched; `guards` and `receipts` are additive
helpers a runner may call before navigating, clicking, or finishing.

## Standing rules, enforced in code

- **Approval gate.** Default is L1 approve-each with automatic
  applications OFF. Nobody enables the toggle for the user. ON,
  only preset-fitting roles auto-approve, with parameter match
  proof in the audit record.
- **Handoff discards.** A needs-handoff outcome discards the role:
  out of every active queue, reason kept, never resubmitted, never
  counted in sitting totals, named in the digest.
- **LinkedIn hunt-only.** Any linkedin.com apply URL is denied in
  consent evaluation, preflight, and tier classification.
- **16-item checklist, default-deny.** A missing, partial, or failed
  checklist blocks auto-apply at every level.
- **Drafts only** for follow-ups and thank-you notes; **proposals
  only** for inbox-driven status changes. Sends and status changes
  need the user's explicit approval.

## Autonomy ladder

| Level | Meaning | Gate |
|---|---|---|
| L1 (default) | Approve-each: user approves every role and packet | Auto-apply disabled |
| L2 | Auto-submit roles the user already approved individually | Explicit opt-in + user token + confirmation timestamp, min fit (default 80), checklist. No daily application cap or ceiling |
| L3 | Auto-apply to roles at/above min fit within the opt-in scope | Same as L2; the recorded opt-in is the approval, never inferred |

```python
from pipeline import AutoApplyConsent, evaluate_auto_apply, CHECKLIST_ITEMS

consent = AutoApplyConsent()  # disabled, L1, min fit 60, no daily cap

# Only when the user explicitly opts in (token shown once, hash stored):
consent = AutoApplyConsent.opt_in(
    level="L2", token=user_token, explicit_user_opt_in=True,
    confirmation_timestamp="2026-12-11T12:00:00+00:00")

decision = evaluate_auto_apply(
    consent,
    {"fit_score": 90, "apply_url": "https://boards.greenhouse.io/x",
     "user_approved": True},
    {item: True for item in CHECKLIST_ITEMS},
    presented_token=user_token, submissions_today=0)
decision.allowed, decision.reasons, decision.approval_basis
```

Revoking is always allowed and needs no token:
`consent = consent.revoke()`.

## Modules

| Module | What it does |
|---|---|
| `consent.py` | Consent model, L1/L2/L3 ladder, token hashing, default-deny checklist, `evaluate_auto_apply` |
| `preflight.py` | Form-snapshot blocker detection (required/sensitive/CAPTCHA/auth/vision-only/consent checkbox/salary/upload) and positive-text-only confirmation proof |
| `audit.py` | Append-only, hash-chained attempt trail (JSONL), secret stripping, daily submission count, SQL shape spec |
| `locking.py` | Per-user serialization: thread lock + cross-process file lock, owner-only release, stale reclaim |
| `email_apply.py` | Email application draft builder: body is the full cover letter from the writing builder, subject "Application: <Role> - <Name>" unless the job description dictates one; SMTP send only with user approval + timestamp + token, and refuses a body that fails the cover-letter structure gate (mockable factory) |
| `tiers.py` | Clean/conditional/handoff tier table by ATS host (Workable is clean, like Greenhouse, Lever and Ashby), blocker upgrade to handoff, handoff record packet (dict + markdown) |
| `handoff_discard.py` | Needs-handoff roles discarded, not parked: discard with reason, digest lines, sitting totals that never count discarded, never-resubmit guard |
| `auto_apply.py` | Automatic-applications toggle and preset (DEFAULT OFF): fit, rings, eligibility, whitelist/blacklist, salary floor, country rules, per-site hourly pace (no daily cap), checklist, LinkedIn hunt-only, no duplicates, CAPTCHA stop; parameter match proof and audit record per auto-approval |
| `queue_triage.py` | Mutually exclusive queue counts: submittable now headlines, caps-deferred with 5-per-hour-per-site ETA and cap-free time, knockout awaiting review, writing/eligibility, duplicate, LinkedIn hunt; heal queue covers the ready stage; needs-handoff counted once as discard candidates, discarded excluded everywhere; applied today kept apart from attempts started today; in flight and oldest age per queue |
| `receipts.py` | Screenshot receipt helper + spec: image plus JSON sidecar, failure recorded, never raised |
| `guards.py` | Actuator guards: dangerous-click regex, SSRF guard, monotonic deadline, DOM-ready check |
| `retry.py` | Retry once for transient failures only; never CAPTCHA/login/LinkedIn/checklist/consent/duplicate/user-needed outcomes |
| `followup.py` | Day 7/14 nudges and day 21 close proposal, interview thank-you drafts, drafts only, never sendable as-is |
| `metrics.py` | Funnel aggregation (rates are `None` on zero denominator) and weekly review report |
| `interview.py` | Interview pack from supplied facts only ("Not provided" gaps) and take-home guardrails |
| `tracker.py` | Detailed tracker fields, status vocabulary + transitions, display-status pills, display-row builder (connections, cover letter, resume variant/upload/form, salary range, latest word, contact, SHADE), next-action suggester |
| `inbox.py` | Status proposals from email evidence with verbatim citation; applied only for user-approved proposal ids |
| `notifications.py` | Submission-alert format (company, role, location, submitted time in user timezone, route, fit, confirmation summary, tracker deep link), settings validation, quiet-hours deferral, stdlib webhook sender |
| `export_notion.py` | Notion-ready CSV/JSON export + property schema. Live sync is not configured: it needs the user's own token in a separate adapter |

## Submission flow (how the pieces compose)

1. Classify the apply URL (`tiers.classify_submission`). A handoff
   outcome discards the role (`handoff_discard`); the handoff packet
   is the kept record, not a manual queue.
2. Take the per-user lock (`locking.user_serialization_lock` and/or
   `FileUserLock`) so one user never submits twice at once.
3. Evaluate consent (`consent.evaluate_auto_apply`). There is no
   daily application cap, so no daily count gates the send. Denied
   means stop and name the reasons.
4. Guard the actuator (`guards.assert_safe_url`, `Deadline`,
   `assert_dom_ready`, `assert_safe_click` per click).
5. Preflight the form snapshot (`preflight.preflight_form`). Any
   blocker upgrades to handoff, which discards the role with its
   reason; never guess an answer.
6. Submit via the runner or the token-gated email send. Record proof:
   verbatim confirmation text (`preflight.verify_confirmation`) and a
   screenshot receipt (`receipts.capture_receipt`).
7. Append the attempt to the audit trail whatever happened, and ask
   `retry.decide_retry` before any second attempt (once, transient
   only, never CAPTCHA).

## Honest limits

- Preflight reads a snapshot; a page can change after it. Re-check
  close to submit time.
- The SSRF guard checks literal IPs always and DNS only when a
  resolver is supplied; redirects must be re-checked by the runner.
- Screenshot receipts can contain personal form data. Keep them in a
  private data directory; this package never uploads them.
- The audit trail is tamper-evident, not tamper-proof: anyone with
  file access can rewrite the whole chain.
- Notion export is import-ready files, not live sync.

## Tests

```bash
python3 -m unittest discover pipeline/tests -v
```

Tests use fixtures and a mock SMTP factory only. Nothing contacts a
network, a real employer, or a real mailbox.

## Evidence and dispatch (v0.4.7)

`dispatch.py` plans one agent per application. Every approved role
creates its own dispatch record in the state store. Concurrency is
governed by a CPU and load cap, each site takes at most 5 starts per
hour, and dispatched, running and queued are reported apart with
wait reasons and ETA. Batch claiming in `throughput.py` is retired;
its queue metrics remain for movement tiles. Submission evidence
lives in the state store, immutable, and the runner returns an
evidence payload per send.
