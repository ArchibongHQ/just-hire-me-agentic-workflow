"""Editable Application Form Filling Guide for submission agents.

The guide lives in Settings (``application_form_filling_guide``) so the
user can edit it without a release. Every dispatch instruction carries
the current guide text plus its version hash, and the agent logs which
version it used. Editing the guide takes effect on the next dispatch.
"""
from __future__ import annotations

import hashlib

DEFAULT_FORM_FILLING_GUIDE = """Application Form Filling Guide. Read this before every submission.

Files
- Upload the resume and cover letter as PDF only, with the exact master
  filenames. Upload Word only when the application page specifically
  requests Word or DOCX, or states Word is allowed and PDF is refused.
- Never re-render, rename, or substitute a plain copy of a master file.

Form fields
- Answer from the profile, answer bank, and packet only. Never invent
  facts, dates, employers, metrics, or credentials.
- Salary: follow the benchmark rule. Answer inside a stated range near
  target, never below the range low or the floor, never 0 or 1.
- Knockout questions: answer truthfully from stored facts. If a real
  knockout has no stored answer, stop and mark waiting for the user.
- Eligibility and sponsorship: use only approved wording. Never claim
  a right to work that is not recorded.

Safety stops
- Never bypass a CAPTCHA, never create a portal account, never apply
  inside LinkedIn, never submit the same role twice.
- Email code asked during submission: check the mailbox for the fresh
  code for that exact site and account, enter it once, never log or
  store the code. One resend at most. Stop on lock or rate limit.

Proof
- Record the exact confirmation wording, route, timestamp, files sent
  with filenames and hashes, screening answers, and this guide version.
- A submission without confirmation proof is not applied. Say so.
"""


def guide_version(text):
    digest = hashlib.sha256(str(text or "").encode()).hexdigest()
    return digest[:12]


def form_guide_instruction(guide_text=None):
    text = str(guide_text or "").strip() or DEFAULT_FORM_FILLING_GUIDE
    return (
        "APPLICATION FORM FILLING GUIDE (version "
        f"{guide_version(text)}). Follow it exactly and log this "
        "version in the submission evidence.\n" + text)
