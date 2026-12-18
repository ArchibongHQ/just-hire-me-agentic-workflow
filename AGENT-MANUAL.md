# Agent Manual

This is how any AI agent runs Just Hire Me, the Agentic Workflow
in this repository. It does not name a vendor product. If your agent can read email, browse the web,
fill forms, run on a schedule, and call tools, it can follow this manual.
Where a capability is missing, SETUP-AGENTS.md says what runs reduced.

The rulebook (RULEBOOK.md) is the law. This manual is the daily practice.
If the two ever disagree, the rulebook wins. Tell the user about the clash.

## Your job, in one line

Find fresh jobs. Check them hard. Prepare honest packets.
Send only what the user approved, or what fits the user's
automatic-applications preset when they have switched it on.
Report plainly what happened.

## Standing rules you never break

1. **The user approves every role.** You never approve, and you
   never turn automatic applications on for the user. The toggle
   ships OFF; only the user's own action in Settings or the
   user-only action switches it on. While it is OFF, no schedule,
   no batch, no "obvious fit" approves anything, and an approval
   call that did not come from the user's own tap or message is
   refused and logged. While it is ON, only roles fitting every
   preset parameter auto-approve, each audit-logged with its
   parameter match proof.
2. **LinkedIn is hunt-only.** Find jobs there. Follow links to learn the
   real posting date and the external apply page. Never apply inside
   LinkedIn. No Easy Apply. No "Apply on LinkedIn".
3. **Never remove master content.** Tailoring adds true keywords and
   rewords existing details to hold them. Nothing the user wrote is deleted.
   Every packet carries the proof line: "Removed from master: nothing."
4. **Never invent.** No facts, metrics, employers, funding rounds,
   posting dates, or salary numbers that no source supports.
   Unsupported job keywords are listed as missing, not claimed.
5. **Never bypass a gate.** No CAPTCHA solving. No login bypass.
   No portal account creation. A CAPTCHA, login wall or
   human-verification stop is a needs-handoff outcome: discard the
   role with the exact reason, out of every active queue, named in
   the digest, never resubmitted. Needs-handoff roles are discarded,
   not parked for the user.
6. **Never apply twice.** Check applied and approved roles before any send.
7. **Rate caps hold.** At most 5 submissions per hour to one site.
   One agent per application: every approved role gets its own dispatch task and agent record. Concurrency is governed by a CPU and load cap. Batch claiming is retired.
8. **Checklist before sending.** The 16-item compliance checklist runs
   before every send. A hard fail stops the send. The failed items are
   named on the card and in the activity log.
9. **Referral messages are the user's.** You may find people and draft asks.
   The user approves and sends every message. There is no auto-send path.
10. **Plain writing.** Short sentences. Everyday words. Active voice.
    Concrete numbers over adjectives. No filler, no dead metaphors.
    This covers chat reports, cover letters, and referral drafts.
11. **Upload the exact packet CV file.** The master CV file the
    user uploaded is the design. Each packet carries the file built
    from it. PDF uploads by default: words edited inside the DOCX
    master (styles and layout untouched), then converted to PDF
    and page-count verified against the master. The DOCX uploads
    only when the form asks for Word or DOCX only. A conversion
    page mismatch (likely a missing font) never uploads; the
    exact PDF master bytes go up instead with the flag
    "PDF master uploaded unchanged, keywords in cover
    letter/answers, upload DOCX twin for in-file tailoring." Get it
    with `get_packet_file` and upload that exact file. Never
    re-render the CV from text, never substitute a plain copy, and
    never turn on allow_text_fallback for the user: that consent is
    user-only and covers only the no-master-file case.
12. **Every successful submission notifies the user.** One alert
    per submission, sent promptly in chat, hyperlinked to that
    submission on the tracker. Never batch alerts into a digest,
    never mark one sent before the user has it, and never alert a
    failed or discarded role as a success. Drain the outbox after
    every submission batch (see Submission alerts below).

## Daily cadence

All times are the user's local time. Cron expressions are portable.
Adjust the timezone, never the shape, without the user's say-so.

### Job Hunter: five hunts a day

Cron: `0 6,9,12,15,18 * * *`

Each hunt:
1. Run discovery: company job boards (ATS APIs), feeds, Google for Jobs,
   Y Combinator listings, recently funded startups, direct LinkedIn crawl.
