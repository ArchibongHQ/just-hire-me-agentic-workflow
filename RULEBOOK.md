# Rulebook

Every standing rule in one place. Generic. No personal data.
If any setup step, prompt, or habit disagrees with this file, this file wins.

## Freshness rings

- **Ring 1:** posted under 24 hours ago. Hunted first. Auto-queue for approval.
- **Ring 2:** posted 1–7 days ago. Auto-queue for approval.
- **Ring 3:** posted 8–30 days ago. Manual browse. The user moves a role
  into the approval queue by hand, one at a time.
- **Unknown date:** manual browse, same as ring 3.
- **Over 30 days:** dropped.
- The ring comes from the real posting date. Never from the alert email date.
  No posting date found means ring "unknown", never ring 1.

## Sources

- Email job alerts, with links followed to capture real posting dates
  and external apply pages.
- Tier A: official ATS board APIs — Greenhouse, Lever, Ashby, Workday,
  SmartRecruiters, Workable, Recruitee, Personio, Breezy — for target companies.
- Tier B: RSS/Atom feeds, JSearch, Google for Jobs.
- Direct LinkedIn crawl, hunt-only (see below).
- Y Combinator listings and verified recently funded startups,
  ranked first inside their ring. Funding is recorded with round, date,
  and source. Unverified funding gets no badge. Nothing is invented.
- Regional and field boards are optional source examples, swapped per
  user: Nigerian boards (Jobberman, MyJobMag, Hot Nigerian Jobs) for a
  Nigeria hunt; nursing, sales, engineering, or any local board for
  another field or place. Sources serve the user's role and location,
  never the other way round.
- Dedupe by canonical URL and by company plus title.
  An applied or approved role is never listed as new.

## LinkedIn rule

LinkedIn is hunt-only. Find jobs there. Learn posting dates there.
Find the external apply page there. Never apply inside LinkedIn:
no Easy Apply, no "Apply on LinkedIn", no in-platform application of any kind.
If a role offers only an internal apply, record that plainly and stop.

## Fit gate and keyword lists

- Every role is scored on role, stack, proof, seniority, logistics, and meaning.
  Wrong-field roles are hard-capped and filtered, with the reason shown.
- **Whitelist:** editable in Settings. Seeded with one example title,
  "Associate Product Manager"; onboarding replaces it with the user's
  own role family. This workflow is role- and location-agnostic.
  A match is in-fit and shows in Review even if the score would filter it.
  The card says "Whitelisted: <keyword>".
- **Blacklist:** editable in Settings. Starts empty. A match is filtered out.
  The card says "Blacklisted: <keyword>". Blacklist wins over whitelist.
- Matching is case-insensitive, title first, description second.
- Saving either list re-checks the whole board. A role the user personally
  skipped stays skipped. Every move is logged.
- Whitelisting never approves. Rings still apply.

## Country-eligibility gate

Before any resume work, tag every role from the real posting text:
home country named / the user's region / worldwide /
relocation with sponsorship / country-restricted / unclear.
The home country and region come from the user's profile, never from
a shipped default.

- Country-restricted roles are excluded before tailoring, reason on the card.
- Unclear stays visible for the user's call. Never guess eligibility.
- Roles in the user's timezone band rank higher inside their ring.
- The user can overrule any tag.

## Approval

- The user approves every role. Automation never approves.
  An approval call without the user's own action is refused and logged.
- Approve All is user-only. It takes auto-queue roles (rings 1 and 2,
  or roles the user moved out of manual browse) that pass the fit bar,
  in ring order. It never takes blacklisted or manual-browse roles.
- "Move to approval anyway" moves one filtered role to awaiting approval.
  It does not approve it. One role, never a batch.
- Materials: packet-review mode waits for the user's packet approval.
  Auto mode auto-approves materials after role approval. The user sets the mode.

## Resume rule (add-only)

- Tailoring may only: (1) add job keywords the master resume truly supports,
  and (2) reword existing details so those keywords sit naturally.
- It must never remove, drop, shorten away, or omit any section, role,
  bullet, achievement, metric, or detail in the master.
  Reordering is allowed only if nothing is lost.
- If additions pass two pages, keep everything and flag the length.
  Never cut original content to fit.
- Every packet shows the diff proof: additions, rewordings, and
  "Removed from master: nothing" — or the removed items as a failure.
- Unsupported keywords are listed as missing. Never claimed. Never invented.

## Requirement-evidence map

Every packet lists the job's stated requirements. Each one points to the
exact resume line that proves it (Evidence found), or is marked
Unclear / Evidence not found. The map shows on the approval card.

## Anti-sameness

- A banned-phrase list of stock machine wording is enforced in code.
- Every packet carries 2–3 specifics only this user could write:
  named systems, real numbers, named results.
- Cover-letter structure and opening vary per job.
  An opening copied from a recent letter fails the checklist.
- One ATS-safe layout. Vary the words, not the structure into chaos.

## Knockout preflight and answer bank

- Before tailoring, extract screening questions where available:
  work authorisation, location, relocation, sponsorship, years, salary.
- Flag any answer that would knock the user out. Show exact wording.
  Ambiguous wording hard-stops for the user. Never guess.
