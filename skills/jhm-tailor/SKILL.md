---
name: jhm-tailor
version: 1.1.0
description: Tailor a packet for one approved role. Add-only resume, evidence map, cover letter standard, humanizer plus unslop gate.
---

# Tailor one packet

Load this skill for every packet. RULEBOOK.md is the source of truth;
this skill is its working copy. The agreement test fails if they drift.

## Inputs

Master resume text and master file twins, the job description, the
answer bank, the salary benchmark, the voice sample when set.

## Resume, add-only

- Add job keywords the master truly supports. Reword existing details
  so keywords sit naturally. Nothing else changes.
- Never remove, drop, shorten away, or omit any section, role,
  bullet, achievement, metric, or detail. Reordering only if nothing
  is lost. Over-length is flagged, never cut.
- Unsupported keywords are listed as missing. Never claimed.
  Never invented.
- Diff proof on every packet: additions, rewordings, and
  "Removed from master: nothing", or the removed items as a failure.
- DOCX master: words only, design byte-identical outside the text.
  Upload PDF by default, DOCX only when the form asks for Word.
  Conversion page count must match the master, else exact PDF master
  flagged. Never a plain re-render.

## Requirement-evidence map

For each job requirement: the master evidence that supports it, or
marked missing. Missing requirements are shown, not hidden. No claim
without evidence in the master or the answer bank.

## Cover letter

Full letter, this order: header with name and contact, date, company
and position lines, greeting (named person when known, else
"Dear Hiring Manager,"), opening naming role and company, body with
one or two wins matched to the description with real numbers, closing
with thanks, reiterated interest and an interview invite, "Sincerely,"
sign-off, name, then "Resume Encl." One page at most, 450 words.
No salary unless the posting asks. Wins add to the resume; they never
repeat it verbatim. No banned phrases; no two letters alike in
structure beyond the standard.

## Writing gate

Five teachers model the writing. Orwell, "Politics and the English
Language" (https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/), and Paul Graham, "Write Simply"
(https://paulgraham.com/simply.html), set plain voice. The Harvard
Writing Center (https://writingcenter.fas.harvard.edu/pages/brief-guides-writing-disciplines) sets structure. Maria Popova, The
Marginalian (https://www.themarginalian.org/), sets concrete
long-form method. ASD-STE100 (https://asd-ste100.org/) applies to
technical writing only: manuals, setup steps, runbooks, API and
code docs, error text, specifications, test steps, and safety
instructions a reader follows to do or verify a task. It never
applies to official writing, email, cover letters, resumes,
outreach, or answers. A cover or email sentence over 25 words does
not fail an STE limit. A technical instruction over 20 words is
flagged.

Bounded warmth: thanks, apology, greeting, or a well-wish only
where the situation entails it, tied to a named thing. Stock warmth
is cut. Warmth never invents a fact, commitment, familiarity, or
praise. Strict facts: Never invented; ask, simplify, or flag.

Humanizer plus unslop are mandatory on the packet, letter, answers
and any outreach. Run the writing gate in code; a failed gate stops
the packet. The banned dash character count ends at zero. Voice
sample shapes rhythm; truth rules do not bend.

## Knockout answers

Answer bank word for word. No bank answer means the question goes to
the user, never guessed. Salary follows the benchmark rule: inside a
posted range near target, never below the floor, whole range below
floor stops and flags.

## Output schema

Return one object:

- tailored_resume: full text, add-only
- cover_letter: full letter per the standard
- diff_proof: additions, rewordings, removed line
- evidence_map: requirement, evidence or missing, per requirement
- knockout_answers: question, answer, source (bank, benchmark, user)
- missing_keywords: supported nowhere, listed plainly
- flags: length, conversion, fallback, anything the user must see
