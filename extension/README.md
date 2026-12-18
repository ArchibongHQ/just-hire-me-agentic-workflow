# Just Hire Me Autofill extension

A Manifest V3 browser extension that fills your name, email, phone and
profile links into job application forms on LinkedIn, Indeed and
Workday. It fills empty fields only, highlights what it filled, and
stops there.

It never submits. There is no submit, click-through or navigation code
in this folder, and a test keeps it that way. You read the form, fix
anything wrong, and send it yourself.

## What it will not touch

Passwords, salary fields, cover letter boxes, CV uploads, dates of
birth, and every declaration question: work authorisation, sponsorship,
consent, demographics. Those are yours to answer. It also never
overwrites a field you already typed in.

## Privacy

Your profile is stored in `chrome.storage.local`, on your machine, in
your browser. The extension makes no network requests and asks for
three permissions: storage, activeTab and scripting, plus host access
to the three job sites it fills on.

## Install (unpacked, until a store listing exists)

1. Open `chrome://extensions` (or the equivalent in Edge or Brave).
2. Turn on Developer mode.
3. Choose "Load unpacked" and pick this `extension/` folder.
4. Click the extension icon, fill in your profile once.
5. Open an application form on LinkedIn, Indeed or Workday, click the
   icon, then "Fill this page". Check the highlighted fields, complete
   the rest yourself, and submit by hand.

Firefox supports Manifest V3 with some differences; this build is
tested by unit tests for the matching logic, not yet by a live Firefox
install. That gap is stated plainly rather than papered over.

Install proof in this repo is a labelled fixture: the load-unpacked
folder shape, manifest and referenced files are test-proven, and the
field matching runs in CI. No live install on a job site is claimed.
See `docs/PROOF-LEDGER.md` row 26.

## Tests

`node --test extension/tests/fill-core.test.js` covers the field matching rules.
`tests/test_public_face.py` covers the manifest shape and the
fill-only guarantee.
