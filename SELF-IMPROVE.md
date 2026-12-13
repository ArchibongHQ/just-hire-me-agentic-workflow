# Self-improvement loop

The workflow improves itself once a day. It measures the funnel,
triages blockers, audits its own filter decisions against your
approvals and skips, and proposes changes. It applies safe fixes
only, inside documented bounds, and escalates everything else to
you. It never changes approval rules, the automatic-applications
toggle, the 16-item checklist, LinkedIn hunt-only, or handoff
discard.

## Filter rules this loop protects (v0.6.0)

- Eligibility needs evidence. A country restriction filters a role
  out only when the posting text carries an explicit restriction
  phrase naming a place outside your home country and regions
  ("US citizens only", "must be based in the United States").
  Unclear eligibility stays visible for your call. It never
  hard-filters on its own.
- Positive signals need eligibility context: worldwide, remote
  global, work from anywhere, or home country and region wording
  such as remote EMEA, based in Africa, hiring in your home
  country. A bare customer mention of a region is not a signal.
- Product title variants count: Product Owner, Head of Product,
  Growth PM, Platform PM, Technical PM, AI PM, Associate PM,
  Senior, Principal, Staff, Lead and Group PM, Product Lead, and
  the long forms. Non-product roles (sales, engineering-only,
  design-only) stay out of the product family.
- Salary under your floor is a flag and a fit penalty, not an out,
  unless the whole range top is under 65 percent of the floor.
  Only then does pay hard-filter.
- Keyword lists match exact phrases on word boundaries. Whitelist
  counts in the title only. Blacklist counts in title and company,
  then the description with negated mentions ignored, so "no
  gambling clients" never blacklists a legit role.
- Dedupe never merges distinct roles: same title at one company
  with a different posting URL or a different location is a
  different opening.
- Every role carries a fit_reasons list and its eligibility
  evidence, so every filter decision can be read back plainly.

## What the daily pass measures

Discovery yield and ring mix, filter decisions by status,
eligibility and reason, submission success and blocker reasons,
checklist blocks by item, caps hit, discards by reason, and
tracker latest-word response signals. Blockers rank by frequency
times impact: handoff blockers (CAPTCHA, login) weigh most, then
eligibility and filter blocks, checklist blocks, then duplicates
and caps.

## Learning from your decisions

- You approve a role the filter scored under the bar: that is a
  false-filter label.
- You skip a role over the bar: that is a weak-fit signal.
- The weekly calibration suggests a fit-threshold move of at most
  5 points, inside the safe bounds of 40 to 60, and only with at
  least 10 of your labels and 3 directional signals. With too few
  labels it reports insufficient_data and changes nothing.

## Safe fixes, and what is refused

Safe fixes apply only when the run asks for them
(`self_improve_run` with apply_fixes=true, or the CLI `--apply-fixes`):

- A config threshold inside its documented bounds, one step of at
  most 5 points. Today that is fit_threshold, 40 to 60.
- A parser rule addition of an allow-listed kind
  (eligibility_positive_phrase, eligibility_restricted_phrase,
  title_variant), one short plain phrase at a time.

Every applied fix is written to the outcomes log
(`self_improve_outcomes` table) with before and after values, the
reason, the version, and the exact reversal. Fixes are reversible
from that record. Anything outside the bounds, and every safety
key (automatic applications, approval, checklist, keyword lists,
consent settings), is refused by name and escalated as a product
decision for you.

## Run it

MCP tools: `self_improve_report`, `self_improve_run`,
`self_improve_calibrate`, `self_improve_audit`.

Command line, no MCP needed:

```sh
python3 tools/self_improve.py report
python3 tools/self_improve.py run --apply-fixes
python3 tools/self_improve.py calibrate
python3 tools/self_improve.py audit
```

Add `--json` to any command for machine-readable output. The
database comes from `--db` or `JAW_DB_PATH`.

## Daily schedule

Create one goal-owned daily cron in your agent, timezone
Africa/Lagos (or your local timezone), once a day after the last
hunt. Cron body:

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

Report only when action or a decision is needed. A quiet day is
one log line, never a message.
