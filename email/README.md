# Email lane (non-Gmail first)

Reads job-alert emails over IMAP and turns them into role records.
Checks the same mailbox for application confirmations and replies.
Python 3.12, standard library only (`imaplib`, `email`, `mailbox`).
No account, key, or paid service is needed to run the tests.

This lane only finds roles and evidence. It never applies, never
sends mail, and opens the mailbox read-only. LinkedIn links found
here are hunt-only: follow them to the external apply page, never
apply inside LinkedIn (see `../RULEBOOK.md`).

## What it returns

`scan_alerts()` returns role dicts in the shape discovery saves:

```json
{
  "source": "email_imap",
  "alert_source": "linkedin",
  "company": "Example Fintech Ltd",
  "title": "Associate Product Manager",
  "location": "Lagos, Nigeria",
  "job_url": "https://www.linkedin.com/jobs/view/1000000001/?trk=...",
  "canonical_url": "https://www.linkedin.com/jobs/view/1000000001",
  "date_posted": "2026-12-10T04:00:00+00:00",
  "posted_date_hint": "Posted 5 hours ago",
  "ring": "ring1",
  "message_id": "linkedin-alert-001@example.invalid",
  "email_date": "2026-12-10T09:00:00+00:00"
}
```

Rings follow the rulebook: ring1 under 24 hours, ring2 1-7 days,
ring3 8-30 days, unknown date is manual browse, over 30 days is
stale and dropped. The ring comes from the posting date stated in
the alert. The email date is never used as the posting date: an
alert with no posting-date wording returns `date_posted: null` and
ring `unknown`, however new the email is. A relative hint such as
"Posted 3 days ago" is resolved against the email date and the raw
wording is kept in `posted_date_hint`, so a later step can follow
the link and replace the hint with the real posting date.

`check_confirmations(queries)` takes
`[{"company": "...", "title": "..."}]` and returns evidence rows
(subject, date, verbatim snippet, kind). A row needs genuine
confirmation or reply wording and the company (and title, if given)
named in the message. Rejections come back as kind `rejection`,
never as confirmations. No match means an empty list, not a guess.

Duplicates are dropped by message-id, and by company + title +
canonical URL (tracking parameters are stripped before comparing).

## Setup

Configuration is environment variables only. Nothing is read from
or written to a config file, and the password is never logged.

| Variable | Required | Default | Meaning |
|---|---|---|---|
| `JAW_IMAP_HOST` | yes | None | IMAP server hostname |
| `JAW_IMAP_USER` | yes | None | Mailbox login, usually the address |
| `JAW_IMAP_PASSWORD` | yes | None | App password where offered |
| `JAW_IMAP_PORT` | no | `993` | IMAP port |
| `JAW_IMAP_USE_SSL` | no | `true` | Set `false` only for a server you control |
| `JAW_IMAP_FOLDER` | no | `INBOX` | Folder to scan; a dedicated alerts folder works well |

Set them in your shell or your secret manager, not in a committed
file:

```bash
export JAW_IMAP_HOST="outlook.office365.com"
export JAW_IMAP_USER="you@example.com"
export JAW_IMAP_PASSWORD="your-app-password"
python3 -m jaw_email scan --days 7
python3 -m jaw_email confirmations --company "Example Fintech Ltd" --title "Product Manager"
```

### Outlook / Microsoft 365

- Host `outlook.office365.com`, port `993`, SSL on.
- Turn on two-step verification for the Microsoft account first.
- Create an app password: Microsoft account → Security → Advanced
  security options → App passwords → create one, and use it as
  `JAW_IMAP_PASSWORD`. Menu names move; search the account pages
  for "app passwords" if the path differs.
- Honest limit: Microsoft is retiring basic authentication for many
  accounts. If login fails with an authentication error despite a
  correct app password, that account likely needs OAuth, which this
  package does not fake (see Limits).

### Yahoo Mail

- Host `imap.mail.yahoo.com`, port `993`, SSL on.
- Create an app password: Yahoo Account Security → Generate app
  password (or "Generate and manage app passwords"), name it, and
  use the generated password as `JAW_IMAP_PASSWORD`. Your normal
  account password will not work for IMAP.

### Self-hosted (Dovecot, Mailcow, and similar)

- Host is your mail server, port `993` for IMAP over SSL (or `143`
  with `JAW_IMAP_USE_SSL=false` only on a network you control:
  plain IMAP sends the password unencrypted).
- Use a dedicated mailbox or an app-specific password if your
  server supports one, so access can be revoked without changing
  your main password.

### Gmail, as an option

- Host `imap.gmail.com`, port `993`, SSL on.
- Enable IMAP in Gmail settings, turn on 2-Step Verification, then
  create an app password under Google Account → Security → App
  passwords. Workspace accounts may have app passwords disabled by
  an admin; then this lane cannot log in.

## Offline use and tests

Fixtures are synthetic `.eml` files with invented companies, plus a
small mbox. They prove the parsing path with no network:

```bash
cd email
python3 -m unittest discover -s tests -v
python3 -m jaw_email scan --mbox fixtures/alerts.mbox
python3 -m jaw_email scan --eml fixtures/linkedin_alert.eml
```

## Security notes

- Credentials come from the environment only. The code never writes
  them to disk, never logs them, redacts them from error messages,
  and keeps them out of `repr` output.
- The mailbox is selected read-only. Nothing is moved, flagged,
  marked read by design, or deleted.
- Use an app password, not your main password, so access can be
  revoked on its own. Anyone who can read the environment of the
  process can read the password; treat it like any other secret.
- Alert emails are untrusted input. Links in them are recorded, not
  followed, by this lane.

## Honest limits

- The live IMAP path is code-reviewed and wiring-tested with a fake
  IMAP object. It has not been run against a real account here.
  Test it on your own mailbox before relying on it.
- OAuth (Microsoft, Google, Yahoo) is provider-specific: each needs
  its own app registration and token flow. It is not implemented
  and not faked. Where a provider has disabled app passwords, this
  lane cannot log in until an OAuth adapter is added.
- Alert parsing is heuristic. LinkedIn, Indeed, and Glassdoor
  layouts, company career alerts, and labelled generic alerts are
  handled; a new layout may extract nothing rather than guess.
  Check `date_posted` against the posting itself when it matters.
- Relative hints ("3 days ago") are only as exact as the alert's
  wording. Explicit dates are preferred when the alert states one.
- A scan fetches at most `max_messages` recent messages (default
  500 for alerts, 1000 for confirmations) from one folder. Route
  alerts to a dedicated folder if your inbox is busy.