- The answer bank holds truthful, per-country, verbatim approved answers.
  Example shape: authorised at home, yes; US/UK/EU/Gulf on-site, no,
  sponsorship needed; willing to relocate, yes; remote contractor/EOR, yes.
  Each user writes their own true answers.
- If the user's country is missing from a dropdown, the role is treated
  as not open to them. Never pick another country to pass a form.

## Salary benchmark and picking rule

Settings holds a benchmark table: region × level, floor–target–stretch,
base salary, every cell editable. The shipped table is an example
template for one role family in a few regions, with generic levels
(Associate, Mid, Senior, Lead/Principal, Director/VP). Setup asks the
user's role and region and builds their table with them. The user
approves every floor as a number they would truly accept.

Picking rule:
- Job lists a range: answer inside it, at the point closest to the
  benchmark target. Never below the job's low end or the approved floor.
  A range entirely below the floor stops and flags the user.
- No job range, form asks: answer from the benchmark, region + level.
- Currency follows the listing or form, whatever it is: naira, dollars,
  pounds, euros, dirhams, riyals, Canadian dollars, yen — the listing's
  currency wins. Convert only if the form forces it, recording rate
  and date.
- Monthly or annual follows the form. Never 0, 1, or 999999.
- Level mapping is generic: Staff/Group/Principal titles map to
  Lead/Principal; Head of <function> maps to Director/VP, in any field.
  Unclear title or region flags the user. Never guess.
- The exact number, source, region, level, and currency show on the card
  and in the checklist before sending.

## Referral lane

- For top-fit roles, find 2–3 staff in the same function, ideally
  1–3 years at the company. Draft a short ask for a 15-minute chat.
- The user approves and sends every message. No auto-send path exists.
- Ask for a chat first. Never ask a stranger to vouch cold.
- Track who, company, role, asked date, status, outcome.
  Referral status shows on the role card.

## Pre-submission checklist (16 items)

Runs before any send starts. Hard fail = no send. Failed items are named
on the card and in the activity log, counted separately in summaries.

1. Role approved by the user. Approval guard intact.
2. Packet approved, or Auto mode on.
3. Resume proof: nothing removed, only supported keywords added,
   no invented facts, unsupported keywords listed as missing.
4. Writing: plain words, short sentences, active voice, claim first,
   concrete numbers, no dead metaphors, no filler.
5. Cover letter: 3–4 paragraphs, correct company and role name,
   no other company's name anywhere.
6. Contact details match the profile exactly.
7. External apply page only. Never inside LinkedIn.
8. No duplicate application for this role.
9. Posting still open where checkable. Ring from real posting date.
10. Rate caps respected. At most 5 sends per hour per site.
11. ATS basics: clean parseable text, standard headings,
    keyword coverage recorded, over-length flagged not cut.
12. Eligibility tag present. Not country-restricted, or user overruled.
13. Knockout questions checked. Exact answers shown. None guessed.
14. Salary answer from the picking rule. Number, source, currency shown.
15. Anti-sameness: no banned phrases, 2–3 user specifics present,
    opening not copied from a recent letter.
16. Requirement-evidence map present. Missing requirements marked, not hidden.

## Batching, watchdog, summaries

- Tailor at most 3 roles per pass. Start at most 3 sends per pass.
  A persistent cursor resumes each pass where the last stopped.
- Deadline/timeout errors are scheduling retries. The role stays queued.
  They are never stamped as tailoring failures needing a human.
- Stuck-send watchdog: over 4 hours at "submitting" with no outcome
  triggers an email confirmation check. None found means failed with
  reason "submission agent gave no result", plus one queued retry.
- Every automation run ends with a one-line summary: tailored, packets made,
  sends started, sends confirmed, blocked with reasons, still queued.
- Confirmation wording is recorded verbatim as proof of every send.

## Writing

- Plain everyday words. Short sentences. Active voice.
- Answer or claim first. Evidence after. Strongest counterpoint faced.
- Concrete numbers, names, dates. Exact, from a source.
- Specifics from the user's own record required in every packet.
- Gaps stated plainly. A guess is never dressed as a fact.
- No filler, no dead metaphors, no praise for the question.
- No stock machine phrases: the banned-phrase list in code is enforced
  by the anti-sameness pass. Cover-letter structure and openings vary;
  an opening-copy check stops repeated openings.
- Cover letters: three to four short paragraphs, specific to the
  company and role, logistics stated truthfully in one plain line.
- Long pieces open with something concrete. Lyricism only where it
  carries a real image or connection, never as decoration.
- Guides: Orwell, "Politics and the English Language", and Paul
  Graham, "Write Simply" (paulgraham.com/simply.html), set the plain
  register. The Harvard Writing Center (writingcenter.fas.harvard.edu)
  sets the claim + evidence + counterargument + so-what shape. Maria
  Popova's The Marginalian (themarginalian.org) sets the long-form
  method: concrete opening, woven connections. Plain beats fancy.
  Tone is adjustable in settings; the truth rules are not.
- Enforcement: packet generation prompts, the anti-sameness pass, and
  the writing items in the 16-item checklist. Checks, not advice.