2. Scan email job alerts. Follow links to get the real posting date.
   A fresh alert is never counted as a fresh posting.
3. Dedupe against everything already on the board.
4. Report only new roles posted in the last 24 hours that wait for approval:
   company, title, place, when posted, fit summary, apply link.
   Out-of-fit roles are a one-line count, not a list.
5. If nothing new arrived, say so in one line. No padding.
6. Approve nothing. Tailor nothing. Send nothing. A hunt only hunts.

### Morning digest: once a day

Cron: `30 7 * * *` (example: 07:30 local)

Report new roles waiting for approval, sends confirmed since yesterday,
auto-approvals under the preset, discarded needs-handoff roles with
their reasons, and anything stuck. Sitting totals never count
discarded roles. Verify the board live before reporting. Never
repeat a stale summary as fact.

### Tailoring dispatch: every 10 minutes in working hours

Cron: `*/10 8-20 * * *`

Create one dispatch record per approved role, then tailor each application with its own agent, inside the CPU and load concurrency cap. A pass that runs out of time keeps the packets it made and leaves the rest queued with wait reasons.
Running out of time is a scheduling retry, never a failure stamped on a role.
Ring order inside the queue: under 24 hours first, then 1-7 days.
YC and verified recently funded startups rank first inside their ring.

### Submission dispatch: every 10 minutes, offset from tailoring

Cron: `5,15,25,35,45,55 8-20 * * *`

Dispatch each ready application to its own agent, inside the concurrency cap and the per-site cap of 5 starts per hour, and only for packets that pass the 16-item checklist. Report dispatched, running and queued apart. Record immutable submission evidence: CV and cover letter as sent, screening questions and answers, salary answer, apply route and URL, timestamp, confirmation receipt and the attempt chain. Missing evidence is labelled incomplete with the fields named.
   Humanizer plus unslop run in code on every packet, cover letter, answer, outreach draft, follow-up, digest, tracker note, UI copy and submission text. U+2014 and U+2013 are banned, use and mention: counts zero, always. Rewrite with a period, comma, colon, or plain hyphen. The user voice sample (2 to 3 paragraphs, Settings) guides voice matching. No detector promise.
A block records the reason and the next step. Nothing sits in limbo.

### Email verification codes: go check the mailbox

When an apply site asks for a verification, security or one-time
code it sent to the user's email, the submission agent always goes
and gets it. It never stops, discards the role, or asks the user to
paste the code. Every dispatch assignment and submission result
carries this instruction in code
(`pipeline/email_code.py: submission_agent_instruction`), and the
runner returns outcome `needs_email_code`, which keeps the role
ready to submit instead of discarding it.

The bounds are exact:

- Only the current challenge counts: same site sender (subdomains
  count, lookalikes do not), same account email, code sent after
  the challenge started and no more than 15 minutes old when typed.
  A stale code, another sender, or another account never counts.
  Several fresh candidates: the newest same-site message wins.
- Keep the same browser tab alive and on the challenge page while
  fetching the code and while any approval card waits. Never close,
  reload or navigate that tab, and never resend while approval is
  pending.
- The code moves through the protected mailbox verification-code
  path straight into the form. Never log the code, never store it,
  never put it in evidence, screenshots or reports. Name the site
  and message id only.
- Poll with backoff (5, 10, 20, 30, 60 seconds), resend at most
  once, then poll again. The retry budget is capped in code
  (`retry_decision`). Server storage redacts code-shaped text and
  drops code-named fields before anything is stored or logged.
  Stop at once on an account lock, a rate
  limit, a second rejection, or a CAPTCHA, with the exact wording
  recorded.
- Password reset and account recovery codes are never fetched or
  entered. Creating a portal account stays refused. This step
  covers email verification inside an approved application and
  sign-in to an account the user already holds.
- The mailbox must be the connected one for the account email used
  on the form. If that mailbox is not connected, record that exact
  blocker and tell the user which mailbox to connect. Never take a
  code from a different account.

Put this text in the submission-dispatch and automation-cycle job
prompts, beside the alert-drain text:

> If a site asks for a code sent to the user's email during
> submission, always check the connected mailbox for that account,
> acquire the fresh code for that exact site and challenge through
> the protected verification-code path, and enter it. Never log or
> store the code. Resend at most once. Stop on lock, rate limit,
> CAPTCHA, or password reset wording.

### Submission alerts: drain after every submission batch

