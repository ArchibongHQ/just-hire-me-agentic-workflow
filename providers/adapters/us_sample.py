"""Optional free US sample for trying the jobs filters without a key."""
from urllib.parse import urlencode

from .free_feeds import (
    FreeFeedError, _FeedAdapter, _filter_rows, coerce_query, make_row,
)


def _salary_text(pay):
    low, high = pay.get("min"), pay.get("max")
    if not (low or high) or not pay.get("period"):
        return ""
    if low and high:
        amount = str(low) if low == high else f"{low}-{high}"
    else:
        amount = f"from {low}" if low else f"up to {high}"
    return f"{pay.get('currency') or ''} {amount}/{pay['period'].lower()}".strip()


class USSampleAdapter(_FeedAdapter):
    provider_id = "thejobsapi_sample"

    def search(self, query=None, now=None):
        q = coerce_query(query)
        if str(q["country_code"] or "").upper() != "US":
            raise FreeFeedError("The sample requires country_code='US'")
        city = (q["city"] or "").strip().casefold()
        params = {"limit": 100}
        rows = {}
        # One daily sample, at most five requests. Keep query terms local.
        seen = set()
        for _ in range(5):
            page = self._fetch("https://api.thejobsapi.com/v1/demo/jobs?" +
                               urlencode(params))
            if not isinstance(page, dict) or not isinstance(page.get("jobs"), list):
                raise FreeFeedError("Invalid US sample response")
            for job in page["jobs"]:
                if not isinstance(job, dict) or job.get("country") != "US":
                    continue
                places = job.get("locations") or []
                if city and not any(city in ((p.get("city") or "").casefold(),
                                             (p.get("label") or "").casefold())
                                    for p in places):
                    continue
                url = job.get("url") or ""
                if not (job.get("id") and job.get("title") and job.get("organization")
                        and url.startswith("https://")):
                    continue
                # Keep original periods in raw. Only annual amounts are comparable.
                salary = job.get("salary") or {}
                pay = salary if salary.get("period") == "YEAR" else {}
                rows[job["id"]] = make_row(
                    title=job["title"], company=job["organization"],
                    location=", ".join(p["label"] for p in places if p.get("label")),
                    remote=job.get("remote"), date_posted=job.get("posted_at"),
                    source_url=url, apply_url=url, provider=self.provider_id,
                    tier=self.tier,
                    raw={"salary": salary, "salary_text": _salary_text(salary)} if salary else {},
                    salary_min=pay.get("min") or None,
                    salary_max=pay.get("max"), salary_currency=pay.get("currency"))
            cursor = page.get("next_cursor")
            if not cursor:
                return _filter_rows(list(rows.values()), query, now=now)
            if cursor in seen:
                break
            seen.add(cursor)
            params["cursor"] = cursor
        raise FreeFeedError("Incomplete US sample. Try again after refresh.")
