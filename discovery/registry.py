"""Source registry: every discovery source, its family, and its contract.

One adapter per source. An adapter is a module (or object) providing:

* ``build_url(config) -> str`` -- or ``build_request(config)`` returning
  ``(url, body_dict)`` for POST endpoints such as Workday. ``config``
  is a plain dict of per-source settings (board token, feed URL, query).
* ``parse(payload, **context) -> list[dict]`` -- turn a fetched payload
  (dict/list/str/bytes, exactly as the endpoint returned it) into
  canonical job dicts (see ``canonical.py``). Parsing is pure: no
  network, no clock except an explicit ``now=`` argument, so fixtures
  fully determine the output.
* optionally ``fetch(config, opener=None) -> list[dict]`` -- build the
  URL, fetch through ``fetch.py``, parse. Fetching is the only impure
  step and is never exercised against the live network in tests.

Contract rules every adapter obeys:

1. Public endpoints and offered feeds only. No scraping rendered
   pages, no login walls, no CAPTCHA handling, no apply automation.
2. ``date_posted`` is first publication when the source exposes it;
   updates never pose as the posting date; unknown stays unknown.
3. Aggregator results label their ``publisher``; a listing whose
   publisher is a hunt-only platform is marked ``hunt_only``.
4. A source that needs a user-supplied key is off by default and
   refuses to run without one (see ``jsearch.py`` and ``budget.py``).
5. Failures are reported to source health (``health.py``), never
   swallowed into an empty-but-"successful" result.

Adapter families (breadth taxonomy):

* ``official`` -- the employer's own board via its ATS public endpoint.
  Highest trust, real posting dates, external apply page.
* ``aggregator`` -- a service republishing many employers' listings.
  Publisher must be labelled; dates may be republication dates.
* ``community`` -- community-run listings (for example the monthly
  Hacker News "Who is hiring?" thread). Human-written, parse loosely,
  verify before tailoring.
* ``regional_board`` -- a board serving one region or field, swept on
  a weekly manual cadence unless it offers a feed.
* ``talent_platform`` -- profile-first platforms; the user maintains a
  profile and the platform matches. Checklist-driven, not scraped.
* ``email_alert`` -- alerts delivered to the user's mailbox (job-board
  alerts, Google Alerts). The email date is never the posting date.
* ``manual`` -- deep-link only: the tool builds the link, the user
  browses. Used where no public endpoint exists or terms forbid
  automated access.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from urllib.parse import urlencode

from .canonical import SOURCE_FAMILIES

ACCESS_MODES = ("public_api", "feed", "email", "keyed_api", "manual")
APPLY_MODES = ("external", "hunt_only", "manual", "profile")


@dataclass(frozen=True)
class SourceDefinition:
    """One registered discovery source."""

    id: str
    name: str
    family: str            # one of canonical.SOURCE_FAMILIES
    tier: str              # "A" official boards, "B" feeds/aggregators,
                           # "C" manual/weekly sweeps
    access_mode: str       # one of ACCESS_MODES
    apply_mode: str        # one of APPLY_MODES
    cadence_hours: float   # default scheduler cadence
    adapter: str           # module in this package implementing it
    requires_key: bool = False
    enabled_default: bool = True
    config_keys: tuple = ()   # config dict keys the adapter expects
    tos_note: str = ""
    homepage: str = ""

    def __post_init__(self):
        if self.family not in SOURCE_FAMILIES:
            raise ValueError(f"{self.id}: unknown family {self.family!r}")
        if self.access_mode not in ACCESS_MODES:
            raise ValueError(
                f"{self.id}: unknown access_mode {self.access_mode!r}")
        if self.apply_mode not in APPLY_MODES:
            raise ValueError(
                f"{self.id}: unknown apply_mode {self.apply_mode!r}")
        if self.cadence_hours <= 0:
            raise ValueError(f"{self.id}: cadence_hours must be positive")
        if self.requires_key and self.enabled_default:
            raise ValueError(
                f"{self.id}: a keyed source must be off by default")

    def to_dict(self):
        data = asdict(self)
        data["config_keys"] = list(self.config_keys)
        return data


_ATS_NOTE = ("Public board endpoint served to anonymous visitors; "
             "one sweep per cadence; apply on the employer's page.")

_SOURCES = [
    # --- Tier A: official ATS boards -------------------------------------
    SourceDefinition(
        id="greenhouse", name="Greenhouse", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=4,
        adapter="discovery.ats", config_keys=("board_token", "company"),
        tos_note=_ATS_NOTE, homepage="https://boards.greenhouse.io"),
    SourceDefinition(
        id="lever", name="Lever", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=4,
        adapter="discovery.ats", config_keys=("site", "company"),
        tos_note=_ATS_NOTE, homepage="https://jobs.lever.co"),
    SourceDefinition(
        id="ashby", name="Ashby", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=4,
        adapter="discovery.ats", config_keys=("org", "company"),
        tos_note=_ATS_NOTE, homepage="https://jobs.ashbyhq.com"),
    SourceDefinition(
        id="workday", name="Workday", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats",
        config_keys=("tenant", "site", "company", "wd_host"),
        tos_note=("Public careers-site JSON endpoint (POST); relative "
                  "posted-on wording is kept as a hint. " + _ATS_NOTE),
        homepage="https://www.myworkdayjobs.com"),
    SourceDefinition(
        id="smartrecruiters", name="SmartRecruiters", family="official",
        tier="A", access_mode="public_api", apply_mode="external",
        cadence_hours=6, adapter="discovery.ats",
        config_keys=("company_id", "company"), tos_note=_ATS_NOTE,
        homepage="https://jobs.smartrecruiters.com"),
    SourceDefinition(
        id="workable", name="Workable", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats", config_keys=("account", "company"),
        tos_note=_ATS_NOTE, homepage="https://apply.workable.com"),
    SourceDefinition(
        id="recruitee", name="Recruitee", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats", config_keys=("company_slug", "company"),
        tos_note=_ATS_NOTE, homepage="https://recruitee.com"),
    SourceDefinition(
        id="personio", name="Personio", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats", config_keys=("company_slug", "company"),
        tos_note=("Public XML job feed the board itself publishes. "
                  + _ATS_NOTE),
        homepage="https://www.personio.com"),
    SourceDefinition(
        id="breezy", name="Breezy HR", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats", config_keys=("company_slug", "company"),
        tos_note=_ATS_NOTE, homepage="https://breezy.hr"),
    SourceDefinition(
        id="bamboohr", name="BambooHR", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats_selected",
        config_keys=("company_slug", "company"), tos_note=_ATS_NOTE,
        homepage="https://www.bamboohr.com"),
    SourceDefinition(
        id="jazzhr", name="JazzHR", family="official", tier="A",
        access_mode="feed", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats_selected",
        config_keys=("company_slug", "company"),
        tos_note=("Public XML jobs feed for the employer's board; "
                  "one sweep per cadence; apply on the employer's page."),
        homepage="https://www.jazzhr.com"),
    SourceDefinition(
        id="teamtailor", name="Teamtailor", family="official", tier="A",
        access_mode="feed", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats_selected",
        config_keys=("company_slug", "company"),
        tos_note=("Public JSON feed the career site publishes. "
                  + _ATS_NOTE),
        homepage="https://www.teamtailor.com"),
    SourceDefinition(
        id="pinpoint", name="Pinpoint", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats_selected",
        config_keys=("company_slug", "company"), tos_note=_ATS_NOTE,
        homepage="https://www.pinpointhq.com"),
    SourceDefinition(
        id="rippling", name="Rippling", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=6,
        adapter="discovery.ats_selected",
        config_keys=("board_slug", "company"), tos_note=_ATS_NOTE,
        homepage="https://ats.rippling.com"),
    SourceDefinition(
        id="icims", name="iCIMS", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=12,
        adapter="discovery.ats_selected",
        config_keys=("portal", "company"),
        tos_note=("Server-rendered public list, one page per sweep; "
                  "a bot shell parses to zero and is recorded, never "
                  "treated as proof roles closed. Apply on the "
                  "employer's page."),
        homepage="https://www.icims.com"),
    SourceDefinition(
        id="successfactors", name="SAP SuccessFactors", family="official",
        tier="A", access_mode="feed", apply_mode="external",
        cadence_hours=12, adapter="discovery.ats_selected",
        config_keys=("host", "company"),
        tos_note=("Public feed on the employer's own careers host; "
                  "the feed states no posting date, so dates stay "
                  "unknown. Apply on the employer's page."),
        homepage="https://www.sap.com/products/hcm.html"),
    SourceDefinition(
        id="oracle_hcm", name="Oracle HCM", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=12,
        adapter="discovery.ats_selected",
        config_keys=("host", "site_number", "company"),
        tos_note=_ATS_NOTE, homepage="https://www.oracle.com/human-capital-management/"),
    SourceDefinition(
        id="adp", name="ADP Workforce Now", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=12,
        adapter="discovery.ats_selected",
        config_keys=("cid", "cc_id", "company", "lang"),
        tos_note=_ATS_NOTE, homepage="https://workforcenow.adp.com"),
    SourceDefinition(
        id="phenom", name="Phenom", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=12,
        adapter="discovery.ats_selected",
        config_keys=("host", "company"),
        tos_note=("Public search endpoint on the employer's branded "
                  "careers host; some tenants refuse it, and that "
                  "failure is recorded as degraded. " + _ATS_NOTE),
        homepage="https://www.phenom.com"),
    SourceDefinition(
        id="eightfold", name="Eightfold", family="official", tier="A",
        access_mode="public_api", apply_mode="external", cadence_hours=12,
        adapter="discovery.ats_selected",
        config_keys=("host", "domain", "company"),
        tos_note=("Public career-site search; the domain value comes "
                  "from the employer's own careers link, never "
                  "guessed. " + _ATS_NOTE),
        homepage="https://eightfold.ai"),
    # --- Tier B: feeds, community, aggregators, alerts -------------------
    SourceDefinition(
        id="rss", name="RSS/Atom feed (generic)", family="aggregator",
        tier="B", access_mode="feed", apply_mode="external",
        cadence_hours=6, adapter="discovery.feeds",
        config_keys=("feed_url", "company", "publisher"),
        tos_note=("Only feeds the publisher offers for syndication; "
                  "publisher is labelled on every job."),
        homepage=""),
    SourceDefinition(
        id="hn_who_is_hiring", name="Hacker News Who is hiring?",
        family="community", tier="B", access_mode="public_api",
        apply_mode="external", cadence_hours=12,
        adapter="discovery.community", config_keys=("story_id",),
        tos_note=("Public Hacker News / Algolia API; human-written "
                  "posts, verify details on the employer's page."),
        homepage="https://news.ycombinator.com"),
    SourceDefinition(
        id="github_jobs", name="GitHub hiring issues",
        family="community", tier="B", access_mode="public_api",
        apply_mode="external", cadence_hours=12,
        adapter="discovery.reach", config_keys=("query",),
        tos_note=("Public GitHub REST API, keyless: unauthenticated "
                  "requests for public data are limited to 60 per "
                  "hour per IP (checked 14 Dec 2026). One sweep per "
                  "cadence, attribution kept on every job."),
        homepage="https://github.com"),
    SourceDefinition(
        id="reddit_jobs", name="Reddit hiring threads (manual)",
        family="community", tier="C", access_mode="manual",
        apply_mode="manual", cadence_hours=24,
        adapter="discovery.reach", config_keys=("subreddit", "query"),
        tos_note=("Manual deep-link only. Reddit blocks "
                  "unauthenticated API traffic and requires approved "
                  "OAuth access (terms checked 14 Dec 2026), so "
                  "nothing is fetched or scraped keyless. Payloads "
                  "from the user's own approved OAuth client can be "
                  "parsed, with Reddit attribution kept."),
        homepage="https://www.reddit.com"),
    SourceDefinition(
        id="google_alerts", name="Google Alerts (email)",
        family="email_alert", tier="B", access_mode="email",
        apply_mode="external", cadence_hours=6,
        adapter="discovery.alerts", config_keys=("query",),
        tos_note=("Alerts the user created, delivered to the user's "
                  "mailbox; email date is never the posting date."),
        homepage="https://www.google.com/alerts"),
    SourceDefinition(
        id="jsearch", name="JSearch (keyed aggregator)",
        family="aggregator", tier="B", access_mode="keyed_api",
        apply_mode="external", cadence_hours=12,
        adapter="discovery.jsearch", requires_key=True,
        enabled_default=False, config_keys=("query",),
        tos_note=("Optional, off without the user's own API key; every "
                  "result labels its publisher; hunt-only publishers "
                  "stay hunt-only. Paid-source budget guard applies."),
        homepage="https://rapidapi.com/letscrape-6bRBa3QguO5/api/jsearch"),
    # --- Tier C: manual, regional, talent platforms ----------------------
    SourceDefinition(
        id="yc_work_at_a_startup", name="YC Work at a Startup",
        family="manual", tier="C", access_mode="manual",
        apply_mode="manual", cadence_hours=24,
        adapter="discovery.registry", config_keys=("query", "role"),
        tos_note=("Deep-link/manual only: no scraping. The tool builds "
                  "the search link; the user browses and applies "
                  "there or on the startup's own page."),
        homepage="https://www.workatastartup.com/jobs"),
    SourceDefinition(
        id="regional_boards", name="Regional / field boards (weekly sweep)",
        family="regional_board", tier="C", access_mode="manual",
        apply_mode="manual", cadence_hours=168,
        adapter="discovery.regional", config_keys=("boards",),
        tos_note=("Weekly manual sweep of boards serving the user's "
                  "region or field, unless a board offers a feed "
                  "(then register it under rss). No crawling boards "
                  "that forbid it."),
        homepage=""),
    SourceDefinition(
        id="talent_platforms", name="Talent platforms (profile-first)",
        family="talent_platform", tier="C", access_mode="manual",
        apply_mode="profile", cadence_hours=168,
        adapter="discovery.regional", config_keys=("platforms",),
        tos_note=("Profile-first platforms (examples: Andela, Turing). "
                  "The user maintains the profile; nothing is scraped "
                  "and no application is automated."),
        homepage=""),
    SourceDefinition(
        id="linkedin", name="LinkedIn (hunt-only)", family="manual",
        tier="C", access_mode="manual", apply_mode="hunt_only",
        cadence_hours=24, adapter="discovery.mirror",
        config_keys=(),
        tos_note=("Hunt-only, always: find the role and its posting "
                  "date, then hunt the external mirror. Never Easy "
                  "Apply, never in-platform application, no scraping."),
        homepage="https://www.linkedin.com/jobs"),
    SourceDefinition(
        id="indeed", name="Indeed (hunt-only)", family="manual",
        tier="C", access_mode="manual", apply_mode="hunt_only",
        cadence_hours=24, adapter="discovery.mirror", config_keys=(),
        tos_note=("Hunt-only: find the role, then hunt the external "
                  "mirror on the employer's board. No apply "
                  "automation, no scraping."),
        homepage="https://www.indeed.com"),
]

REGISTRY = {source.id: source for source in _SOURCES}

ATS_SOURCE_IDS = (
    "greenhouse", "lever", "ashby", "workday", "smartrecruiters",
    "workable", "recruitee", "personio", "breezy",
    "bamboohr", "jazzhr", "teamtailor", "pinpoint", "rippling",
    "icims", "successfactors", "oracle_hcm", "adp", "phenom",
    "eightfold",
)


def get_source(source_id):
    try:
        return REGISTRY[source_id]
    except KeyError:
        raise KeyError(
            f"unknown source {source_id!r}; known: {sorted(REGISTRY)}"
        ) from None


def list_sources(*, family=None, tier=None, enabled_only=False):
    sources = list(REGISTRY.values())
    if family:
        sources = [s for s in sources if s.family == family]
    if tier:
        sources = [s for s in sources if s.tier == tier]
    if enabled_only:
        sources = [s for s in sources if s.enabled_default]
    return sources


def validate_adapter(source_id, adapter):
    """Check an adapter object satisfies the contract for ``source_id``.

    Returns a list of problems (empty means the contract is met).
    Manual sources need no parser; keyed sources must expose a way to
    refuse running without a key (``fetch`` raising is enough, checked
    by their own tests, not here).
    """
    source = get_source(source_id)
    problems = []
    if source.access_mode == "manual":
        return problems
    if not (callable(getattr(adapter, "build_url", None))
            or callable(getattr(adapter, "build_request", None))):
        problems.append(
            f"{source_id}: adapter needs build_url(config) or "
            "build_request(config)")
    if not callable(getattr(adapter, "parse", None)):
        problems.append(
            f"{source_id}: adapter needs parse(payload, **context)")
    return problems


def yc_deep_link(query="", role="", location=""):
    """Deep link into YC Work at a Startup job search (manual source).

    No scraping: this only builds the URL the user opens. YC listings
    found this way are entered manually (or via the startup's own ATS
    board, which then becomes a Tier A seed).
    """
    params = {}
    if query:
        params["query"] = query
    if role:
        params["role"] = role
    if location:
        params["location"] = location
    base = "https://www.workatastartup.com/jobs"
    return f"{base}?{urlencode(params)}" if params else base