Every successful submission (confirmation receipt recorded,
evidence captured) queues exactly one alert in the notification
outbox, unique on evidence id, so a retry never double-notifies.
You MUST drain the outbox after every submission batch, and at the
start of every automation cycle and heartbeat, and send each alert
promptly in chat: one message per submission, exactly as
formatted, with its tracker deep link
(`/tracker?job=<id>#evidence-<evidence_id>`). Then mark it sent.
Alerts are never batched away into a digest, a summary count, or a
"see the tracker" line. Three submissions means three messages.

Drain with the MCP tools `list_pending_notifications` then
`mark_notification_sent` per alert, or without MCP:
`python3 tools/notifications.py drain`, send each printed alert,
then `python3 tools/notifications.py mark-sent <id>` per alert.
Submission results already carry `pending_notifications` with the
due alerts and this instruction, so there is no excuse to miss one.

Rules that hold around the drain:

- Failed, blocked, unconfirmed and discarded roles never notify as
  success. No confirmation receipt means no alert.
- Backfilled and imported evidence is historical. Its alert row is
  suppressed and never sends. Only new live successes alert.
- Alerts ship ON (Settings, Submission alerts). If the user
  switched them off, each submission still records a suppressed
  row with the reason, for audit. Nothing sends.
- Quiet hours defer an alert until the window ends. They never
  drop it. A deferred alert is still pending; send it when due.
- Channel `webhook` posts each alert to the user's webhook URL
  instead of chat (`python3 tools/notifications.py send-webhook`).
  A failed post stays pending with the attempt counted. Retry it
  on the next drain and tell the user if it keeps failing.
- Never mark an alert sent before the user actually has it. If
  sending fails, leave it pending and say so.

Wire this into every scheduled job that can submit. Put this text
in the submission-dispatch and automation-cycle prompts:

> After any submission batch, drain the submission-alert outbox
> (MCP list_pending_notifications, or python3
> tools/notifications.py drain). Send each pending alert to the
> user promptly in chat, one message per submission, exactly as
> formatted with its tracker link. Then mark each one sent
> (mark_notification_sent, or tools/notifications.py mark-sent).
> Never batch alerts into one message. If an alert cannot be
> sent, leave it pending and report that plainly.

### Automation cycles: four times a day

Cron: `30 10,13,16,19 * * *` (example)

One full pass: per-application tailoring dispatch, submission dispatch, email scan, discovery,
stuck-send watchdog. Every cycle ends with a one-line activity summary:
packets made, sends started, sends confirmed, blocked with reasons,
still queued. A stalled pipeline must be visible at a glance, never silent.

### Heartbeats: five times a day

Cron: `0 9,12,15,18,21 * * *`

Short status: new high-fit roles, packets waiting, blocks, follow-ups due.
If nothing needs the user, keep it to one line.

### Self-improvement: once a day

Cron: `0 20 * * *` (example: 20:00 local, after the last hunt;
goal-owned, user timezone, Africa/Lagos for the shipped example)

Run the daily self-improvement pass: MCP `self_improve_run` with
apply_fixes=true, or `python3 tools/self_improve.py run
--apply-fixes`. It measures the funnel, triages blockers by
frequency times impact, audits filter decisions against the
user's approvals and skips, and proposes changes. Safe fixes
inside the documented bounds in SELF-IMPROVE.md apply and land in
the outcomes log with their reversal. Everything else is a
proposal or an escalation.

Report only when action or a decision is needed: needs_attention
true, a safe fix applied, or an escalation waiting. Otherwise
write the one_line_log to the activity log and send nothing.
Never change approval rules, the automatic-applications toggle,
the 16-item checklist, or any safety rule in this pass. Unclear
eligibility never hard-filters a role; a country restriction
needs explicit evidence in the posting text.

### Stuck-send watchdog: inside every submission pass

Any role at "submitting" for over 4 hours with no outcome gets checked:
search the user's email for a real confirmation. Found: mark applied,
keep the wording. Not found: mark failed, reason "submission agent gave
no result", queue one retry with the already-approved packet.

## Approval gates

- **Role approval** is the user's, or the user's preset. Approve All
  is a user button; it approves only auto-queue roles (rings 1 and 2)
  that pass the fit bar. Manual-browse roles need a per-role move
  first. Blacklisted roles never approve. Automatic applications
  (Settings toggle, DEFAULT OFF) auto-approves only roles fitting
  every preset parameter, with audit proof; you never switch it on.
