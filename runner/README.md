# Submission runner

Submits one approved application on an employer's external apply page,
using Playwright with Chromium. It works without any specific agent:
call it as a library or from the command line, from any coding agent
or by hand.

It fills the common fields (name, email, phone, LinkedIn URL, location),
uploads the CV and cover letter, and answers screening questions only
from an answer bank you supply. It records the exact confirmation
wording from the page as proof.

## Install

```bash
pip install playwright
playwright install chromium
```

Python 3.10 or newer. If a Chromium build is already in
`~/.cache/ms-playwright`, the runner uses it when the default browser
is missing. Set `JAW_CHROMIUM_PATH` to point at a specific Chromium
binary.

## Use

Library:

```python
from submit import submit_application

outcome = submit_application(
    job={"id": 1, "packet_id": 2, "title": "...", "company": "...",
         "apply_url": "https://boards.example.com/jobs/1/apply"},
    packet_files={"cv": "/path/First-Last-Role-Resume.docx",
              "cover_letter": "/path/cover.pdf",
              "cv_file": {"source": "docx_master_tailored",
                          "sha256": "...", "master_sha256": "..."}},
    profile={"first_name": "...", "last_name": "...", "email": "...",
             "phone": "...", "linkedin_url": "https://www.linkedin.com/in/...",
             "location": "..."},
    checklist={"all_passed": True,
               "items": [{"item": "Role approved by the user",
                          "passed": True}]},
    answer_bank={"Are you willing to relocate for this role?": "Yes"},
    salary_answer="USD 90000 per year",
)
print(outcome["outcome"], outcome["confirmation_text"])
```

Command line: put the same fields in a JSON file and run

```bash
python3 submit.py --input request.json --screenshot-dir shots/
```

Exit code 0 means `submitted`, 2 means blocked or needs the user,
1 means it failed to run.

If the `state/` package (`jaw_state.Store`) is present and
`JAW_DB_PATH` points at an existing database, the runner reads the
latest checklist for the job's `packet_id` and checks the store for a
duplicate before starting. You can also pass a store object directly
with `store=`. Without a store, it keeps its own
`data/submitted_log.json`, which also carries the rate cap.

## Outcomes

| Outcome | Meaning |
|---|---|
| `submitted` | Sent, and `confirmation_text` holds the page's exact wording. |
| `submitted_unconfirmed` | Submit was clicked, but no confirmation wording was found. Nothing is invented. Check by hand. |
| `blocked_linkedin` | The apply URL is on linkedin.com. Refused before navigation. |
| `blocked_captcha` | A CAPTCHA gate. `blocked_reason` holds the page's exact wording. |
| `blocked_login` | A login or create-account gate. Same exact wording. |
| `blocked_duplicate` | This job was already submitted. |
| `blocked_rate_cap` | 5 submissions to this site in the last hour. |
| `refused_checklist` | No checklist result, or a hard item failed. Failed items are named. |
| `needs_user` | An unknown screening question, a salary question with no supplied value, or a field it could not fill. The question is named. |
| `failed` | The page would not load, a packet file is missing, or Playwright is not installed. |

## Safety rules, enforced in code

- External apply pages only. Any `linkedin.com` URL, including
  subdomains, is refused before navigation. A redirect to LinkedIn
  mid-run is refused too. LinkedIn is for finding jobs, never for
  applying.
- CAPTCHA, login, and registration gates stop the run. The exact page
  wording is recorded. The runner never bypasses a CAPTCHA, never
  creates an account, and never enters credentials.
- The pre-submission checklist must pass before anything starts.
- A readable cover letter (text supplied directly or a .txt/.md
  packet file) must meet the mandatory cover-letter structure:
  header contact and date, company and position lines, greeting,
  opening naming role and company, win paragraphs, closing thanks
  with reiterated interest and an interview invite, Sincerely
  sign-off, and Resume Encl. A pitch fragment is refused before
  navigation. A PDF cover letter is gated by the checklist writing
  item upstream, which runs the same check on the letter text.
  No checklist result means no submission.
- A job already submitted is refused, by job id or apply URL.
- At most 5 submissions per hour per site. Timestamps persist in
  `data/submitted_log.json`.
- Screening questions are answered only from the supplied answer bank,
  matched on the exact question text. An unknown required question
  stops the run and is reported. Answers are never guessed.
- A salary field is filled only from the supplied salary value.
- Confirmation wording is copied from the page, verbatim. If none is
  found, the outcome says so.

## Tests and fixtures

```bash
python3 -m unittest discover -s tests -v
```

Tests run headless against local mock pages in `fixtures/`, a
Greenhouse-style form, a Lever-style form, a CAPTCHA gate, a login
gate, an unknown knockout question, and a form with no confirmation
wording. To look at the pages yourself:

```bash
python3 fixtures/server.py --port 8765
# http://127.0.0.1:8765/greenhouse
```

Never test-submit to a real employer. Fixtures only.

## Honest limits

- Real ATS pages vary. Field labels, multi-step flows, custom
  dropdowns, and file widgets differ between Greenhouse, Lever, Ashby,
  Workday, and the rest. The runner handles the common shapes and
  stops with `needs_user` on the rest, rather than guessing.
- Some pages show a confirmation the runner does not recognise. That
  lands as `submitted_unconfirmed` for a human check, by design.
- A page can change between approval and submission. Run the checklist
  close to send time, and supervise early runs with `--headed` until
  you trust the flow on your target sites.
- This runner sends one application per call, for one dispatch
  record and agent. Approval and tracking belong to the workflow
  around it. A submitted outcome returns an evidence payload for
  the immutable evidence store.
  The CV upload is the exact packet file built from the master
  file: a text re-render or hash mismatch refuses before
  navigation, and evidence hashes the uploaded bytes.
