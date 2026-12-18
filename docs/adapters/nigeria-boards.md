# Nigerian job boards adapter

Source adapter for the discovery sweep. Code lives in `discovery/`
(`ats.py` for company-board adapters, with `community.py`, `jsearch.py`,
`feeds.py` and `regional.py` for the rest). This page is the operator
summary: what to configure, what comes back, and what to watch.

## Endpoint

`Jobberman, MyJobMag and Hot Nigerian Jobs sweep list`

## Configuration

none, sweep schedule. Company-board adapters need one entry per company you want
watched; the employer seed list supplies the starting set, and setup
replaces the examples with the user's own targets.

## Notes

Regional sweep targets listed in discovery/regional.py. Some boards have no public feed, so they are manual-check entries in the sweep rather than silent scrapes.

## Behaviour shared by every adapter

- Postings are normalised to one shape: title, company, location,
  posting date, apply URL and description text.
- The freshness ring comes from the real posting date. When a source
  gives no date, the ring is marked unknown, never guessed from the
  fetch date.
- A failed fetch is recorded as a source failure with its reason. It
  never silently returns an empty board that looks like no jobs.
- Duplicate postings across sources are merged on company, title and
  location, keeping the earliest posting date and every apply link.
- Nothing here applies to a job. Discovery only finds and normalises;
  scoring, tailoring and sending happen later, behind the approval
  gate.