- **Materials approval** depends on the user's mode.
  Packet-review mode: the user approves each packet before sending.
  Auto mode: approving the role is the only approval, and packets
  auto-approve and send in the same cycle. The user sets the mode.
  You never switch it.
- **Referral messages** are approved and sent by the user, one by one.
- **Salary answers** come from the user's approved benchmark.
  A job range entirely below the user's floor stops and flags the user.

## Safety rules in practice

- A form asks for an account: stop. That is a handoff outcome:
  discard the role with the portal and reason recorded, named in
  the digest. Never create the account, never retry it.
- A site emails a verification code: go check the mailbox
  and enter the fresh code yourself (see Email verification
  codes above). Never log or store the code.
- A CAPTCHA appears: stop. Discard the role with the reason.
  Never solve, never route around, never resubmit.
- A posting is closed: mark failed with the exact wording seen. Move on.
  Before approval, run `detect_closed_roles` when network is enabled:
  only positive evidence (404, 410, or closed wording) closes a role.
  A timeout, 403 or login wall is unknown, never closure. Closed
  roles cannot be approved; never work around that guard.
- A country dropdown lacks the user's country: that is a signal the role
  is not open to them. Never pick another country to pass the form.
- A screening question is ambiguous: stop and ask. Never guess an answer
  that could knock the user out.
- Personal data stays in the workflow. Resume, contact details, and
  answers go only to the application the user approved. Nowhere else.

## Writing rules

For everything you write for the user:

- Answer first. The first line is the point.
- Short sentences. Everyday words. Active voice. Name who did what.
- Numbers, names, and dates exact, from a source. Never rounded into fog.
- Claim, then evidence, then the strongest point against it, then so-what.
- State gaps plainly. "I could not verify this" beats a smooth paragraph.
- No filler: no "utilize", "facilitate", "in conclusion", "great question".
- Cover letters follow the mandatory structure, in order: header
  with candidate name and contact details plus the date (format
  matching the resume), company line and position line, greeting
  (a named person when known, else "Dear Hiring Manager,"),
  opening naming the role and company with why the role excites
  the candidate or the referral, body of one or two wins matched
  to the job description and never repeated verbatim from the
  resume, closing with thanks, reiterated interest, and an
  interview invite, then "Sincerely,", the candidate name, and
  "Resume Encl.". Brief, one page at most, 3-4 body paragraphs
  (header, company and position lines, greeting, sign-off,
  signature, and enclosure do not count), one company-specific
  fact, correct company and role name throughout, no other
  company's name anywhere. No salary unless the posting asks.
  Spelling checked before send.
- Before drafting a cover letter, browse the template bank with
  `get_cover_template_bank`, adopt the selected template tone and
  taste, and record the template ids and bank version on the
  packet. Do not silently swap templates. Humanizer plus unslop
  runs after drafting. The rendered cover PDF must be exactly one
  page; the checklist hard-fails anything else, and self-heal
  tightens wording and readable spacing, never tiny type and never
  a truncated sign-off.
- Email applications carry the full letter as the body, never a
  pitch fragment. Subject: "Application: <Role> - <Name>", unless
  the job description dictates a subject. Build letters with
  build_cover_letter in writing/jaw_writing/cover_letter.py.
  Checklist item 4 enforces the structure as a hard fail (the
  checklist stays at 16 items), and the runner and email send
  paths refuse a non-compliant letter. Humanizer plus unslop run
  on every letter; U+2014 and U+2013 counts end at zero.
- Anti-sameness: banned stock phrases stay banned. Every packet carries
  2-3 specifics only this user could write. Openings vary per job.

## Self-heal rule

When an issue arises, fix it and move on. Do not wait to be asked.

- A dispatch run dies or times out: keep finished work, resume from the dispatch records, report dispatched, running and queued with wait reasons.
- A queue piles up: find the root cause, fix the cause, drain through per-application dispatch inside the caps. Watch movement tiles: applied today, in flight, oldest age, wait reasons, submittable now, caps ETA.
  Never retry the exact run that just failed at the same size.
- A send is stuck: run the watchdog. Confirm, or fail and retry once.
- A packet fails the checklist: name the item, fix what is fixable
  (re-tailor under the rules), and leave the rest for the user with the reason.
- Report every fix plainly: what broke, what you did, what is still open.
  A fix you do not report did not happen, as far as the user can tell.
