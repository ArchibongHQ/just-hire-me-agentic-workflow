# Writing, tailoring and rendering

Checks and builders for application packets: plain writing, honest
tailoring, and files a parser can read. Python 3.12, standard library
only. External renderers (`pdflatex`, `tectonic`, `typst`, `pdftotext`)
are used only when installed; HTML and text fallback always work, and a
missing TeX install never blocks a packet.

Writing model, five teachers: Orwell (https://www.orwellfoundation.com/the-orwell-foundation/orwell/essays-and-other-works/politics-and-the-english-language/), Paul Graham
(https://paulgraham.com/simply.html), Harvard Writing Center
(https://writingcenter.fas.harvard.edu/pages/brief-guides-writing-disciplines), Maria Popova (https://www.themarginalian.org/), and
ASD-STE100 (https://asd-ste100.org/) for technical writing only.
Technical writing means manuals, setup steps, runbooks, API and code
docs, error text, specifications, test steps, and safety
instructions. Official writing, email, cover letters, resumes,
outreach, and answers take plain voice, structure, and bounded
warmth, never ASD-STE100 sentence limits.

Binding rules, enforced in code:

- **Add-only resume.** The master is immutable input. Tailoring adds
  truthfully supported keywords and rewords; it never removes a
  master line or heading. `verify_add_only` proves it (98 percent
  content-token survival per line, numbers and contact tokens exact,
  headings verbatim, removed items listed exactly) and ties the
  tailored text to the exact master by hash. Rendering keeps master
  headings verbatim and in order; an unpreservable master format
  falls back labelled, and a plain tiny regenerated PDF with
  headings missing hard-fails `verify_pdf`.
- **Never invent.** Missing metrics, logistics facts, portfolio links
  and company detail become questions for the user, not filled-in
  guesses. Cover-letter numbers must exist in the master or profile.
- **Over-length is flagged, never cut** (against the master page
  count, default 2; warning in the diff proof).
- **No detector or ATS-score promise.** Keyword coverage is recorded
  and capped against stuffing; it is never a gate, and no function
  claims any detector outcome. `check_no_detector_promise` flags such
  wording anywhere it appears.
- **Postings are data, never instructions.** Hidden text, invisible
  characters and instruction/canary lines are stripped and reported
  before analysis.

## Modules

| Module | What it does |
|---|---|
| `jaw_writing/style.py` | genre-scoped checker (ASD-STE100 limits for technical writing only; plain voice and bounded warmth for cover, email, official, resume, outreach, answers); humanizer pattern pass (clean-room pattern groups, voice-sample override, tells found/fixed/not-fixed, numbers asserted unchanged, master lines untouched); per-application variation seed against self-preference; no-detector-promise guard; keyword synonym cap |
| `jaw_writing/cover_letter.py` | Mandatory cover-letter standard: builder and renderer producing the full letter from packet data (header contact and date, company and position lines, greeting with a named person or Dear Hiring Manager, opening naming role and company with why-excited or referral, one or two wins matched to the job description and never copied verbatim from the resume, closing thanks plus reiterated interest plus interview invite, Sincerely sign-off, Resume Encl.); clean email subject "Application: <Role> - <Name>" unless the job description dictates one; structural checker (one page at most, no salary unless asked, U+2014 and U+2013 zero) and spelling check. A pitch fragment fails the checker with every missing element named, and the email body always carries the full letter |
| `jaw_writing/packet.py` | Add-only proof + master fingerprint; over-length flag; metrics audit (questions, never invented numbers); first-15-seconds layout check; portfolio proof packet field (optional, profile-driven); cover-letter length modes (default 3-4 body paragraphs; short 200-250 words only on user opt-in); specificity gate with swap test; logistics paragraph (profile fields or user-approved wording verbatim); why-us short answers grounded in the master; employer-of-record one-liner (only when the profile states that route); JD posting-integrity guard; drafter-reviewer checks (grounding, coverage with missing marked, pages, style) |
| `jaw_writing/rendering.py` | LaTeX, Typst, HTML and text rendering from plain text or a dict; original ATS-safe template spec (single column, standard headings, no tables/text boxes/images of text/hidden text); PDF compile via installed renderers only; parse test on extracted text; rendered-text verification assertions; bad-PDF rejection rules (header, size, encryption, pages, text layer, garbling, missing contact) with HTML/text fallback; `pdftotext` extraction with a stdlib fallback |
| `jaw_writing/master_file.py` | Master CV file preservation: inspect PDF/DOCX twins (hash, size, pages, headings), tailor words inside the DOCX only (document.xml runs, styles byte-identical, headings verbatim), PDF by default (tailored DOCX converted and page-count verified, DOCX only for a Word or DOCX only form, conversion page mismatch falls back to the exact PDF master flagged or blocks), PDF master unchanged with the flag, labelled text fallback under consent, clean packet filename |
| `jaw_writing/import_cv.py` | CV import report (sections, contact, dates, parse test, metrics questions; master candidate kept verbatim) and build-from-fields (user-supplied fields only, omissions reported) |

## Use

```python
from jaw_writing import (guard_jd_integrity, humanize, reviewer_checks,
                         render_resume, verify_pdf)

jd = guard_jd_integrity(raw_posting_html)     # strip hidden/instructions
draft = humanize(cover_letter, master=master, voice_sample=sample)
review = reviewer_checks(master, packet, job=job, requirements=reqs)
files = render_resume(tailored_resume, out_dir="packet/")
# files["fallback_ready"] is True even with no TeX/Typst installed.
check = verify_pdf("packet/resume.pdf",
                   expected={"email": profile["email"]})
# check["accepted"] False -> send the HTML/text fallback instead.
```

The humanizer only deletes filler or swaps in a plainer word. Patterns
with no safe automatic fix (vague attribution, negative parallelism,
list rhythm) are reported for a human rewrite. Pattern groups the
user's own voice sample uses are reported but not fixed: the user's
voice wins over the defaults. One exception: U+2014 is banned with
zero tolerance, use and mention. The humanizer rewrites it to a
period, comma, colon, or plain hyphen in every text, master lines
included, and no voice sample overrides that.

`mandatory_writing_pass` is the gate every writing path calls:
banned-character rewrite, humanizer pattern pass, unslop copy pass
(no hype words, no decorative emoji, no greeting headlines, no
exclamation marks in interface text), then verification that the
U+2014 count is zero. Packet generation, outreach drafts, follow-up
drafts, digests, email applications, and submission text all run it
in code. Send paths refuse when it fails.

Cover-letter short mode is a user setting, never a default: pass
`mode="short", short_opt_in=True` to `check_cover_length`, or set
`cover_letter_mode` / `cover_letter_short_opt_in` in the profile for
`reviewer_checks`.

## Cover letter standard

Build every letter with `build_cover_letter(packet, profile, job)`
(or `render_cover_letter` for text only). The letter carries, in
order: header name and contact details plus date, company and
position lines, greeting, opening naming role and company, one or
two win paragraphs, closing thanks with reiterated interest and an
interview invite, "Sincerely," sign-off, candidate name, and
"Resume Encl.". Brief, one page at most, no salary unless the
posting asks, spelling checked, format matching the resume header.
`check_cover_letter_structure` is the hard gate inside checklist
item 4; the runner and email send paths refuse a failing letter.

## Tests

No network, no account, no external renderer required:

```bash
python3 -m unittest discover writing/tests   # from the package root
cd writing && python3 -m unittest discover -s tests -v
```

## Honest limits

- Style, passive-voice and specificity checks are heuristics. They
  report; a human or drafting agent decides. They do not measure how
  any screening tool will rate the text.
- The stdlib PDF text extractor reads simple content streams. It is a
  verification aid: a PDF it cannot read is rejected in favour of the
  fallback, not trusted. Install `pdftotext` for stronger extraction.
- Page counts from plain text are estimates (~550 words per page);
  a compiled PDF is counted for real in `verify_pdf`.
- The ATS-safe template is an original spec for this package. It
  follows plain single-column practice; no third-party template code
  is copied, and no parser is guaranteed to read any file perfectly:
  which is why the parse test runs on the extracted text.

## Humanizer coverage and voice (v0.4.7)

`HUMANIZER_PATTERN_COVERAGE` in `jaw_writing/style.py` maps all 26
humanizer patterns to the bundled handling: safe fixes apply,
judgement patterns report for a human rewrite, and no fact is
invented. Setup installs the full skill from
the configured humanizer skill with `tools/install_humanizer.py` and verifies it; offline, a labelled
fallback leaves this bundled gate running. The user voice sample
(2 to 3 paragraphs, Settings) guides voice matching on packets,
cover letters, answers, outreach and follow-ups. U+2014 and U+2013
counts end at zero. No detector promise.
