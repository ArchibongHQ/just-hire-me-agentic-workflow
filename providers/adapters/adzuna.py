"""Adzuna adapter: key-gated, Nigeria verified unsupported.

Checked live 13 Dec 2026 against Adzuna's official OpenAPI spec:
supported countries are gb, us, at, au, be, br, ca, ch, de, es, fr,
in, it, mx, nl, nz, pl, sg, za. Nigeria (ng) is not supported; the
only African market is South Africa. This adapter refuses ng plainly
instead of returning empty results that look like no jobs.

Free tier needs app_id plus app_key from developer.adzuna.com.
Attribution: every row labelled Adzuna with its redirect URL.
Predicted salaries (Jobsworth) are labelled predicted.
"""
import json
import os
import urllib.parse
import urllib.request

SUPPORTED_COUNTRIES = ("gb", "us", "at", "au", "be", "br", "ca", "ch",
                       "de", "es", "fr", "in", "it", "mx", "nl", "nz",
                       "pl", "sg", "za")
API_ROOT = "https://api.adzuna.com/v1/api"


class AdzunaError(RuntimeError):
    pass


def parse_adzuna_jobs(payload):
    from .free_feeds import make_row
    rows = []
    for item in (payload or {}).get("results") or []:
        if not isinstance(item, dict):
            continue
        predicted = str(item.get("salary_is_predicted")) == "1"
        rows.append(make_row(
            title=str(item.get("title") or "").strip(),
            company=str((item.get("company") or {})
                        .get("display_name") or "").strip(),
            location=(item.get("location") or {}).get("display_name"),
            remote=None,
            salary_min=item.get("salary_min"),
            salary_max=item.get("salary_max"),
            date_posted=str(item.get("created") or "")[:10] or None,
            apply_url=item.get("redirect_url"),
            source_url=item.get("redirect_url"),
            provider="adzuna", tier="keyed_free", is_recruiter=False,
            raw={"attribution": "Source: Adzuna",
                 "salary_label": ("Adzuna Jobsworth predicted salary, "
                                  "estimate" if predicted
                                  else "salary as stated")}))
    return rows


class AdzunaAdapter:
    provider_id = "adzuna"
    tier = "keyed_free"
    cost_rank = 1

    def __init__(self, transport=None, env=None):
        self.transport = transport
        self.env = env if env is not None else os.environ

    def is_connected(self):
        return bool(self.env.get("ADZUNA_APP_ID")
                    and self.env.get("ADZUNA_APP_KEY"))

    def search(self, country="gb", what="product manager", page=1,
               results_per_page=50):
        country = str(country or "").lower()
        if country == "ng":
            raise AdzunaError(
                "Adzuna does not support Nigeria (verified 13 Dec "
                "2026 against its official country list). Use "
                "Nigerian boards and aggregators for Nigeria; "
                "Adzuna covers South Africa (za) in Africa.")
        if country not in SUPPORTED_COUNTRIES:
            raise AdzunaError(
                f"Adzuna country {country!r} not supported. "
                f"Supported: {', '.join(SUPPORTED_COUNTRIES)}")
        if not self.is_connected():
            raise AdzunaError(
                "Adzuna needs ADZUNA_APP_ID and ADZUNA_APP_KEY "
                "(free tier at developer.adzuna.com). Free flow "
                "continues on keyless sources.")
        params = urllib.parse.urlencode({
            "app_id": self.env["ADZUNA_APP_ID"],
            "app_key": self.env["ADZUNA_APP_KEY"],
            "what": what, "results_per_page": results_per_page})
        url = f"{API_ROOT}/jobs/{country}/search/{page}?{params}"
        if self.transport:
            payload = self.transport("GET", url,
                                     {"Accept": "application/json"},
                                     None)
        else:
            request = urllib.request.Request(
                url, headers={"Accept": "application/json"})
            with urllib.request.urlopen(request, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        return parse_adzuna_jobs(payload)
