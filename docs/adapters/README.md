# Job source adapters

Thirteen sources feed the discovery sweep. Each page covers the endpoint, the configuration it needs, and its quirks. Shared behaviour (normalisation, freshness rings, failure recording, de-duplication) is repeated on each page so any single page stands alone.

| Source | Configuration |
|---|---|
| [Greenhouse](greenhouse.md) | board_token |
| [Lever](lever.md) | site |
| [Ashby](ashby.md) | org |
| [Workday](workday.md) | tenant, wd_host, site |
| [SmartRecruiters](smartrecruiters.md) | company_id |
| [Workable](workable.md) | account |
| [Recruitee](recruitee.md) | company_slug |
| [Personio](personio.md) | company_slug, domain |
| [Breezy HR](breezy.md) | company_slug |
| [Hacker News Who is Hiring](hackernews.md) | month label |
| [JSearch](jsearch.md) | query, location, api key |
| [RSS and Atom feeds](rss.md) | feed URL, publisher name |
| [Nigerian job boards](nigeria-boards.md) | none, sweep schedule |
