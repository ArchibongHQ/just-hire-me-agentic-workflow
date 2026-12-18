---
name: job-sources
version: 1.0.0
description: Run the discovery sweep across the thirteen job source adapters. Configure boards, record failures honestly, never guess a posting date.
---

# Job sources

Load this skill when setting up or running a hunt sweep. The adapter
pages in `docs/adapters/` are the per-source reference; this skill is
the operating order.

## The thirteen sources

Greenhouse, Lever, Ashby, Workday, SmartRecruiters, Workable,
Recruitee, Personio and Breezy HR are company-board adapters: one
config entry per company watched. Hacker News Who is Hiring, JSearch,
RSS and Atom feeds, and the Nigerian boards sweep are the wide-net
sources. JSearch is the only one that needs a key, and the key comes
from the user's secure store.

## Operating rules

- Freshness rings come from real posting dates. No date means ring
  unknown, stated as unknown. Never use the fetch date or an alert
  email date as the posting date.
- A source that fails is recorded with its reason and shown in source
  health. An empty result from a failed fetch must never read as
  "no jobs today".
- De-duplicate across sources on company, title and location. Keep
  the earliest date and every apply link.
- Respect each source's pace. Workday paging stays small, keyed calls
  check the budget first, and no source gets hammered to fill a quota.
- Discovery never applies, never messages, and never creates accounts.
  It finds and normalises. Everything after that sits behind scoring,
  the checklist and the approval gate.
- When a board the user cares about has no adapter, say so plainly
  and add it as a manual-check sweep entry rather than scraping
  against its terms.
