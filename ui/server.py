#!/usr/bin/env python3
"""Just Hire Me local web UI.

Local-first screens for the agentic workflow: Review, Pipeline,
Providers, Referrals, Tracker, Settings. Python standard library only, so the
install is "python3 ui/server.py" and nothing else. It reads and
writes the same SQLite state store as the MCP server (JAW_DB_PATH).

Safety model, same as the MCP layer:
- Binds 127.0.0.1 by default. No account, no cloud.
- Reading pages needs no token. Every change needs the user token:
  unlock once per browser session with JAW_USER_TOKEN. The token is
  kept server-side in memory; the cookie holds only a random session
  id (HttpOnly, SameSite=Strict). Forms carry a CSRF token.
- If JAW_USER_TOKEN is not set, every change is refused, exactly as
  the MCP server refuses user-only tools. Automation that reaches
  this UI without the token cannot approve anything.
- Approve All covers the auto-queue only (Ring 1 and Ring 2 roles
  awaiting approval, never blacklisted). Manual browse is never
  bulk-approved; each such role moves one at a time.
- Automatic applications is a Settings toggle, OFF by default.
  Only the unlocked user can turn it on, with a confirm tick, and
  set its preset parameters. Nobody enables it for the user.
- Needs-handoff roles are discarded, not parked: Pipeline shows
  them in their own Discarded section with the reason, out of
  every active count, and they offer no approve action.
- Every list is paged server-side (?per=10/25/50, ?p_<section>=N)
  and every table sits in a bounded panel with a sticky header,
  so no tab grows into endless scroll. Density and theme are
  query params saved to a cookie; dark follows the system by
  default. No JavaScript is needed for any of it.
- Settings carries the master CV file card: PDF and DOCX twins
  with size, pages and hash, upload and download, plus the
  allow_text_fallback consent (OFF by default). Pipeline packet
  cards show the exact CV file to upload with a download; the
  design is the uploaded master, never a plain re-render.
- Submission alerts deep-link here: /tracker?job=<id> with an
  #evidence-<evidence_id> fragment jumps pagination to the page
  holding that row, highlights the row and its card, and opens
  the evidence panel. Settings carries the alert toggle (ON by
  default), channel, webhook URL, quiet hours, timezone and the
  tracker base URL used in alert links.
- The Providers page is read-only and spends nothing: capability
  probe, Top 10 strong fits and best paying tables from stored jobs,
  the corpus salary benchmark card, exec cards, and outreach drafts.
  Provider fetches happen through the MCP provider tools, where a
  paid/quota-exhausted/unconnected tier pivots to the next
  free/default adapter instead of stalling the hunt.
"""

import csv
import html
import hmac
import io
import json
import os
import secrets
import sys
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "state"))
sys.path.append(str(Path(__file__).resolve().parent.parent))
from jaw_state import Store  # noqa: E402

try:
    from providers import service as provider_service  # noqa: E402
except Exception:  # providers package missing: page says so plainly
    provider_service = None

try:
    import instrument_page  # noqa: E402
    from jaw_platform import instrument as _instrument  # noqa: E402
except Exception:  # instrument surface unavailable: page says so
    instrument_page = None
    _instrument = None

RING_LABELS = {
    "ring1": "Ring 1: posted in the last 24 hours",
    "ring2": "Ring 2: posted 1 to 7 days ago",
    "ring3": "Manual browse: posted 8 to 30 days ago",
    "unknown": "Posting date unknown",
    "stale": "Stale: over 30 days old",
}
ELIGIBILITY_LABELS = {
    "home_country": "Home country",
    "region": "Your region",
    "nigeria": "Home country",      # legacy tag
    "emea_africa": "Your region",   # legacy tag
    "worldwide": "Worldwide",
    "relocation_sponsorship": "Relocation + sponsorship",
    "country_restricted": "Country-restricted",
    "unclear": "Eligibility unclear",
}
# Detailed tracker columns: the human tracker set first (position,
# company, industry, role, location, dates, connections, cover letter,
# resume upload, variant and form, salary range, notes, status pill,
# latest word, contact 1, SHADE), then priority and flag, then the
# workflow extras (fit, ring, ATS, eligibility, source, follow-up).
TRACKER_FIELDS = [
    "id", "title", "company", "industry", "role_family", "location",
    "work_mode", "date_posted", "applied_at", "connections",
    "cover_letter", "resume_upload", "resume_variant",
    "resume_form_filled", "salary_range", "notes", "display_status",
    "status", "latest_word", "latest_word_date", "contact_name",
    "contact_email", "shade", "priority", "flag", "fit_score", "ring",
    "ats_score", "eligibility", "source", "follow_up_date",
    "application_method", "salary_answer", "salary_answer_currency",
    "salary_answer_source", "confirmation_text", "stage",
    "evidence_status", "evidence_missing", "dispatch_status",
]
TRACKER_LABELS = {
    "id": "ID", "title": "Position", "company": "Company",
    "industry": "Industry", "role_family": "Role",
    "location": "Location", "work_mode": "Work mode",
    "date_posted": "Date Posted", "applied_at": "Date Applied",
    "connections": "Connections?", "cover_letter": "Cover Letter",
    "resume_upload": "Resume upload?",
    "resume_variant": "Resume variant",
    "resume_form_filled": "Resume Form?",
    "salary_range": "Salary Range", "notes": "Notes",
    "display_status": "Status", "status": "Pipeline status",
    "latest_word": "Latest word", "latest_word_date": "Latest date",
    "contact_name": "Contact 1", "contact_email": "Contact email",
    "shade": "SHADE", "priority": "Priority", "flag": "Flag",
    "fit_score": "Fit", "ring": "Ring", "ats_score": "ATS",
    "eligibility": "Eligibility", "source": "Source",
    "follow_up_date": "Follow-up",
    "application_method": "Application method",
    "salary_answer": "Salary answer",
    "salary_answer_currency": "Salary answer currency",
    "salary_answer_source": "Salary answer source",
    "confirmation_text": "Confirmation", "stage": "Stage",
    "evidence_status": "Evidence", "evidence_missing": "Evidence missing",
    "dispatch_status": "Dispatch",
}
EDITABLE_TRACKER = ["location", "work_mode", "industry", "role_family",
                    "connections", "cover_letter_mode", "resume_variant",
                    "resume_upload", "resume_form_filled", "latest_word",
                    "latest_word_date", "contact_name", "contact_email",
                    "shade", "priority", "flag", "follow_up_date",
                    "notes"]
TRACKER_SELECTS = {
    "cover_letter_mode": ["", "yes", "no", "website", "no option",
                          "unknown"],
    "resume_upload": ["", "yes", "no", "unknown"],
    "resume_form_filled": ["", "yes", "no", "Indeed", "unknown"],
    "priority": ["", "high", "normal", "low"],
}


def _load_tracker_helper():
    """Load pipeline/tracker.py by path, without the package init."""
    try:
        import importlib.util
        path = (Path(__file__).resolve().parent.parent
                / "pipeline" / "tracker.py")
        spec = importlib.util.spec_from_file_location(
            "jaw_tracker_helper", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception:
        return None


_TRACKER = _load_tracker_helper()

CSS = """
/* Design system. Skills applied: baseline-ui, fixing-accessibility,
   web-design-guidelines, fixing-motion-performance, fix-layout-shift,
   mobile-native, emil-design-eng, apple-design, design-taste-frontend,
   impeccable. Type scale 12/13/15/17/20, spacing on a 4/8 rhythm,
   one accent, no gradients, transform/opacity motion only. */
:root{color-scheme:light;
--bg:#f6f7f9;--card:#fff;--ink:#17202a;--muted:#4b5b6a;--line:#cbd5dd;
--accent:#14532d;--accent2:#166534;--on-accent:#fff;--warn:#92400e;
--bad:#991b1b;--chip:#eef2f5;--focus:#1d4ed8;
--good-bg:#dcfce7;--good-ink:#14532d;--warn-bg:#fef3c7;--warn-ink:#713f12;
--bad-bg:#fee2e2;--bad-ink:#7f1d1d;--sent-bg:#dbeafe;--sent-ink:#1e3a5f;
--interview-bg:#e0e7ff;--interview-ink:#312e81;--phone-bg:#fae8ff;
--phone-ink:#581c87;--shadow:0 1px 2px rgb(23 32 42/.06);
--s1:4px;--s2:8px;--s3:12px;--s4:16px;--s5:24px;--s6:32px;
--pad-card:16px;--pad-cell:6px 8px;--header-h:64px}
html[data-theme="dark"]{color-scheme:dark;
--bg:#0f141a;--card:#171e27;--ink:#e8eef4;--muted:#a9bccb;--line:#33465a;
--accent:#4ade80;--accent2:#15803d;--on-accent:#fff;--warn:#fbbf24;
--bad:#b91c1c;--chip:#243140;--focus:#7dd3fc;
--good-bg:#14532d;--good-ink:#dcfce7;--warn-bg:#713f12;--warn-ink:#fef3c7;
--bad-bg:#7f1d1d;--bad-ink:#fee2e2;--sent-bg:#1e3a5f;--sent-ink:#dbeafe;
--interview-bg:#312e81;--interview-ink:#e0e7ff;--phone-bg:#581c87;
--phone-ink:#fae8ff;--shadow:0 1px 2px rgb(0 0 0/.4)}
@media(prefers-color-scheme:dark){html[data-theme="auto"]{color-scheme:dark;
--bg:#0f141a;--card:#171e27;--ink:#e8eef4;--muted:#a9bccb;--line:#33465a;
--accent:#4ade80;--accent2:#15803d;--on-accent:#fff;--warn:#fbbf24;
--bad:#b91c1c;--chip:#243140;--focus:#7dd3fc;
--good-bg:#14532d;--good-ink:#dcfce7;--warn-bg:#713f12;--warn-ink:#fef3c7;
--bad-bg:#7f1d1d;--bad-ink:#fee2e2;--sent-bg:#1e3a5f;--sent-ink:#dbeafe;
--interview-bg:#312e81;--interview-ink:#e0e7ff;--phone-bg:#581c87;
--phone-ink:#fae8ff;--shadow:0 1px 2px rgb(0 0 0/.4)}}
html[data-theme="light"]{color-scheme:light}
html[data-density="compact"]{--pad-card:10px;--pad-cell:3px 8px;--s4:10px}
*{box-sizing:border-box}
html{overflow-x:hidden;scroll-padding-top:calc(var(--header-h) + 56px)}
body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",
Roboto,"Helvetica Neue",Arial,sans-serif;background:var(--bg);
color:var(--ink);overflow-x:hidden;-webkit-tap-highlight-color:transparent;
touch-action:manipulation}
h1,h2,h3{text-wrap:balance;line-height:1.25}
p,.meta{text-wrap:pretty}
.skip{position:absolute;left:var(--s2);top:-64px;z-index:60;
background:var(--card);color:var(--ink);border:2px solid var(--focus);
border-radius:8px;padding:10px 14px;min-height:40px}
.skip:focus{top:var(--s2)}
:focus-visible{outline:3px solid var(--focus);outline-offset:2px;
border-radius:4px}
header{position:sticky;top:0;z-index:40;background:var(--card);
border-bottom:1px solid var(--line);
padding:10px max(16px,env(safe-area-inset-right)) 10px
max(16px,env(safe-area-inset-left));
display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;
min-height:var(--header-h)}
header h1{font-size:18px;margin:0}header .sub{color:var(--muted);font-size:13px}
nav{display:flex;flex-wrap:wrap;gap:6px;margin-left:auto;min-width:0}
nav a,.pager a,.pager span.off,.prefs a{display:inline-flex;align-items:center;
min-height:40px;padding:6px 12px;border-radius:999px;text-decoration:none;
color:var(--ink);border:1px solid var(--line);background:var(--card);
font-size:14px;transition:transform 150ms ease-out,opacity 150ms ease-out}
nav a:hover,.pager a:hover,.prefs a:hover{opacity:.82}
nav a:active,.pager a:active,.prefs a:active,button:active{transform:scale(.98)}
nav a.on{background:var(--accent2);color:var(--on-accent);
border-color:var(--accent2);font-weight:600}
.prefs{display:flex;flex-wrap:wrap;gap:6px;align-items:center;
font-size:13px;color:var(--muted)}
.prefs a[aria-current="true"]{background:var(--chip);font-weight:700;
border-color:var(--muted)}
main{max-width:1080px;margin:0 auto;
padding:16px max(16px,env(safe-area-inset-right))
calc(24px + env(safe-area-inset-bottom))
max(16px,env(safe-area-inset-left));min-width:0}
footer{max-width:1080px;margin:0 auto;padding:0 16px 32px;
color:var(--muted);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;
padding:var(--pad-card);margin:0 0 12px;box-shadow:var(--shadow);
min-width:0;overflow-wrap:break-word}
.card h3{margin:0 0 4px;font-size:16px}.meta{color:var(--muted);font-size:13px}
.chip{display:inline-block;background:var(--chip);color:var(--ink);
border-radius:999px;padding:2px 9px;font-size:12px;margin:2px 4px 2px 0;
white-space:nowrap;font-variant-numeric:tabular-nums}
.chip.good{background:var(--good-bg);color:var(--good-ink)}
.chip.warn{background:var(--warn-bg);color:var(--warn-ink)}
.chip.bad{background:var(--bad-bg);color:var(--bad-ink)}
button{background:var(--accent2);color:var(--on-accent);border:0;
border-radius:8px;padding:8px 14px;min-height:40px;font-size:14px;
cursor:pointer;transition:transform 150ms ease-out,opacity 150ms ease-out}
button:hover{opacity:.9}
button.ghost{background:var(--card);color:var(--ink);
border:1px solid var(--line)}
button.danger{background:var(--bad);color:#fff}
form.inline{display:inline-block;margin:4px 6px 0 0}
input,select,textarea{font:inherit;font-size:16px;min-height:40px;
padding:7px 9px;border:1px solid var(--line);border-radius:8px;
max-width:100%;background:var(--card);color:var(--ink)}
textarea{width:100%}
label{display:block;font-size:13px;color:var(--muted);margin:10px 0 3px}
label:has(>input[type=checkbox]){display:flex;gap:8px;align-items:center;
min-height:40px;color:var(--ink);font-size:14px;cursor:pointer}
input[type=checkbox]{width:20px;height:20px;min-height:20px;
accent-color:var(--accent2);flex:none}
table{border-collapse:collapse;width:100%;font-size:13px;
font-variant-numeric:tabular-nums}
th,td{border-bottom:1px solid var(--line);padding:var(--pad-cell);
text-align:left;vertical-align:top;overflow-wrap:break-word}
th{white-space:nowrap;background:var(--card)}
thead th{position:sticky;top:0;z-index:3}
/* Bounded panels: no list or table grows the page without limit. */
.scroll{overflow:auto;max-height:min(70dvh,640px);
overscroll-behavior:contain;scrollbar-gutter:stable;border-radius:8px}
.scroll:focus-visible{outline-offset:-3px}
.notice{border-radius:10px;padding:10px 14px;margin:0 0 12px;font-size:14px}
.notice.ok{background:var(--good-bg);color:var(--good-ink)}
.notice.err{background:var(--bad-bg);color:var(--bad-ink)}
.counts{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 14px;
font-variant-numeric:tabular-nums}
.counts.toolbar{position:sticky;top:var(--header-h);z-index:30;
background:var(--bg);padding:8px 0}
.count{background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:8px 14px;min-height:64px}
.count b{font-size:20px;display:block;line-height:1.2}
.pager{display:flex;flex-wrap:wrap;gap:6px;align-items:center;
margin:8px 0 16px;font-size:13px;color:var(--muted);
font-variant-numeric:tabular-nums}
.pager .showing{font-weight:600;color:var(--ink);margin-right:4px}
.pager span.off{opacity:.45}
.pager a[aria-current="true"]{background:var(--chip);font-weight:700;
border-color:var(--muted)}
details{margin-top:8px}
summary{cursor:pointer;color:var(--accent);font-size:14px;
min-height:40px;display:flex;align-items:center}
pre{white-space:pre-wrap;word-break:break-word;background:var(--chip);
color:var(--ink);border-radius:8px;padding:10px;font-size:13px;
max-height:min(60dvh,480px);overflow:auto;overscroll-behavior:contain}
h2{font-size:17px;margin:24px 0 10px;scroll-margin-top:calc(var(--header-h) + 8px)}
h2:first-child{margin-top:0}
a{overflow-wrap:anywhere;color:var(--accent)}
table.stack td:first-child{font-weight:600}
table.tracker{min-width:3400px}
table.tracker th{white-space:nowrap}
table.tracker td{min-width:88px;background:var(--card)}
table.tracker th:nth-child(1),table.tracker td:nth-child(1){
position:sticky;left:0;z-index:2;min-width:56px;width:56px}
table.tracker th:nth-child(2),table.tracker td:nth-child(2){
position:sticky;left:56px;z-index:2;min-width:180px;width:180px;
box-shadow:1px 0 0 var(--line)}
table.tracker thead th:nth-child(1),table.tracker thead th:nth-child(2){z-index:5}
.pill{display:inline-block;border-radius:999px;padding:2px 9px;
font-size:12px;background:var(--chip);color:var(--ink);white-space:nowrap}
.pill.sent{background:var(--sent-bg);color:var(--sent-ink)}
.pill.pending{background:var(--warn-bg);color:var(--warn-ink)}
.pill.rejection{background:var(--bad-bg);color:var(--bad-ink)}
.pill.offer{background:var(--good-bg);color:var(--good-ink)}
.pill.interview{background:var(--interview-bg);color:var(--interview-ink)}
.pill.phone{background:var(--phone-bg);color:var(--phone-ink)}
/* Deep-linked submission: the row and card the alert pointed at. */
tr.highlight td{background:var(--sent-bg)}
.card.highlight{border-color:var(--accent2);outline:2px solid var(--accent2);
outline-offset:1px}
details[id^="evidence-"]{scroll-margin-top:calc(var(--header-h) + 16px)}
.card[id^="job-"]{scroll-margin-top:calc(var(--header-h) + 16px)}
.skeleton{min-height:96px;border-radius:12px;background:var(--chip);
opacity:.6}
@media(max-width:640px){main{padding:10px}nav{margin-left:0}
:root{--header-h:118px}
.counts.toolbar{position:static}
button{padding:8px 12px}
.scroll{overflow-x:visible}
.scroll.tracker-panel{overflow:auto}
table.stack,table.stack tbody,table.stack tr,table.stack td{display:block;width:100%}
table.stack thead{display:none}
table.stack tr{border-bottom:2px solid var(--line);padding:6px 0}
table.stack td{border-bottom:0;padding:3px 8px}
table.stack td::before{content:attr(data-label);display:block;color:var(--muted);
font-size:12px}}
dialog#palette{border:1px solid var(--line);border-radius:14px;
background:var(--card);color:var(--ink);max-width:min(560px,92vw);
width:560px;padding:16px;box-shadow:var(--shadow)}
dialog#palette::backdrop{background:rgb(0 0 0/.45)}
dialog#palette ul{list-style:none;margin:10px 0 0;padding:0;
max-height:min(50dvh,420px);overflow:auto}
dialog#palette li{margin:4px 0}
dialog#palette li button{width:100%;text-align:left;background:var(--chip);
color:var(--ink)}
dialog#palette li button:disabled{opacity:.55;cursor:not-allowed}
dialog#palette input{width:100%}
@media(prefers-reduced-motion:reduce){
*,*::before,*::after{transition:none!important;animation:none!important;
scroll-behavior:auto!important}}
"""



def _writing_pass(text, kind="prose", master=None, voice_sample=None):
    """Mandatory humanizer plus unslop pass. Banned dash counts zero."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master,
                                  voice_sample=voice_sample)


def esc(value):

    return html.escape("" if value is None else str(value), quote=True)


def stage(job):
    """Logical stage: workflow_stage when set, else store status."""
    value = str(job.get("workflow_stage") or "")
    if value in ("awaiting_approval", "manual_browse", "approved",
                 "ready_to_submit", "submitting", "blocked", "failed",
                 "skipped", "filtered", "applied", "discarded"):
        return value
    status = str(job.get("status") or "pending")
    if status == "pending":
        return "manual_browse" if job.get("ring") in ("ring3", "unknown") \
            else "awaiting_approval"
    return status


def is_discarded(job):
    """Discarded by status, stage, or timestamp. Any one counts."""
    job = job or {}
    return (job.get("status") == "discarded"
            or stage(job) == "discarded"
            or bool(job.get("discarded_at") or job.get("discardedAt")))


def _honesty_module():
    """Phase 0 honesty helpers by path, or None when unavailable."""
    import importlib.util
    path = (Path(__file__).resolve().parent.parent / "pipeline"
            / "honesty.py")
    if not path.exists():
        return None
    if "jaw_honesty" in sys.modules:
        return sys.modules["jaw_honesty"]
    spec = importlib.util.spec_from_file_location(
        "jaw_honesty", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["jaw_honesty"] = module
    spec.loader.exec_module(module)
    return module


def _proof_module():
    """Phase 1 proof ledger helpers by path, or None."""
    import importlib.util
    path = (Path(__file__).resolve().parent.parent / "pipeline"
            / "proof_ledger.py")
    if not path.exists():
        return None
    if "jaw_proof_ledger" in sys.modules:
        return sys.modules["jaw_proof_ledger"]
    spec = importlib.util.spec_from_file_location(
        "jaw_proof_ledger", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["jaw_proof_ledger"] = module
    spec.loader.exec_module(module)
    return module


def _artifacts_module():
    """Phase 2 artifact helpers by path, or None."""
    import importlib.util
    path = (Path(__file__).resolve().parent.parent / "pipeline"
            / "artifacts.py")
    if not path.exists():
        return None
    if "jaw_artifacts" in sys.modules:
        return sys.modules["jaw_artifacts"]
    spec = importlib.util.spec_from_file_location(
        "jaw_artifacts", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["jaw_artifacts"] = module
    spec.loader.exec_module(module)
    return module


def _master_file_module():
    """Master CV file module by path, or None when unavailable."""
    import importlib.util
    path = (Path(__file__).resolve().parent.parent / "writing"
            / "jaw_writing" / "master_file.py")
    if not path.exists():
        return None
    if "jaw_master_file" in sys.modules:
        return sys.modules["jaw_master_file"]
    spec = importlib.util.spec_from_file_location(
        "jaw_master_file", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["jaw_master_file"] = module
    spec.loader.exec_module(module)
    return module


def _file_size(size):
    try:
        size = int(size)
    except (TypeError, ValueError):
        return "unknown size"
    if size >= 1024 * 1024:
        return f"{size / 1024 / 1024:.1f} MB ({size} bytes)"
    if size >= 1024:
        return f"{size / 1024:.1f} KB ({size} bytes)"
    return f"{size} bytes"


class App:
    def __init__(self, store, user_token=""):
        self.store = store
        self.user_token = user_token or ""
        self.sessions = {}  # sid -> {"unlocked": bool, "csrf": str}

    # -- auth ---------------------------------------------------------
    def session(self, handler):
        jar = cookies.SimpleCookie(handler.headers.get("Cookie", ""))
        sid = jar["jaw_session"].value if "jaw_session" in jar else ""
        if sid not in self.sessions:
            sid = secrets.token_urlsafe(24)
            self.sessions[sid] = {"unlocked": False,
                                  "csrf": secrets.token_urlsafe(24)}
            handler.new_session = sid
        return self.sessions[sid]

    def require_user(self, handler, form):
        """Return an error string, or None when the change may proceed."""
        sess = self.session(handler)
        if not hmac.compare_digest(form.get("csrf", [""])[0], sess["csrf"]):
            return "Form check failed. Reload the page and try again."
        if not self.user_token:
            return ("JAW_USER_TOKEN is not set on this machine, so changes "
                    "are refused. Set it and restart the UI.")
        if not sess["unlocked"]:
            return ("Locked. Enter your user token at the top of the page "
                    "to make changes. Nothing was changed.")
        return None


    # -- pagination and display prefs --------------------------------
    # Server-side only, no JavaScript: state lives in query params
    # (web-design-guidelines: URL reflects state), so every page of
    # every list is linkable and the page height stays bounded no
    # matter how many roles the hunt finds.
    def _query(self, handler):
        return parse_qs(urlparse(handler.path).query)

    def _prefs(self, handler):
        """Density and theme: query param wins, then cookie, then
        comfortable and auto (system). A param choice is saved to a
        cookie so it survives navigation and form redirects."""
        query = self._query(handler)
        jar = cookies.SimpleCookie(handler.headers.get("Cookie", ""))
        saved = jar["jaw_prefs"].value if "jaw_prefs" in jar else ""
        parts = (saved.split(":") + ["", ""])[:2]
        density = query.get("density", [parts[0]])[0]
        theme = query.get("theme", [parts[1]])[0]
        density = density if density in ("comfortable", "compact") \
            else "comfortable"
        theme = theme if theme in ("auto", "light", "dark") else "auto"
        if "density" in query or "theme" in query:
            handler.pref_cookie = (
                f"jaw_prefs={density}:{theme}; SameSite=Strict; "
                "Path=/; Max-Age=31536000")
        return density, theme

    def _link(self, handler, updates, anchor=""):
        """Current path with query params updated, others preserved."""
        query = {k: v[0] for k, v in self._query(handler).items()
                 if k not in ("ok", "err")}
        for key, value in updates.items():
            if value is None:
                query.pop(key, None)
            else:
                query[key] = str(value)
        path = urlparse(handler.path).path or "/review"
        href = path + ("?" + urlencode(query) if query else "")
        return href + ("#" + anchor if anchor else "")

    def paginate(self, handler, items, key, label, default_per=10,
                 focus_index=None):
        """Slice one list and build its pager. Returns (page_items,
        pager_html). Page size comes from ?per= (10, 25 or 50);
        the page number from ?p_<key>=, clamped to the real range
        so a stale link never shows an empty page. When focus_index
        names a row (a tracker deep link) and no page was asked for
        explicitly, the page holding that row is shown instead."""
        query = self._query(handler)
        try:
            per = int(query.get("per", [default_per])[0])
        except ValueError:
            per = default_per
        if per not in (10, 25, 50):
            per = default_per
        total = len(items)
        pages = max(1, -(-total // per))
        if focus_index is not None and f"p_{key}" not in query:
            page_no = focus_index // per + 1
        else:
            try:
                page_no = int(query.get(f"p_{key}", [1])[0])
            except ValueError:
                page_no = 1
        page_no = min(max(1, page_no), pages)
        start = (page_no - 1) * per
        page_items = items[start:start + per]
        first = start + 1 if total else 0
        last = start + len(page_items)
        anchor = f"sec-{key}"
        def nav_link(text, target, aria):
            if target is None:
                return (f'<span class="off" aria-disabled="true">'
                        f'{text}</span>')
            return (f'<a href="{esc(self._link(handler, {f"p_{key}": target}, anchor))}" '
                    f'aria-label="{esc(aria)}">{text}</a>')
        per_links = "".join(
            f'<a href="{esc(self._link(handler, {"per": n, f"p_{key}": 1}, anchor))}"'
            + (' aria-current="true"' if n == per else "")
            + f' aria-label="Show {n} per page">{n}</a>'
            for n in (10, 25, 50))
        pager = (
            f'<nav class="pager" aria-label="Pagination: {esc(label)}">'
            f'<span class="showing">Showing {first}-{last} of {total}</span>'
            f'<span>Page {page_no} of {pages}</span>'
            + nav_link("First", 1 if page_no > 1 else None,
                       f"First page of {label}")
            + nav_link("Previous", page_no - 1 if page_no > 1 else None,
                       f"Previous page of {label}")
            + nav_link("Next", page_no + 1 if page_no < pages else None,
                       f"Next page of {label}")
            + nav_link("Last", pages if page_no < pages else None,
                       f"Last page of {label}")
            + f'<span>Per page:</span>{per_links}</nav>')
        return page_items, pager

    # -- page shell ---------------------------------------------------
    def page(self, handler, title, body, active=""):
        sess = self.session(handler)
        density, theme = self._prefs(handler)
        tabs = [("review", "Review"), ("pipeline", "Pipeline"),
                ("profile", "Profile"), ("artifacts", "Artifacts"),
                ("instrument", "Instrument"),
                ("providers", "Providers"), ("referrals", "Referrals"),
                ("tracker", "Tracker"), ("settings", "Settings")]
        nav = "".join(
            f'<a href="/{key}" class="{"on" if key == active else ""}"'
            + (' aria-current="page"' if key == active else "")
            + f">{label}</a>" for key, label in tabs)
        if sess["unlocked"]:
            auth = ('<span class="chip good">Unlocked</span>'
                    f'<form class="inline" method="post" action="/lock">'
                    f'<input type="hidden" name="csrf" value="{sess["csrf"]}">'
                    f'<button class="ghost">Lock</button></form>')
        else:
            auth = (f'<form class="inline" method="post" action="/unlock">'
                    f'<input type="hidden" name="csrf" value="{sess["csrf"]}">'
                    # Plain text, not type=password: browsers autofill
                    # password fields from the password manager and
                    # overwrite the pasted token. Hints keep managers out.
                    f'<input type="text" name="token" '
                    f'aria-label="User token" '
                    f'placeholder="Paste user token" '
                    f'title="Paste the token from jaw.env; spaces around '
                    f'it are ignored." '
                    f'autocomplete="off" autocapitalize="none" '
                    f'spellcheck="false" data-lpignore="true" '
                    f'data-1p-ignore="true"> '
                    f'<button>Unlock</button></form>')
        def pref_links(param, options, current, label):
            links = "".join(
                f'<a href="{esc(self._link(handler, {param: value}))}"'
                + (' aria-current="true"' if value == current else "")
                + f'>{text}</a>' for value, text in options)
            return f'<span>{label}:</span>{links}'
        prefs = ('<div class="prefs" role="group" '
                 'aria-label="Display settings">'
                 + pref_links("density",
                              [("comfortable", "Comfortable"),
                               ("compact", "Compact")],
                              density, "Density")
                 + pref_links("theme",
                              [("auto", "Auto"), ("light", "Light"),
                               ("dark", "Dark")],
                              theme, "Theme")
                 + "</div>")
        query = self._query(handler)
        notice = ""
        if query.get("ok"):
            notice = (f'<div class="notice ok" role="status">'
                      f'{esc(query["ok"][0])}</div>')
        if query.get("err"):
            notice = (f'<div class="notice err" role="alert">'
                      f'{esc(query["err"][0])}</div>')
        honesty_line = ""
        try:
            honesty = _honesty_module()
            if honesty is not None:
                counts = honesty.honest_counts(self.store.list_jobs())
                cadence = honesty.cadence_status(
                    scan_runs=self.store.list_scan_runs(limit=500),
                    events=self.store.list_events(limit=200))
                alerts = self.store.notification_report()
                due = alerts.get("pending_due", 0)
                honesty_line = (
                    f'<div class="meta">{esc(counts["line"])}<br>'
                    f'Cadence: {esc(cadence["line"])}<br>'
                    f'Submission alerts due: {esc(due)}</div>')
        except Exception:
            honesty_line = ""
        favicon = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/"
                   "2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' "
                   "height='32' rx='7' fill='%23166534'/%3E%3Ctext x='16' "
                   "y='22' font-size='17' font-family='sans-serif' "
                   "font-weight='bold' fill='white' "
                   "text-anchor='middle'%3EJ%3C/text%3E%3C/svg%3E")
        return ("<!DOCTYPE html>"
                f'<html lang="en" data-theme="{theme}" '
                f'data-density="{density}"><head>'
                '<meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width, '
                'initial-scale=1, viewport-fit=cover">'
                '<meta name="description" content="Just Hire Me board: '
                'review, approve and track job applications. Local '
                'first, nothing sends without your approval.">'
                '<meta name="color-scheme" content="light dark">'
                '<meta name="theme-color" media="(prefers-color-scheme: '
                'light)" content="#f6f7f9">'
                '<meta name="theme-color" media="(prefers-color-scheme: '
                'dark)" content="#0f141a">'
                f'<link rel="icon" href="{favicon}">'
                f"<title>{esc(title)}: Just Hire Me</title>"
                f"<style>{CSS}</style></head><body>"
                '<a class="skip" href="#main">Skip to main content</a>'
                f"<header><h1>Just Hire Me</h1>"
                f'<span class="sub">Review and approve applications</span>'
                f'{auth}{prefs}'
                f'<nav aria-label="Primary">{nav}</nav></header>'
                f'<main id="main" tabindex="-1">{notice}{body}</main>'
                "<footer>Local board. Lists are paged and panels are "
                "bounded, so no tab scrolls forever. Nothing sends "
                "without your approval. Press Ctrl+K for the "
                "command palette.</footer>"
                + (instrument_page.palette_markup(
                    _instrument.command_palette("")["commands"])
                   if instrument_page is not None
                   and _instrument is not None else "")
                + "</body></html>")

    def csrf(self, handler):
        return self.session(handler)["csrf"]

    def form(self, handler, action, label, cls="", extra=""):
        return (f'<form class="inline" method="post" action="{action}">'
                f'<input type="hidden" name="csrf" value="{self.csrf(handler)}">'
                f'{extra}<button class="{cls}">{esc(label)}</button></form>')

    # -- Instrument (Phase 4) ------------------------------------------
    def instrument_data(self):
        if instrument_page is None:
            return {"error": "Instrument module unavailable."}
        return instrument_page.instrument_data(self.store)

    def instrument(self, handler):
        data = self.instrument_data()
        body = instrument_page.render_body(
            data, csrf=self.csrf(handler)) \
            if instrument_page is not None else (
                "<h2>Instrument</h2><div class=\"notice err\" "
                "role=\"alert\">Instrument module unavailable."
                "</div>")
        return self.page(handler, "Instrument", body,
                         active="instrument")

    def sse_snapshot(self):
        data = self.instrument_data()
        transitions = data.get("transitions") or []
        return {
            "kpis": data.get("kpis") or {},
            "activity_total": (data.get("activity") or {}).get(
                "total", 0),
            "last_transition_id": transitions[0]["id"]
            if transitions else 0,
        }

    # -- Profile (Phase 1 proof ledger) --------------------------------
    def profile(self, handler):
        store = self.store
        sources = store.list_profile_sources() \
            if hasattr(store, "list_profile_sources") else []
        claims = store.list_claims(limit=1000) \
            if hasattr(store, "list_claims") else []
        counts = store.ledger_counts() \
            if hasattr(store, "ledger_counts") else {}
        source_labels = {s["id"]: s["label"] for s in sources}
        body = [
            '<h2>Profile</h2><p class="meta">Proof ledger: every '
            'claim traces to a source. Unreviewed claims are not '
            'used to explain roles or score fit until you review '
            'them.</p><div class="counts toolbar">'
            f'<div class="count"><b>{counts.get("sources", 0)}</b>'
            'Sources</div>'
            f'<div class="count"><b>{counts.get("claims", 0)}</b>'
            'Claims</div>'
            f'<div class="count"><b>'
            f'{counts.get("reviewed_claims", 0)}</b>Reviewed</div>'
            f'<div class="count"><b>'
            f'{counts.get("unreviewed_claims", 0)}</b>'
            'Not reviewed</div></div>']
        body.append('<h3>Sources</h3>')
        if not sources:
            body.append('<div class="card">No sources yet. Add '
                        'manual text below, or ingest a file or '
                        'JSON Resume through your agent.</div>')
        for source in sources:
            location = source.get("location") \
                if source.get("location_status") == "detected" \
                else "Location not stated"
            body.append(
                f'<div class="card"><h3>{esc(source["label"])}</h3>'
                f'<div class="meta">{esc(source["kind"])}'
                + (f' · {esc(source["filename"])}'
                   if source.get("filename") else "")
                + f' · {esc(location)} · '
                f'{esc(source.get("claim_count", 0))} claims, '
                f'{esc(source.get("reviewed_count", 0))} reviewed'
                '</div>'
                + self.form(
                    handler,
                    f'/profile/sources/{source["id"]}/delete',
                    "Delete source and its claims", "ghost")
                + "</div>")
        body.append(
            '<div class="card"><h3>Add manual text</h3>'
            '<div class="meta">Paste CV sections or notes. Claims '
            'start not reviewed. Nothing is invented; a missing '
            'location stays not stated.</div>'
            f'<form method="post" action="/profile/ingest">'
            f'<input type="hidden" name="csrf" '
            f'value="{self.csrf(handler)}">'
            '<label>Label</label><input name="label" '
            'value="Manual notes"><br>'
            '<label>Text</label><textarea name="text" rows="8" '
            'cols="60"></textarea><br>'
            '<button>Add to ledger</button></form></div>')
        body.append('<h3>Claims</h3>')
        if not claims:
            body.append('<div class="card">No claims yet.</div>')
        page_claims, pager = self.paginate(
            handler, claims, "claims", "Claims", default_per=25)
        body.append(pager)
        for claim in page_claims:
            reviewed = bool(claim.get("reviewed"))
            badge = ('<span class="chip good">Reviewed</span>'
                     if reviewed else
                     '<span class="chip warn">Not reviewed</span>')
            toggle_label = "Mark not reviewed" if reviewed \
                else "Mark reviewed"
            body.append(
                f'<div class="card"><div>{badge} '
                f'<span class="chip">{esc(claim["kind"])}</span></div>'
                f'<div>{esc(claim["text"])}</div>'
                f'<div class="meta">Source: '
                f'{esc(source_labels.get(claim["source_id"], ""))}'
                + (f' · {esc(claim["section"])}'
                   if claim.get("section") else "")
                + '</div>'
                + self.form(
                    handler,
                    f'/profile/claims/{claim["id"]}/review',
                    toggle_label, "ghost",
                    extra='<input type="hidden" name="reviewed" '
                          f'value="{0 if reviewed else 1}">')
                + "</div>")
        body.append(pager)
        return self.page(handler, "Profile", "".join(body),
                         "profile")


    # -- Artifacts (Phase 2 suite) ------------------------------------
    def artifacts(self, handler):
        store = self.store
        migrate = getattr(store, "migrate_packet_artifacts", None)
        if callable(migrate):
            try:
                migrate()
            except Exception:
                pass
        module = _artifacts_module()
        labels = module.ARTIFACT_LABELS if module else {}
        kinds = module.ARTIFACT_KINDS if module else ()
        packets = store.list_packets() \
            if hasattr(store, "list_packets") else []
        jobs = {job["id"]: job for job in store.list_jobs()} \
            if hasattr(store, "list_jobs") else {}
        body = [
            '<h2>Artifacts</h2><p class="meta">Six artifacts per '
            'packet, no X DM: tailored resume PDF, full CV PDF, '
            'cover letter, cold email, LinkedIn note (draft only, '
            'never sent in LinkedIn), founder three-liner. Rules '
            'only from reviewed claims. One next blocker at a '
            'time.</p>']
        if not packets:
            body.append('<div class="card">No packets yet. '
                        'Artifacts appear once a packet exists.'
                        '</div>')
        page_packets, pager = self.paginate(
            handler, packets, "packets", "Packets", default_per=10)
        body.append(pager)
        for packet in page_packets:
            job = jobs.get(packet["job_id"]) or {}
            rows = store.list_artifacts(packet_id=packet["id"]) \
                if hasattr(store, "list_artifacts") else []
            latest = {}
            for row in rows:
                latest[row["kind"]] = row
            rail = module.interlock(rows) if module else {}
            blocker = rail.get("next_blocker")
            if blocker:
                rail_line = (
                    f'Next blocker: {esc(blocker["label"])} '
                    f'({esc(blocker["state"])})'
                    + (f', {esc(blocker["failure_class"])}'
                       if blocker.get("failure_class") else "")
                    + f'. {esc(blocker["next_action"])}')
            else:
                rail_line = "Suite complete: all six ready."
            body.append(
                f'<div class="card"><h3>{esc(job.get("title"))} '
                f'at {esc(job.get("company"))}</h3>'
                f'<div class="meta">Packet {esc(packet["id"])} · '
                f'{esc(rail.get("ready_count", 0))} of '
                f'{esc(rail.get("total", 6))} ready · '
                f'{rail_line}</div>')
            for kind in kinds:
                row = latest.get(kind)
                label = labels.get(kind, kind)
                if row is None:
                    body.append(
                        f'<div class="meta">{esc(label)}: '
                        'not generated yet</div>')
                    continue
                coverage = row.get("coverage") or {}
                matched = ", ".join(coverage.get("matched") or [])
                missing = ", ".join(coverage.get("missing") or [])
                injected = "; ".join(
                    f'{item.get("keyword")} in '
                    f'{item.get("section")} line '
                    f'{item.get("line")}'
                    for item in coverage.get("injected") or [])
                chip_cls = "good" if row["status"] == "ready" \
                    else "bad"
                detail_bits = [
                    f'v{esc(row["version"])}',
                    esc(row.get("model_or_rules") or ""),
                ]
                if row.get("sha256"):
                    detail_bits.append(
                        "sha256 " + esc(str(row["sha256"])[:12]))
                if row.get("draft_only"):
                    detail_bits.append(
                        "Draft only, never sent in LinkedIn")
                if row["status"] == "failed":
                    detail_bits.append(
                        f'{esc(row.get("failure_class"))}: '
                        f'{esc(row.get("failure_reason"))}')
                if matched:
                    detail_bits.append("matched: " + esc(matched))
                if missing:
                    detail_bits.append("missing: " + esc(missing))
                if injected:
                    detail_bits.append("injected: " + esc(injected))
                if row.get("input_claim_ids"):
                    detail_bits.append(
                        "claims " + esc(", ".join(
                            str(c) for c in
                            row["input_claim_ids"])))
                preview = esc((row.get("content_text") or "")[:600])
                body.append(
                    f'<div><span class="chip {chip_cls}">'
                    f'{esc(row["status"])}</span> '
                    f'<b>{esc(label)}</b> '
                    f'<span class="meta">'
                    + " · ".join(detail_bits) + "</span>"
                    + (f'<details><summary>Preview</summary>'
                       f'<pre>{preview}</pre></details>'
                       if preview else "")
                    + "</div>")
            body.append("</div>")
        body.append(pager)
        return self.page(handler, "Artifacts", "".join(body),
                         "artifacts")

    # -- Review -------------------------------------------------------
    def job_card(self, handler, job, actions=True):
        chips = []
        if job.get("closed_at"):
            chips.append('<span class="chip bad">Closed</span>')
            actions = False
        if job.get("fit_score") is not None:
            chips.append(f'<span class="chip">Fit {esc(job["fit_score"])}</span>')
        elig = job.get("eligibility")
        if elig:
            cls = "bad" if elig == "country_restricted" else \
                "warn" if elig == "unclear" else "good"
            chips.append(f'<span class="chip {cls}">'
                         f'{esc(ELIGIBILITY_LABELS.get(elig, elig))}</span>')
        if job.get("yc_badge"):
            chips.append('<span class="chip good">YC</span>')
        yc_exception = job.get("yc_no_date_exception")
        if isinstance(yc_exception, dict) and \
                yc_exception.get("applied") is True:
            chips.append('<span class="chip good">'
                         'YC no-date exception</span>')
        if job.get("funded_badge"):
            chips.append('<span class="chip good">Recently funded</span>')
        if job.get("whitelist_match"):
            chips.append(f'<span class="chip good">Whitelisted: '
                         f'{esc(job["whitelist_match"])}</span>')
        if job.get("blacklist_match"):
            chips.append(f'<span class="chip bad">Blacklisted: '
                         f'{esc(job["blacklist_match"])}</span>')
        cities = job.get("cities") or []
        meta = " · ".join(str(x) for x in (
            job.get("company"),
            "; ".join(cities) if len(cities) > 1
            else job.get("location"),
            job.get("work_mode"),
            f'posted {job["date_posted"]}' if job.get("date_posted") else None,
            job.get("source")) if x)
        apply_link = ""
        if job.get("apply_url"):
            apply_link = (f' <a href="{esc(job["apply_url"])}" '
                          f'rel="noopener">Apply page</a>')
        buttons = ""
        if actions:
            jid = job["id"]
            buttons = (
                self.form(handler, f"/jobs/{jid}/approve", "Approve")
                + self.form(handler, f"/jobs/{jid}/skip", "Skip", "ghost"))
            if stage(job) == "manual_browse":
                buttons += self.form(
                    handler, f"/jobs/{jid}/promote",
                    "Move to approval queue", "ghost")
        reason = (f'<div class="meta">{esc(job["fit_reason"])}</div>'
                  if job.get("fit_reason") else "")
        if isinstance(yc_exception, dict) and \
                yc_exception.get("applied") is True:
            preferred = yc_exception.get("preferred_title") or ""
            reason += ('<div class="meta">YC no-date exception: '
                       'this Y Combinator role states no posting '
                       'date and its title matches your preferred '
                       f'title family ({esc(preferred)}), so the '
                       'missing date does not hold it in manual '
                       'browse. The ring stays unknown and no date '
                       'is guessed. Every other gate is unchanged.'
                       '</div>')
        if job.get("closed_at"):
            reason += ('<div class="meta">Closed '
                       f'{esc(job["closed_at"])}. '
                       f'{esc(job.get("closed_evidence") or "")} '
                       'Closed roles cannot be approved.</div>')
        signal_html = ""
        gate_html = ""
        try:
            honesty = _honesty_module()
            if honesty is not None:
                signal = honesty.signal_strip(job)
                explained = honesty.gate_explain(job)
                signal_html = (
                    f'<div class="meta" aria-label="Signal strip">'
                    f'{esc(signal["text"])}</div>')
                evidence = "".join(
                    f'<li>{esc(item)}</li>'
                    for item in explained["evidence"][:6])
                gate_html = (
                    f'<details><summary>Gate: '
                    f'{esc(explained["verdict"])}</summary>'
                    f'<div class="meta">Rules: '
                    f'{esc(", ".join(explained["rule_codes"]))}'
                    f'</div><ul>{evidence}</ul>'
                    f'<div class="meta">{esc(explained["fix_hint"])}'
                    f'</div></details>')
        except Exception:
            signal_html = gate_html = ""
        fit_html = ""
        try:
            proof = _proof_module()
            if proof is not None:
                claims = self.store.list_claims(limit=100000) \
                    if hasattr(self.store, "list_claims") else []
                profile = self.store.get_setting("profile", {}) or {}
                feedback = self.store.get_setting(
                    "fit_feedback_state", {}) or {}
                fit = proof.fit_v2(
                    job, profile=profile,
                    master_text=self.store.get_setting(
                        "master_resume", "") or "",
                    claims=claims,
                    feedback_state=feedback
                    if isinstance(feedback, dict) else {})
                rows = "".join(
                    f'<li>{esc(name)}: '
                    f'{esc(comp["score"]) if comp.get("score") is not None else "no data"}'
                    f' ({esc(comp["points"])} points, weight '
                    f'{esc(comp["weight"])}) '
                    f'{esc("; ".join(comp.get("reasons") or []))}</li>'
                    for name, comp in fit["components"].items())
                fit_html = (
                    f'<details><summary>Fit breakdown: '
                    f'{esc(fit["score"])} ({esc(fit["band"])}) '
                    f'{esc(fit["fit_model_version"])}</summary>'
                    f'<div class="meta">Semantic component: '
                    f'offline hash, rules only, no model. '
                    f'Surfacing only; stored fit score and fit '
                    f'bar unchanged.</div><ul>{rows}</ul></details>')
        except Exception:
            fit_html = ""
        return (f'<div class="card" id="job-{esc(job.get("id"))}">'
                f'<h3>{esc(job.get("title"))}</h3>'
                f'<div class="meta">{esc(meta)}{apply_link}</div>'
                f'{signal_html}<div>{"".join(chips)}</div>'
                f'{reason}{gate_html}{fit_html}{buttons}</div>')

    def review(self, handler):
        all_jobs = self.store.list_jobs()
        closed = [j for j in all_jobs if j.get("closed_at")]
        jobs = [j for j in all_jobs
                if stage(j) in ("awaiting_approval", "manual_browse")
                and not j.get("closed_at")]
        queue = [j for j in jobs if stage(j) == "awaiting_approval"]
        manual = len(jobs) - len(queue)
        body = ['<h2>Review</h2><p class="meta">Roles waiting for your '
                'decision</p><div class="counts toolbar">'
                f'<div class="count"><b>{len(jobs)}</b>Waiting</div>'
                f'<div class="count"><b>{len(queue)}</b>Auto-queue</div>'
                f'<div class="count"><b>{manual}</b>Manual browse</div>'
                f'<div class="count"><b>{len(closed)}</b>Closed</div>'
                '</div>']
        if queue:
            body.append(
                '<div class="card"><h3>Approve all</h3>'
                '<div class="meta">Approves every role in the auto-queue '
                '(Ring 1 and Ring 2). Manual browse is never included. '
                'Blacklisted roles are never approved.</div>'
                + self.form(handler, "/approve-all",
                            f"Approve all {len(queue)} queued roles",
                            extra='<label><input type="checkbox" '
                                  'name="confirm" value="1" required> '
                                  'I checked the queue</label><br>')
                + "</div>")
        if not jobs:
            body.append('<div class="card">Nothing waiting. The next hunt '
                        'will add fresh roles here.</div>')
        for ring in ("ring1", "ring2", "ring3", "unknown", "stale"):
            group = [j for j in jobs if j.get("ring") == ring]
            group.sort(key=lambda j: (-(j.get("fit_score") or 0), j["id"]))
            if not group:
                continue
            page_group, pager = self.paginate(
                handler, group, ring, RING_LABELS[ring])
            body.append(f'<h2 id="sec-{ring}">{esc(RING_LABELS[ring])} '
                        f'({len(group)})</h2>')
            body.append(pager)
            body += [self.job_card(handler, j) for j in page_group]
            body.append(pager)
        if closed:
            page_group, pager = self.paginate(
                handler, closed, "closed", "Closed roles")
            body.append(f'<h2 id="sec-closed">Closed roles '
                        f'({len(closed)})</h2>')
            body.append('<p class="meta">Positive evidence or two '
                        'missed sweeps. Status is unchanged and '
                        'closed roles cannot be approved.</p>')
            body.append(pager)
            body += [self.job_card(handler, j, actions=False)
                     for j in page_group]
            body.append(pager)
        return self.page(handler, "Review", "".join(body), "review")

    # -- Pipeline -----------------------------------------------------
    def pipeline(self, handler):
        jobs = self.store.list_jobs()
        packets = self.store.list_packets()
        by_job = {}
        for packet in packets:
            if packet.get("status") in ("superseded", "discarded",
                                        "rejected"):
                continue
            by_job.setdefault(packet["job_id"], []).append(packet)
        buckets = {"awaiting_tailoring": [], "ready": [],
                   "checklist_blocked": [], "blocked": [],
                   "applied": [], "discarded": []}
        for job in jobs:
            st = stage(job)
            job_packets = by_job.get(job["id"], [])
            latest = job_packets[-1] if job_packets else None
            checklist = self.store.latest_checklist(latest["id"]) \
                if latest else None
            if is_discarded(job):
                buckets["discarded"].append(job)
            elif st == "applied":
                buckets["applied"].append(job)
            elif st in ("blocked", "failed") or job.get("blocked_reason"):
                buckets["blocked"].append(job)
            elif checklist and not checklist["all_passed"]:
                buckets["checklist_blocked"].append(job)
            elif st in ("ready_to_submit", "submitting") or latest:
                buckets["ready"].append(job)
            elif st == "approved":
                buckets["awaiting_tailoring"].append(job)
        labels = {"awaiting_tailoring": "Awaiting tailoring",
                  "ready": "Ready", "checklist_blocked": "Checklist blocked",
                  "blocked": "Blocked", "applied": "Applied",
                  "discarded": "Discarded (needs handoff)"}
        counts = "".join(
            f'<div class="count"><b>{len(buckets[k])}</b>{labels[k]}</div>'
            for k in labels)
        body = [f"<h2>Pipeline</h2><div class=\"counts toolbar\">{counts}</div>",
                '<p class="meta">Discarded needs-handoff roles are '
                'out of every active queue and never counted in '
                'sitting totals. Their records stay below with the '
                'reason; they are never resubmitted.</p>',
                self.movement_tiles(),
                self.throughput_card(buckets, packets)]
        for key, label in labels.items():
            if not buckets[key]:
                continue
            page_bucket, pager = self.paginate(
                handler, buckets[key], key, label)
            body.append(f'<h2 id="sec-{key}">{label} '
                        f'({len(buckets[key])})</h2>')
            body.append(pager)
            for job in page_bucket:
                body.append(self.pipeline_card(handler, job,
                                               by_job.get(job["id"], [])))
            body.append(pager)
        return self.page(handler, "Pipeline", "".join(body), "pipeline")

    def throughput_card(self, buckets, packets):
        """Queue ages, items per hour, oldest age, ETA to drain."""
        import importlib.util
        path = (Path(__file__).resolve().parent.parent
                / "pipeline" / "throughput.py")
        spec = importlib.util.spec_from_file_location(
            "jaw_throughput", path)
        throughput = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = throughput
        spec.loader.exec_module(throughput)
        queued = (buckets["awaiting_tailoring"] + buckets["ready"]
                  + buckets["checklist_blocked"])
        completed = [p.get("created_at") for p in packets]
        completed += [j.get("applied_at") for j in buckets["applied"]]
        metrics = throughput.queue_metrics(queued, completed)
        ages = ", ".join(throughput.format_age(a)
                         for a in metrics["ages_seconds"][:10])
        return (
            '<div class="card"><h3>Throughput</h3>'
            f'<div class="meta">Queued: {metrics["queued_count"]}. '
            f'Oldest in queue: {esc(metrics["oldest_age"])}. '
            f'Items per hour: {metrics["items_per_hour"]:g}. '
            f'ETA to drain: {esc(metrics["eta"])}.</div>'
            f'<div class="meta">Queue ages, oldest first: '
            f'{esc(ages or "queue empty")}.</div>'
            '<div class="meta">One agent per application, under a '
            'CPU and load concurrency cap and 5 starts per hour per '
            'site. Queued roles carry wait reasons, never failed '
            'for waiting.</div></div>')

    def pipeline_card(self, handler, job, packets):
        parts = [self.job_card(handler, job, actions=False)[:-6]]  # strip </div>
        if job.get("status") == "discarded" or stage(job) == "discarded":
            parts.append(
                f'<div class="meta">Discarded, needs handoff: '
                f'{esc(job.get("discard_reason") or job.get("blocked_reason"))}'
                '</div>')
        elif job.get("blocked_reason"):
            parts.append(f'<div class="meta">Blocked: '
                         f'{esc(job["blocked_reason"])}</div>')
        if job.get("confirmation_text"):
            parts.append(f'<div class="meta">Proof: '
                         f'{esc(job["confirmation_text"])}</div>')
        if job.get("salary_answer") is not None:
            parts.append(
                f'<div class="meta">Salary answer: '
                f'{esc(job["salary_answer"])} '
                f'{esc(job.get("salary_answer_currency"))}, '
                f'{esc(job.get("salary_answer_source"))}</div>')
        for packet in packets:
            parts.append(self.packet_card(handler, packet, job))
        parts.append("</div>")
        return "".join(parts)

    def packet_card(self, handler, packet, job=None):
        removed = packet.get("diff_removed") or []
        proof = ("Removed from master: nothing" if not removed
                 else f"Removed from master: {', '.join(map(str, removed))} "
                      f", this breaks the add-only rule")
        evidence = packet.get("requirement_evidence_map") or {}
        rows = ""
        if isinstance(evidence, dict):
            for req, found in evidence.items():
                rows += (f"<tr><td>{esc(req)}</td><td>{esc(found)}</td></tr>")
        checklist = self.store.latest_checklist(packet["id"])
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            from pipeline.approval_summary import approval_summary
            summary_lines = approval_summary(packet, job or {}, checklist)
        except Exception:
            summary_lines = []
        summary_html = "".join(
            f'<div class="meta">{esc(line)}</div>'
            for line in summary_lines)
        check_html = ""
        if checklist:
            items = "".join(
                f'<tr><td>{"Pass" if i.get("passed") else "Fail"}</td>'
                f'<td>{esc(i.get("item"))}</td>'
                f'<td>{esc(i.get("detail"))}</td></tr>'
                for i in checklist["items"])
            check_html = (f'<details><summary>Checklist: '
                          f'{checklist["passed_count"]}/'
                          f'{checklist["item_count"]} passed</summary>'
                          f'<div class="scroll"><table>{items}</table>'
                          f'</div></details>')
        buttons = ""
        if packet.get("status") == "ready":
            buttons = (self.form(handler, f"/packets/{packet['id']}/approve",
                                 "Approve packet")
                       + self.form(handler,
                                   f"/packets/{packet['id']}/reject",
                                   "Reject packet", "ghost"))
        return (
            f'<details><summary>Packet #{packet["id"]}, '
            f'{esc(packet.get("status"))}, ATS {esc(packet.get("ats_score"))}'
            f'</summary>'
            f'<div class="meta">{esc(proof)}</div>'
            + summary_html
            + self.packet_file_html(packet)
            + f'<div class="meta">Keywords matched: '
            f'{esc(", ".join(map(str, packet.get("keywords_matched") or [])))}'
            f'</div><div class="meta">Keywords missing (not claimed): '
            f'{esc(", ".join(map(str, packet.get("keywords_missing") or [])))}'
            f'</div>'
            + (f'<div class="scroll"><table><tr><th>Requirement</th>'
               f'<th>Evidence in your resume</th></tr>{rows}</table></div>'
               if rows else "")
            + check_html
            + f'<details><summary>Tailored resume</summary>'
              f'<pre>{esc(packet.get("tailored_resume"))}</pre></details>'
              f'<details><summary>Cover letter</summary>'
              f'<pre>{esc(packet.get("cover_letter"))}</pre></details>'
            + buttons + "</details>")

    def packet_file_html(self, packet):
        meta = packet.get("packet_file")
        if not meta and hasattr(self.store, "get_packet_file"):
            meta = self.store.get_packet_file(packet["id"])
        if not meta:
            return ('<div class="meta">Packet CV file: none built. '
                    'Upload a master PDF or DOCX in Settings, or '
                    'turn on the text fallback consent there. '
                    'Nothing is re-rendered silently.</div>')
        flags = "; ".join(meta.get("flags") or [])
        download = ""
        if meta.get("sha256") and meta.get("size_bytes"):
            download = (f' <a href="/packets/{packet["id"]}/cv-file">'
                        'Download packet CV file</a>')
        return (
            f'<div class="meta">Packet CV file: '
            f'{esc(meta.get("filename") or "not built")} '
            f'({esc(meta.get("format") or "no format")}, '
            f'{esc(_file_size(meta.get("size_bytes")))}, '
            f'pages {esc(meta.get("page_count") or "unknown")}, '
            f'source {esc(meta.get("source") or "unknown")}, '
            f'hash {esc(str(meta.get("sha256") or "")[:12])}, '
            f'master hash '
            f'{esc(str(meta.get("master_sha256") or "")[:12])}). '
            f'Upload this exact file; never re-render it.'
            + (f' Flag: {esc(flags)}.' if flags else "")
            + download + '</div>')

    def master_file_card(self, handler):
        status = {"files": {}, "twin_status": "unavailable",
                  "allow_text_fallback": False}
        if hasattr(self.store, "master_file_status"):
            status = self.store.master_file_status()
        rows = ""
        for fmt in ("pdf", "docx"):
            meta = (status.get("files") or {}).get(fmt)
            if meta:
                rows += (
                    f'<div class="meta">{fmt.upper()} master: '
                    f'{esc(meta.get("filename"))}, '
                    f'{esc(_file_size(meta.get("size_bytes")))}, '
                    f'pages {esc(meta.get("page_count") or "unknown")}'
                    f', hash {esc(meta.get("sha256_short") or "")}, '
                    f'uploaded {esc(meta.get("uploaded_at"))}. '
                    f'<a href="/settings/master-file/{fmt}">'
                    f'Download {fmt.upper()} master</a></div>')
            else:
                rows += (f'<div class="meta">{fmt.upper()} master: '
                         'not held.</div>')
        csrf = self.csrf(handler)
        fallback_on = status.get("allow_text_fallback") is True
        return f"""
<div class="card"><h3>Master CV file</h3>
<div class="meta">Your uploaded file is the design. Packets edit
words inside the DOCX master and convert it to PDF for upload
(PDF by default, page count verified; DOCX only when a form asks
for Word or DOCX only), or upload the PDF master unchanged with
a flag; a plain re-render is never substituted. Upload both
twins when you have them. Twin status: {esc(status.get("twin_status"))}.</div>
{rows}
<form method="post" action="/settings/master-file"
 enctype="multipart/form-data">
<input type="hidden" name="csrf" value="{csrf}">
<label>Upload master CV (PDF or DOCX)</label>
<input type="file" name="master_file" accept=".pdf,.docx">
<br><button>Store master file</button></form>
<form method="post" action="/settings/text-fallback">
<input type="hidden" name="csrf" value="{csrf}">
<label><input type="checkbox" name="allow_text_fallback" value="1"
{"checked" if fallback_on else ""}> Allow labelled text fallback
when no master CV file is held (consent, OFF by default; with a
master file held packets always use it)</label>
<br><button>Save text fallback consent</button></form></div>
"""

    # -- Providers ----------------------------------------------------
    def provider_context(self):
        store = self.store
        profile = dict(store.get_setting("profile", {}) or {})
        profile.setdefault("master_resume",
                           store.get_setting("master_resume", ""))
        profile.setdefault("home_country",
                           store.get_setting("home_country", ""))
        return {
            "jobs": store.list_jobs(),
            "profile": profile,
            "settings": {
                "keyword_whitelist": store.get_whitelist(),
                "keyword_blacklist": store.get_blacklist(),
                "master_resume": store.get_setting("master_resume", ""),
                "do_not_contact": store.get_setting("do_not_contact", []),
            },
            "salary_benchmark_rows": store.get_salary_benchmark(),
            "referrals": store.list_referrals(),
            "exec_cards": store.get_setting("exec_cards", []) or [],
            "outreach_drafts": store.get_setting("outreach_drafts", []) or [],
            "exec_posts": store.get_setting("exec_posts", []) or [],
        }

    def _stack_table(self, headers, rows):
        """Table that stacks into labelled rows at phone width."""
        head = "".join(f"<th>{esc(h)}</th>" for h in headers)
        body = ""
        for row in rows:
            body += "<tr>" + "".join(
                f'<td data-label="{esc(headers[i])}">{cell}</td>'
                for i, cell in enumerate(row)) + "</tr>"
        return (f'<div class="scroll" tabindex="0" role="region" '
                f'aria-label="Scrollable table">'
                f'<table class="stack">'
                f"<thead><tr>{head}</tr></thead>"
                f"<tbody>{body}</tbody></table></div>")

    def _job_table_html(self, title, result):
        parts = [f"<h2>{esc(title)}</h2>"]
        if result.get("note"):
            parts.append(f'<div class="card"><div class="meta">'
                         f'{esc(result["note"])}</div></div>')
        if not result.get("rows"):
            parts.append('<div class="card">No rows yet. Run a hunt or '
                         'the provider tools; nothing is padded with '
                         'weaker rows.</div>')
            return "".join(parts)
        rows = []
        for row in result["rows"]:
            link = (f'<a href="{esc(row["link"])}" rel="noopener">'
                    f'Apply page</a>' if row.get("link") else "-")
            rows.append([
                esc(row.get("company")), esc(row.get("role")),
                esc(row.get("location")), esc(row.get("salary")),
                esc(row.get("date")), link, esc(row.get("why_fit")),
                esc(row.get("tier"))])
        parts.append('<div class="card">' + self._stack_table(
            ["Company", "Role", "Location", "Salary", "Date", "Link",
             "Why it fits", "Tier"], rows) + "</div>")
        parts.append(f'<div class="meta">{esc(result.get("pivot_note"))}'
                     f'</div>')
        return "".join(parts)

    def salary_card_html(self, context=None):
        """Market percentile card beside floor-target-stretch.

        Corpus-only on page render: opening Settings spends no
        provider quota. The MCP salary_benchmark tool refreshes via
        Hirebase when connected.
        """
        if provider_service is None:
            return ('<div class="card"><h3>Market salary benchmark</h3>'
                    '<div class="meta">Provider package unavailable; '
                    'no benchmark computed.</div></div>')
        context = context or self.provider_context()
        result = provider_service.salary_benchmark(
            context, {}, corpus_only=True)
        bench = result.get("benchmark")
        if bench:
            def money(value):
                return (f'{esc(result.get("currency"))} {value:,.0f}'
                        if isinstance(value, (int, float)) else "-")
            rows = [["Median", money(bench.get("median"))],
                    ["p25", money(bench.get("p25"))],
                    ["p75", money(bench.get("p75"))],
                    ["Sample size (n)", esc(result.get("n"))],
                    ["Confidence",
                     f'{esc(result.get("confidence_label"))} '
                     f'({esc(result.get("confidence"))})'],
                    ["Tier", esc(result.get("tier"))]]
            comparison = result.get("comparison") or {}
            if comparison.get("verdict"):
                rows.append(["Vs floor-target-stretch",
                             f'{esc(comparison["verdict"])}, '
                             f'{esc(comparison.get("detail"))}'])
            body = self._stack_table(["Market benchmark", "Value"], rows)
            note = esc(result.get("label"))
        else:
            body = ""
            note = esc(result.get("reason"))
        return ('<div class="card"><h3>Market salary benchmark '
                '(percentiles)</h3>'
                '<div class="meta">Beside your floor-target-stretch '
                'table above. This card reads your own posting corpus '
                'only, so opening the page spends nothing. The '
                'salary_benchmark tool refreshes it through Hirebase '
                'when connected (free tier: 5 benchmarks/month) and '
                'pivots back to this corpus when it is not.</div>'
                f'{body}<div class="meta">{note}</div>'
                f'<div class="meta">{esc(result.get("pivot_note"))}'
                "</div></div>")

    def exec_cards(self, context=None):
        context = context or self.provider_context()
        cards = [dict(c) for c in context.get("exec_cards") or []
                 if isinstance(c, dict)]
        seen = {str(c.get("name", "")).lower() for c in cards}
        for ref in context.get("referrals") or []:
            notes = ref.get("notes")
            if isinstance(notes, str):
                try:
                    notes = json.loads(notes)
                except ValueError:
                    notes = {}
            card = (notes or {}).get("exec_card") if isinstance(
                notes, dict) else None
            if isinstance(card, dict) and str(
                    card.get("name", "")).lower() not in seen:
                cards.append(dict(card))
                seen.add(str(card.get("name", "")).lower())
        return cards

    def exec_card_html(self, card):
        chips = []
        confidence = card.get("ownership_confidence")
        if isinstance(confidence, (int, float)):
            chips.append(f'<span class="chip">Ownership confidence '
                         f'{confidence:.0%}</span>')
        else:
            chips.append('<span class="chip warn">Ownership '
                         'confidence not recorded</span>')
        if card.get("role_kind"):
            chips.append(f'<span class="chip">'
                         f'{esc(card["role_kind"].replace("_", " "))}'
                         f'</span>')
        blocked = bool(card.get("do_not_contact")) or \
            card.get("outreach_allowed") is False
        if blocked:
            chips.append('<span class="chip bad">Do-not-contact, '
                         'outreach hard-blocked</span>')
        else:
            chips.append('<span class="chip good">Do-not-contact: '
                         'clear</span>')
        if card.get("email") and card.get("email_verified") \
                and not blocked:
            chips.append('<span class="chip good">Email verified</span>')
        elif not blocked:
            chips.append('<span class="chip warn">Email not '
                         'verified</span>')
        if card.get("tier"):
            chips.append(f'<span class="chip">Tier '
                         f'{esc(card["tier"])}</span>')
        meta = " · ".join(str(x) for x in (
            card.get("title"), card.get("company")) if x)
        reasons = card.get("ownership_reasons") or []
        reason_html = ("".join(f'<div class="meta">• {esc(r)}</div>'
                               for r in reasons))
        email = ""
        if card.get("email") and not blocked:
            email = f'<div class="meta">{esc(card["email"])}</div>'
        linkedin = ""
        if card.get("linkedin_url"):
            linkedin = (f' <a href="{esc(card["linkedin_url"])}" '
                        f'rel="noopener">Profile</a>')
        return (f'<div class="card"><h3>{esc(card.get("name"))}</h3>'
                f'<div class="meta">{esc(meta)}{linkedin}</div>'
                f'<div>{"".join(chips)}</div>{reason_html}{email}</div>')

    def outreach_drafts_html(self, handler, context=None):
        context = context or self.provider_context()
        drafts = [d for d in context.get("outreach_drafts") or []
                  if isinstance(d, dict)]
        parts = ['<h2 id="outreach">Outreach drafts</h2>',
                 '<div class="card"><div class="meta">Drafts only. '
                 'Nothing sends from here; you approve and send every '
                 'message yourself. A draft needs a verified quote '
                 '(dated, linked, in their own words), '
                 'do-not-contact clear, and a verified email before '
                 'it is ready.</div></div>']
        page_drafts, pager = self.paginate(
            handler, drafts, "drafts", "Outreach drafts")
        parts.append(pager)
        if not drafts:
            parts.append('<div class="card">No outreach drafts yet. '
                         'The draft_exec_outreach tool writes one '
                         'from a dated, linked quote.</div>')
        for draft in page_drafts:
            evidence = draft.get("evidence") or {}
            checklist = draft.get("checklist") or []
            checks = "".join(
                f'<span class="chip '
                f'{"good" if item.get("passed") else "bad"}">'
                f'{esc(item.get("item"))}: '
                f'{"pass" if item.get("passed") else "fail"}</span>'
                for item in checklist if isinstance(item, dict))
            source = ""
            if evidence.get("url"):
                source = (f'<div class="meta">Quote source: '
                          f'<a href="{esc(evidence["url"])}" '
                          f'rel="noopener">{esc(evidence["url"])}</a> '
                          f'({esc(evidence.get("date"))})</div>')
            parts.append(
                f'<div class="card"><h3>'
                f'{esc(draft.get("subject") or "Outreach draft")}</h3>'
                f'<div class="meta">To {esc(draft.get("person_name"))}'
                f' · {esc(draft.get("company"))} · status '
                f'{esc(draft.get("status") or "draft")} · drafts '
                f'only, not sent</div><div>{checks}</div>{source}'
                f'<pre>{esc(draft.get("body"))}</pre></div>')
        parts.append(pager)
        return "".join(parts)

    def source_health_card(self):
        known = ["discovery", "email_scan", "ats_sweep", "greenhouse",
                 "lever", "ashby", "personio", "adzuna", "jsearch",
                 "remotive", "jobicy"]
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
            from discovery.health_ui import (
                render_source_health_html, source_health_ui_rows)
            runs = self.store.list_scan_runs(limit=500)
            # Degraded label at three failures in a row, failure
            # count shown. Same rule as the board chip.
            card = render_source_health_html(
                source_health_ui_rows(runs, known_sources=known))
            honesty = _honesty_module()
            diagnostics = {}
            if honesty is not None:
                diagnostics = {
                    row["source"]: row for row in honesty
                    .source_diagnostics(runs, known_sources=known)
                    ["sources"]}
        except Exception:
            return ('<div class="card"><h3>Source health</h3>'
                    '<div class="meta">No source has run yet. Health '
                    'appears here after the first hunt, with last-run '
                    'times and stale labels.</div></div>')
        diag_rows = []
        for source in sorted(diagnostics):
            row = diagnostics[source]
            diag_rows.append([
                esc(source), esc(row["label"]),
                esc((row["last_attempt_at"] or "never")[:16]
                    .replace("T", " ")),
                esc((row["last_success_at"] or "never")[:16]
                    .replace("T", " ")),
                esc(row["failures"]),
                esc(row["error_class"] or "none"),
                esc(row["repair_hint"])])
        if not diag_rows:
            return card
        return (card
                + '<div class="card"><h3>Source diagnostics</h3>'
                + self._stack_table(
                    ["Source", "Label", "Last attempt",
                     "Last success", "Failures", "Error class",
                     "Repair hint"], diag_rows)
                + "</div>")

    def providers(self, handler):
        if provider_service is None:
            body = ('<h2>Providers</h2>' + self.source_health_card()
                    + '<div class="card">Provider '
                    'package unavailable next to this UI; no '
                    'capability data was computed or faked.</div>')
            return self.page(handler, "Providers", body, "providers")
        context = self.provider_context()
        caps = provider_service.provider_capabilities()
        body = ["<h2>Providers</h2>",
                '<div class="card"><div class="meta">'
                + esc(caps["pivot_rule"])
                + ' This page spends nothing: tables read stored '
                  'jobs. Provider fetches run through the MCP '
                  'provider tools inside the budget caps '
                  f'(free-tier credit cap '
                  f'{esc(caps["budget"]["free_credit_cap"])}, paid '
                  f'caps {esc(caps["budget"]["cap_credits"])} credits '
                  f'/ {esc(caps["budget"]["cap_cents"])} cents).'
                  '</div></div>']
        rows = []
        for row in caps["providers"]:
            status = ('<span class="chip good">Connected</span>'
                      if row["status"] == "connected" else
                      '<span class="chip warn">Not connected</span>')
            connect = (f'<a href="{esc(row["connect_url"])}" '
                       f'rel="noopener">Connect</a>'
                       if row.get("connect_url") else "Keyless")
            rows.append([
                esc(row["name"]), status,
                esc(", ".join(row["capabilities"])),
                esc(row["free_tier"]), esc(row["unlocks"]),
                connect + (f'<div class="meta">{esc(row["key_env"])}'
                           f'</div>' if row.get("key_env") else "")])
        body.append(self.source_health_card())
        body.append('<div class="card"><h3>Capability table</h3>'
                    + self._stack_table(
                        ["Provider", "Status", "Capabilities",
                         "Free allowance", "What it adds", "Connect"], rows)
                    + "</div>")
        top = provider_service.job_table(
            "top10", context, {"fetch": False})
        best = provider_service.job_table(
            "best", context, {"fetch": False})
        body.append(self._job_table_html("Top 10 strong fits", top))
        body.append(self._job_table_html("Best-Paying", best))
        body.append("<h2>Salary benchmark</h2>")
        body.append(self.salary_card_html(context))
        body.append('<h2 id="sec-exec">Hiring managers</h2>')
        cards = self.exec_cards(context)
        page_cards, pager = self.paginate(
            handler, cards, "exec", "Hiring managers")
        body.append(pager)
        if not cards:
            body.append('<div class="card">No exec cards yet. The '
                        'find_execs tool selects the hiring manager '
                        'and VP/C-level owner with ownership '
                        'confidence shown.</div>')
        body += [self.exec_card_html(c) for c in page_cards]
        body.append(pager)
        body.append(self.outreach_drafts_html(handler, context))
        return self.page(handler, "Providers", "".join(body),
                         "providers")

    # -- Referrals ----------------------------------------------------
    def referrals(self, handler):
        rows = self.store.list_referrals()
        body = ["<h2>Referrals</h2>",
                '<div class="card"><div class="meta">Your agent drafts. '
                'You approve and send every message yourself. Nothing '
                'sends from here.</div></div>']
        context = self.provider_context()
        cards = self.exec_cards(context)
        if cards:
            body.append('<h2 id="sec-exec">Hiring managers</h2>')
            page_cards, exec_pager = self.paginate(
                handler, cards, "exec", "Hiring managers")
            body.append(exec_pager)
            body += [self.exec_card_html(c) for c in page_cards]
            body.append(exec_pager)
        body.append(self.outreach_drafts_html(handler, context))
        body.append('<h2 id="sec-referrals">Referral list</h2>')
        page_rows, pager = self.paginate(
            handler, rows, "referrals", "Referrals")
        body.append(pager)
        if not rows:
            body.append('<div class="card">No referrals yet</div>')
        for ref in page_rows:
            meta = " · ".join(str(x) for x in (
                ref.get("company"), ref.get("role"), ref.get("status"),
                f'asked {ref["asked_date"]}' if ref.get("asked_date")
                else None, ref.get("outcome")) if x)
            draft = (f'<details><summary>Draft message</summary>'
                     f'<pre>{esc(ref["draft_message"])}</pre></details>'
                     if ref.get("draft_message") else "")
            status_form = (
                f'<form class="inline" method="post" '
                f'action="/referrals/{ref["id"]}/status">'
                f'<input type="hidden" name="csrf" '
                f'value="{self.csrf(handler)}">'
                f'<select name="status" aria-label="Referral status">'
                + "".join(f'<option {"selected" if ref.get("status") == s else ""}>'
                          f'{s}</option>'
                          for s in ("draft", "asked", "replied",
                                    "referred", "declined", "closed"))
                + '</select> <button class="ghost">Save status</button></form>')
            body.append(f'<div class="card"><h3>{esc(ref.get("person_name"))}'
                        f'</h3><div class="meta">{esc(meta)}</div>{draft}'
                        f'{status_form}</div>')
        body.append(pager)
        body.append(
            '<div class="card"><h3>Add a referral</h3>'
            f'<form method="post" action="/referrals">'
            f'<input type="hidden" name="csrf" value="{self.csrf(handler)}">'
            '<label>Person</label><input name="person_name">'
            '<label>Company</label><input name="company">'
            '<label>Role</label><input name="role">'
            '<label>Draft message</label><textarea name="draft_message" '
            'rows="4"></textarea><br><button>Add</button></form></div>')
        return self.page(handler, "Referrals", "".join(body), "referrals")

    # -- Tracker ------------------------------------------------------
    def movement_tiles(self):
        """Movement tiles at Space board level.

        Applied today, in flight, oldest queued age, wait reasons,
        submittable now, and caps ETA. Counts come from jobs,
        dispatch records and evidence, never conflated: applied is
        confirmed, in flight is dispatched or running agents.
        """
        from datetime import datetime, timedelta, timezone
        from urllib.parse import urlparse
        now = datetime.now(timezone.utc)
        today = now.date().isoformat()
        jobs = self.store.list_jobs()
        packets = {}
        for packet in self.store.list_packets():
            if packet.get("status") in ("superseded", "discarded",
                                        "rejected", "submitted"):
                continue
            current = packets.get(packet["job_id"])
            if current is None or str(packet.get("id")) >= str(
                    current.get("id")):
                packets[packet["job_id"]] = packet
        dispatch = []
        report = {"dispatched": 0, "running": 0, "queued": 0,
                  "wait_reasons": {}}
        if hasattr(self.store, "dispatch_report"):
            full = self.store.dispatch_report()
            dispatch = full["records"]
            report = {k: full[k] for k in
                      ("dispatched", "running", "queued",
                       "wait_reasons")}
        applied_today = sum(
            1 for j in jobs if j.get("status") == "applied"
            and str(j.get("applied_at") or "")[:10] == today)
        in_flight = report["dispatched"] + report["running"]
        if not dispatch:
            in_flight = sum(1 for j in jobs
                            if stage(j) == "submitting")
        queued = [d for d in dispatch if d["status"] == "queued"]
        ages = []
        for task in queued:
            try:
                stamp = datetime.fromisoformat(
                    str(task.get("created_at")).replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    stamp = stamp.replace(tzinfo=timezone.utc)
                ages.append(max(0, int((now - stamp).total_seconds())))
            except (TypeError, ValueError):
                continue
        oldest = max(ages) if ages else 0
        oldest_label = (f"{oldest // 3600}h {(oldest % 3600) // 60}m"
                        if oldest >= 3600 else f"{oldest // 60}m")
        # Submittable now: ready packet, not applied or discarded,
        # site under the 5 per hour cap.
        starts = {}
        for task in dispatch:
            stamp = task.get("started_at") or task.get("dispatched_at")
            if not stamp:
                continue
            try:
                when = datetime.fromisoformat(
                    str(stamp).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if now - timedelta(hours=1) < when <= now:
                starts.setdefault(task.get("site") or "unknown",
                                  []).append(when)
        submittable = 0
        caps_eta = []
        for job in jobs:
            if job.get("status") == "applied" or is_discarded(job):
                continue
            packet = packets.get(job["id"])
            if stage(job) != "ready_to_submit" and not (
                    packet and packet.get("status") == "approved"):
                continue
            if packet and hasattr(self.store, "latest_checklist"):
                checklist = self.store.latest_checklist(packet["id"])
                if checklist and not checklist["all_passed"]:
                    continue  # blocked or waiting, not submittable
            url = job.get("apply_url") or job.get("job_url") or ""
            site = (urlparse(str(url)).hostname or "unknown").lower()
            site = site.removeprefix("www.")
            recent = sorted(starts.get(site, []))
            if len(recent) >= 5:
                frees = recent[0] + timedelta(hours=1)
                caps_eta.append(
                    f"{site} frees {frees.strftime('%H:%M')} UTC")
            else:
                submittable += 1
        wait = report.get("wait_reasons") or {}
        wait_label = "; ".join(f"{k}: {v}" for k, v in
                               sorted(wait.items())) or "none"
        tiles = [
            ("Applied today", applied_today),
            ("In flight", in_flight),
            ("Dispatched", report["dispatched"]),
            ("Running", report["running"]),
            ("Queued", report["queued"]),
            ("Oldest queued age", oldest_label if queued else "0m"),
            ("Submittable now", submittable),
        ]
        counts = "".join(
            f'<div class="count"><b>{esc(value)}</b>{esc(label)}</div>'
            for label, value in tiles)
        return (
            '<div class="card"><h3>Movement</h3>'
            f'<div class="counts">{counts}</div>'
            f'<div class="meta">Wait reasons: {esc(wait_label)}.</div>'
            f'<div class="meta">Caps ETA (5 starts per hour per '
            f'site): {esc("; ".join(sorted(set(caps_eta))) or "cap room on every ready site")}.</div>'
            '<div class="meta">One agent per application. Applied '
            'today is confirmed applications. In flight is dispatched '
            'plus running agents. Queued roles carry their wait '
            'reason and are never failed for waiting.</div></div>')

    def evidence_html(self, job, open_panel=False):
        """Expandable submission evidence for one tracker row.

        The panel carries id="evidence-<evidence_id>" so a
        submission alert can deep-link straight to it, and a deep
        link renders it open.
        """
        record = None
        if hasattr(self.store, "get_submission_evidence"):
            record = self.store.get_submission_evidence(job["id"])
        open_attr = " open" if open_panel else ""
        if record is None:
            if job.get("status") == "applied":
                return (f'<details{open_attr}><summary>Submission '
                        'evidence: '
                        'none held</summary><div class="meta">This '
                        'role is marked applied with no evidence '
                        'record. Run backfill to build one from '
                        'packets and answers where held. Missing '
                        'fields will be labelled, never invented.'
                        '</div></details>')
            return ""
        missing = ", ".join(record.get("missing_fields") or []) \
            or "none"
        qa_rows = "".join(
            f'<tr><td>{esc(q.get("question"))}</td>'
            f'<td>{esc(q.get("answer"))}</td></tr>'
            for q in record.get("screening_qa") or [])
        chain = "".join(
            f'<li>{esc(a.get("at"))} {esc(a.get("event") or a.get("type"))} '
            f'{esc(a.get("reason") or a.get("message") or "")}</li>'
            for a in record.get("attempt_chain") or [])
        salary = record.get("salary_answer") or {}
        return (
            f'<details id="evidence-{record["id"]}"{open_attr}>'
            f'<summary>Submission evidence: '
            f'{esc(record["completeness"])}'
            + (f' (missing: {esc(missing)})'
               if record["completeness"] != "complete" else "")
            + '</summary>'
            f'<div class="meta">Submitted {esc(record.get("submitted_at"))} '
            f'via {esc(record.get("apply_route"))} at '
            f'{esc(record.get("apply_url"))}. Source: '
            f'{esc(record.get("source"))}. Hash: '
            f'{esc(str(record.get("content_hash"))[:16])}.</div>'
            f'<div class="meta">Confirmation receipt: '
            f'{esc(record.get("confirmation_receipt"))}</div>'
            + (f'<div class="meta">CV file as sent: '
               f'{esc(record.get("cv_filename"))} '
               f'({esc(record.get("cv_file_format"))}, '
               f'{esc(_file_size(record.get("cv_file_size_bytes")))}, '
               f'pages {esc(record.get("cv_file_page_count") or "unknown")}'
               f', file hash '
               f'{esc(str(record.get("cv_file_sha256") or "")[:12])}, '
               f'master hash '
               f'{esc(str(record.get("cv_master_sha256") or "")[:12])})'
               '</div>' if record.get("cv_file_sha256") else "")
            + f'<div class="meta">Salary answer: '
            f'{esc(salary.get("value") or salary.get("answer"))} '
            f'{esc(salary.get("currency"))} '
            f'({esc(salary.get("source"))})</div>'
            + (f'<div class="scroll"><table><tr><th>Screening '
               f'question</th><th>Answer as sent</th></tr>{qa_rows}'
               f'</table></div>' if qa_rows else
               '<div class="meta">Screening Q and A: none held.</div>')
            + f'<details><summary>CV as sent</summary><pre>'
              f'{esc(record.get("cv_as_sent"))}</pre></details>'
              f'<details><summary>Cover letter as sent</summary><pre>'
              f'{esc(record.get("cover_letter_as_sent"))}</pre></details>'
            + (f'<div class="meta">Attempt chain:</div><ul>{chain}</ul>'
               if chain else "")
            + f'<a href="/tracker/{job["id"]}/evidence.json">'
              'Download evidence JSON</a></details>')

    def tracker_rows(self):
        packets = {}
        for packet in self.store.list_packets():
            if packet.get("status") in ("superseded", "discarded",
                                        "rejected", "submitted"):
                continue
            current = packets.get(packet["job_id"])
            if current is None or str(packet.get("id")) >= str(
                    current.get("id")):
                packets[packet["job_id"]] = packet  # latest wins, id order
        referrals = {}
        for ref in self.store.list_referrals():
            if ref.get("job_id") is not None:
                referrals.setdefault(ref["job_id"], []).append(ref)
        exec_cards = self.store.get_setting("exec_cards", []) or []
        rows = []
        for job in self.store.list_jobs():
            execs = [card for card in exec_cards
                     if isinstance(card, dict)
                     and str(card.get("company") or "").casefold()
                     == str(job.get("company") or "").casefold()]
            if _TRACKER is not None:
                display = _TRACKER.build_display_row(
                    job, packet=packets.get(job["id"]),
                    referrals=referrals.get(job["id"], []),
                    exec_contacts=execs)
            else:
                display = dict(job)
            row = {f: display.get(f, job.get(f)) for f in TRACKER_FIELDS}
            names = row.get("connections")
            if isinstance(names, (list, tuple)):
                row["connections"] = "; ".join(names) if names else "no"
            elif not names:
                row["connections"] = "no"
            if not row.get("cover_letter"):
                row["cover_letter"] = job.get("cover_letter_mode") \
                    or "unknown"
            row["stage"] = stage(job)
            record = None
            if hasattr(self.store, "get_submission_evidence"):
                record = self.store.get_submission_evidence(job["id"])
            row["evidence_status"] = (
                record["completeness"] if record else
                ("none held" if job.get("status") == "applied"
                 else "not submitted"))
            row["evidence_missing"] = (
                ", ".join(record.get("missing_fields") or [])
                if record else "")
            task = None
            if hasattr(self.store, "get_dispatch"):
                task = self.store.get_dispatch(job["id"])
            row["dispatch_status"] = (
                f'{task["status"]}: {task.get("wait_reason") or ""}'
                if task else "")
            rows.append(row)
        return rows

    def tracker(self, handler):
        rows = self.tracker_rows()
        jobs = {job["id"]: job for job in self.store.list_jobs()}
        # Deep link from a submission alert: ?job=<id> plus an
        # #evidence-<evidence_id> fragment. Pagination jumps to the
        # page holding that row, the row and card highlight, and
        # the evidence panel renders open at the fragment.
        query = self._query(handler)
        focus_id = None
        try:
            focus_id = int(query.get("job", [None])[0])
        except (TypeError, ValueError):
            focus_id = None
        focus_index = next(
            (i for i, row in enumerate(rows)
             if row.get("id") == focus_id), None) \
            if focus_id is not None else None
        body = ["<h2>Tracker</h2>"]
        if focus_id is not None and focus_index is None:
            body.append(
                '<div class="notice err" role="alert">That '
                'submission link points to a role that is not on '
                'this tracker. The full tracker is below.</div>')
        elif focus_index is not None:
            focused = jobs.get(focus_id, {})
            body.append(
                '<div class="notice ok" role="status">Showing the '
                f'submission for {esc(focused.get("title"))} at '
                f'{esc(focused.get("company"))}. Its row is '
                'highlighted and its evidence panel is open below. '
                '<a href="/tracker">Show the full tracker</a></div>')
        body += [self.movement_tiles(),
                '<div class="card"><a href="/tracker/export.csv">'
                'Download CSV</a> \u00b7 <a href="/tracker/export.json">'
                'Download JSON</a> \u00b7 '
                '<a href="/evidence/manifest.json">'
                'Evidence manifest</a>'
                '<div class="meta">Every column, in a bounded panel. ''Scroll sideways inside it; Position stays pinned. '
                'SHADE is the real story behind the outcome, written '
                'by you. A contact email shows only when verified or '
                'entered by you, never guessed.</div></div>']
        page_rows, pager = self.paginate(
            handler, rows, "tracker", "Tracker rows", default_per=25,
            focus_index=focus_index)
        body.append('<div class="counts toolbar">'
                    f'<div class="count"><b>{len(rows)}</b>'
                    'Tracked roles</div></div>')
        body.append(pager)
        if not rows:
            body.append('<div class="card">No roles tracked yet.</div>')
            return self.page(handler, "Tracker", "".join(body),
                             "tracker")
        head = "".join(f"<th>{esc(TRACKER_LABELS.get(f, f))}</th>"
                       for f in TRACKER_FIELDS)
        lines = []
        for row in page_rows:
            cells = []
            for field in TRACKER_FIELDS:
                value = row.get(field)
                if field == "display_status":
                    pill = str(value or "pending")
                    cls = pill.split()[0]
                    cells.append(
                        f'<td><span class="pill {esc(cls)}">'
                        f'{esc(pill)}</span></td>')
                else:
                    cells.append(f"<td>{esc(value)}</td>")
            row_cls = ' class="highlight"' \
                if row.get("id") == focus_id else ""
            lines.append(
                f'<tr id="job-row-{row["id"]}"{row_cls}>'
                f"{''.join(cells)}</tr>")
        table_html = (
            f'<div class="card" id="sec-tracker">'
            f'<div class="scroll tracker-panel" tabindex="0" '
            f'role="region" aria-label="Tracker table, scrollable">'
            f'<table class="tracker"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(lines)}</tbody></table></div></div>')
        cards = []
        for row in page_rows:
            job = jobs.get(row["id"], {})
            fields = []
            for field in EDITABLE_TRACKER:
                label = TRACKER_LABELS.get(
                    field, field.replace("_", " ").title())
                if field == "cover_letter_mode":
                    label = "Cover Letter"
                value = job.get(field)
                if field in TRACKER_SELECTS:
                    options = "".join(
                        f'<option value="{esc(option)}"'
                        f'{" selected" if (value or "") == option else ""}>'
                        f'{esc(option or "not set")}</option>'
                        for option in TRACKER_SELECTS[field])
                    fields.append(
                        f'<label>{esc(label)}</label>'
                        f'<select name="{field}" '
                        f'aria-label="{esc(label)}">{options}</select>')
                elif field in ("shade", "notes"):
                    fields.append(
                        f'<label>{esc(label)}</label>'
                        f'<textarea name="{field}" rows="3" '
                        f'aria-label="{esc(label)}">'
                        f'{esc(value)}</textarea>')
                else:
                    fields.append(
                        f'<label>{esc(label)}</label>'
                        f'<input name="{field}" value="{esc(value)}" '
                        f'aria-label="{esc(label)}">')
            focused = row.get("id") == focus_id
            cards.append((focused, 
                f'<div class="card{" highlight" if focused else ""}" '
                f'id="job-{row["id"]}">'
                f'<h3>{esc(row.get("title"))} at '
                f'{esc(row.get("company"))}</h3>'
                f'<details><summary>Edit tracker fields</summary>'
                f'<form method="post" action="/tracker/{row["id"]}">'
                f'<input type="hidden" name="csrf" '
                f'value="{self.csrf(handler)}">{"".join(fields)}<br>'
                f'<button>Save</button></form></details>'
                + self.evidence_html(job, open_panel=focused)
                + '</div>'))
        # A deep-linked submission card sits above the table, evidence
        # open, so the alert link lands on the submission itself. Its
        # table row stays highlighted on the page pagination jumped to.
        focused_cards = [html for focused, html in cards if focused]
        other_cards = [html for focused, html in cards if not focused]
        body.extend(focused_cards)
        body.append(table_html)
        body.append(pager)
        body.extend(other_cards)
        return self.page(handler, "Tracker", "".join(body), "tracker")

    # -- Settings -----------------------------------------------------
    def settings(self, handler):
        store = self.store
        profile = store.get_setting("profile", {}) or {}
        answer_bank = profile.get("answer_bank") or {}
        bank_lines = "\n".join(f"{k} = {v}" for k, v in answer_bank.items())
        csrf = self.csrf(handler)
        benchmark_rows = ""
        for row in store.get_salary_benchmark():
            key = f'{row["region"]}|{row["level"]}'
            benchmark_rows += (
                f'<tr><td>{esc(row["region"])}</td><td>{esc(row["level"])}</td>'
                f'<td>{esc(row["currency"])}/{esc(row["period"])}</td>'
                + "".join(
                    f'<td><input name="bench:{esc(key)}:{f}" '
                    f'value="{esc(row[f])}" size="9" inputmode="decimal"></td>'
                    for f in ("floor", "target", "stretch"))
                + "</tr>")
        mode = store.get_submit_mode()
        preset = {}
        getter = getattr(store, "get_automatic_applications", None)
        if callable(getter):
            preset = getter() or {}
        else:
            preset = store.get_setting("automatic_applications", {}) or {}
        preset_on = preset.get("enabled") is True
        ring_boxes = "".join(
            f'<label><input type="checkbox" name="rings" value="{r}"'
            f'{" checked" if r in (preset.get("rings") or ["ring1", "ring2", "unknown"]) else ""}>'
            f' {r}</label> '
            for r in ("ring1", "ring2", "ring3", "unknown"))
        excluded_elig = preset.get("excluded_eligibility") or []

        def elig_checked(tag):
            if tag == "unclear":
                # Unclear passes unless explicitly excluded, so
                # the box shows that truth for older presets too.
                return tag not in excluded_elig
            return tag in (preset.get("allowed_eligibility") or [])

        elig_boxes = "".join(
            f'<label><input type="checkbox" name="allowed_eligibility" '
            f'value="{tag}"'
            f'{" checked" if elig_checked(tag) else ""}>'
            f' {esc(ELIGIBILITY_LABELS.get(tag, tag))}</label> '
            for tag in ("home_country", "region", "nigeria",
                        "emea_africa", "worldwide",
                        "relocation_sponsorship", "unclear"))
        alerts = {}
        getter = getattr(store, "get_notification_settings", None)
        if callable(getter):
            alerts = getter() or {}
        alerts_on = alerts.get("enabled") is not False
        pending_alerts = 0
        if hasattr(store, "list_notifications"):
            pending_alerts = len(store.list_notifications(
                status="pending"))
        body = f"""
<h2>Settings</h2>
<div class="card"><h3>Profile</h3>
<form method="post" action="/settings/profile">
<input type="hidden" name="csrf" value="{csrf}">
<label>Name</label><input name="name" value="{esc(profile.get('name'))}">
<label>Email</label><input name="email" value="{esc(profile.get('email'))}">
<label>Phone</label><input name="phone" value="{esc(profile.get('phone'))}">
<label>Home country</label>
<input name="home_country" value="{esc(store.get_setting('home_country', ''))}">
<label>Preferred title (the title family used by the YC no-date exception)</label>
<input name="preferred_title" value="{esc(profile.get('preferred_title'))}"
 placeholder="e.g. Registered Nurse">
<div class="meta">A Y Combinator role with no posting date whose title
matches this family enters the pipeline under the YC no-date exception
instead of manual browse. The ring stays unknown, no date is guessed,
and every other gate is unchanged.</div>
<label>Master resume (tailoring only ever adds to this; nothing is removed)</label>
<textarea name="master_resume" rows="12">{esc(store.get_setting('master_resume', ''))}</textarea>
<br><button>Save profile</button></form></div>
{self.master_file_card(handler)}

<div class="card"><h3>Keyword lists</h3>
<div class="meta">One keyword per line. Whitelisted titles always reach
Review. Blacklist wins over whitelist. Saving re-checks the board;
roles you skipped stay skipped.</div>
<form method="post" action="/settings/lists">
<input type="hidden" name="csrf" value="{csrf}">
<label>Whitelist (seeded with one example title, replace with
your role family)</label>
<textarea name="whitelist" rows="4">{esc(chr(10).join(store.get_whitelist()))}</textarea>
<label>Blacklist</label>
<textarea name="blacklist" rows="4">{esc(chr(10).join(store.get_blacklist()))}</textarea>
<br><button>Save lists</button></form></div>

<div class="card"><h3>Approval mode and hunts</h3>
<form method="post" action="/settings/mode">
<input type="hidden" name="csrf" value="{csrf}">
<label>Packet mode</label>
<select name="submit_mode">
<option value="packet_review" {"selected" if mode != "auto" else ""}>
I approve each packet</option>
<option value="auto" {"selected" if mode == "auto" else ""}>
Auto, packets approve themselves after I approve the role</option>
</select>
<label>Hunt times (comma separated, 24h)</label>
<input name="hunt_times" value="{esc(store.get_setting('hunt_times', '06:00, 09:00, 12:00, 15:00, 18:00'))}">
<label>Timezone</label>
<input name="timezone" value="{esc(store.get_setting('timezone', ''))}"
 placeholder="e.g. Africa/Lagos">
<br><button>Save</button></form></div>

<div class="card"><h3>Automatic applications</h3>
<div class="meta">One toggle, OFF by default. Nobody enables it for
you. When ON, roles that fit every preset parameter below are
auto-tailored and applied without per-role approval, and every
auto-approval is audit-logged with its parameter match proof.
Caps, the 16-item checklist, LinkedIn hunt-only, no duplicates and
the CAPTCHA stop still apply. A needs-handoff outcome discards the
role with its reason. When OFF, you approve every role yourself,
exactly as before. Currently: <b>{"ON" if preset_on else "OFF"}</b>.</div>
<form method="post" action="/settings/automatic-applications">
<input type="hidden" name="csrf" value="{csrf}">
<label><input type="checkbox" name="enabled" value="1"
{"checked" if preset_on else ""}> Automatic applications ON</label>
<label><input type="checkbox" name="confirm_enable" value="1">
I understand fitting roles will be applied without per-role
approval (required to turn ON)</label>
<label>Fit threshold (0 to 100)</label>
<input name="fit_threshold" value="{esc(preset.get('fit_threshold', 60))}"
 inputmode="decimal">
<label>Rings allowed</label><div>{ring_boxes}</div>
<label>Eligibility allowed</label><div>{elig_boxes}</div>
<div class="meta">Eligibility unclear means the posting shows no
restriction evidence. It passes automatic applications unless you
untick it here, which records an explicit exclusion. Country
restricted roles never pass, and the 16-item checklist still gates
every send.</div>
<label><input type="checkbox" name="require_whitelist_match" value="1"
{"checked" if preset.get('require_whitelist_match') else ""}>
Require a whitelist match (keyword lists above; blacklist always
blocks)</label>
<label>Salary floor amount (blank means no floor)</label>
<input name="salary_floor_amount"
 value="{esc(preset.get('salary_floor_amount') or '')}" inputmode="decimal">
<label>Salary floor currency</label>
<input name="salary_floor_currency"
 value="{esc(preset.get('salary_floor_currency') or '')}"
 placeholder="e.g. USD">
<label>Salary floor period</label>
<input name="salary_floor_period"
 value="{esc(preset.get('salary_floor_period') or '')}"
 placeholder="month or year">
<label>Allowed countries (comma separated, blank means any)</label>
<input name="allowed_countries"
 value="{esc(', '.join(preset.get('allowed_countries') or []))}">
<label>Blocked countries (comma separated)</label>
<input name="blocked_countries"
 value="{esc(', '.join(preset.get('blocked_countries') or []))}">
<div class="meta">There is no daily application cap or ceiling.
The per-site pace of 5 starts per hour still applies.</div>
<br><button>Save automatic applications</button></form></div>

<div class="card"><h3>Submission alerts</h3>
<div class="meta">Every successful application submission sends you
one alert, linked to that submission on the tracker. Alerts are
never batched into a digest, and failed or discarded roles never
notify as success. ON by default. Currently:
<b>{"ON" if alerts_on else "OFF"}</b>. {pending_alerts} alert(s)
waiting in the outbox for your agent to send. Quiet hours defer an
alert until the window ends; they never drop it. Switching alerts
off keeps a suppressed record of each submission for audit.</div>
<form method="post" action="/settings/notifications">
<input type="hidden" name="csrf" value="{csrf}">
<label><input type="checkbox" name="enabled" value="1"
{"checked" if alerts_on else ""}> Submission alerts ON</label>
<label>Channel</label>
<select name="channel">
<option value="agent_chat"
{"selected" if alerts.get('channel') not in ('webhook', 'telegram') else ""}>
Agent chat (your agent sends each alert in chat)</option>
<option value="webhook"
{"selected" if alerts.get('channel') == 'webhook' else ""}>
Webhook (POST each alert to a URL)</option>
<option value="telegram"
{"selected" if alerts.get('channel') == 'telegram' else ""}>
Telegram (your linked bot sends each alert)</option>
</select>
<div class="meta">Telegram setup, link, test and unlink:
docs/telegram-alerts.md. The bot token lives only in secure
storage, never in Settings. Telegram chosen but not linked leaves
alerts pending; nothing falls back silently.</div>
<label>Webhook URL (webhook channel only)</label>
<input name="webhook_url" value="{esc(alerts.get('webhook_url') or '')}"
 placeholder="https://example.com/hooks/submissions">
<label>Quiet hours start (24h, blank for none)</label>
<input name="quiet_hours_start" type="time"
 value="{esc(alerts.get('quiet_hours_start') or '')}">
<label>Quiet hours end (24h)</label>
<input name="quiet_hours_end" type="time"
 value="{esc(alerts.get('quiet_hours_end') or '')}">
<label>Timezone for alert times</label>
<input name="timezone" value="{esc(alerts.get('timezone') or 'Africa/Lagos')}"
 placeholder="e.g. Africa/Lagos">
<label>Tracker base URL used in alert links</label>
<input name="tracker_base_url"
 value="{esc(alerts.get('tracker_base_url') or 'http://localhost:8766')}"
 placeholder="http://localhost:8766">
<br><button>Save submission alerts</button></form></div>

<div class="card"><h3>Autostart</h3>
<div class="meta">Start the board at logon and restart it if it dies
or stops answering. Install once from the autostart folder:
Windows install-windows.ps1, macOS install-macos.sh, Linux
install-linux.sh. This switch is the off switch: OFF stops the
supervisor and it restarts nothing. Currently:
<b>{"ON" if store.get_setting('autostart_enabled', True) is not False else "OFF"}</b>.</div>
<form method="post" action="/settings/autostart">
<input type="hidden" name="csrf" value="{csrf}">
<label><input type="checkbox" name="enabled" value="1"
{"checked" if store.get_setting('autostart_enabled', True) is not False else ""}>
Autostart ON</label>
<br><button>Save autostart</button></form></div>

<div class="card"><h3>Secret file and token rotation</h3>
<div class="meta">Your approval token lives in your environment or
in jaw.env beside the package. That file must be readable by you
only: the installers lock it (mode 600, or a user-only Windows ACL),
and python3 tools/lock_secrets.py re-locks it any time.
Rotate your user token when a machine or agent changes hands, or a
token may have leaked: 1. Generate a new long random token.
2. Put it in jaw.env or your environment as JAW_USER_TOKEN, replacing
the old value. 3. Restart the board and the MCP server. The old
token stops working at restart. 4. Re-lock jaw.env. Never paste a
token into chat, a commit, or a screenshot.</div></div>

<div class="card"><h3>Voice sample</h3>
<div class="meta">Paste 2 to 3 paragraphs of your own writing. The
humanizer matches its sentence length, word choice and openings in
packets, cover letters, answers, outreach and follow-ups. The banned
dash rule still wins. No detector promise is made.</div>
<form method="post" action="/settings/voice-sample">
<input type="hidden" name="csrf" value="{csrf}">
<label>Your writing sample</label>
<textarea name="voice_sample" rows="6">{esc(store.get_setting('voice_sample', ''))}</textarea>
<br><button>Save voice sample</button></form></div>

<div class="card"><h3>Master cover letter</h3>
<div class="meta">Stored like the master resume. Tailoring changes
employer, role and ATS slots only. Tone, writing style and design
format are preserved, nothing invented. Submissions are PDF only
with this master filename; Word only when the page specifically
requests or allows Word.</div>
<form method="post" action="/settings/master-cover">
<input type="hidden" name="csrf" value="{csrf}">
<label>Master filename</label>
<input name="master_cover_filename" value="{esc((store.get_master_cover_letter() or {}).get('filename','')) if hasattr(store,'get_master_cover_letter') else ''}">
<label>Master cover letter</label>
<textarea name="master_cover_letter" rows="12">{esc((store.get_master_cover_letter() or {}).get('text','')) if hasattr(store,'get_master_cover_letter') else ''}</textarea>
<br><button>Save master cover letter</button></form></div>

<div class="card"><h3>Application Form Filling Guide</h3>
<div class="meta">Editable directives for agents driving application
submissions. Every dispatch carries this guide and its version;
agents log the version in evidence. Edits take effect on the next
dispatch, immediately for outgoing applications.</div>
<form method="post" action="/settings/form-guide">
<input type="hidden" name="csrf" value="{csrf}">
<textarea name="form_filling_guide" rows="14">{esc(store.get_form_filling_guide()) if hasattr(store,'get_form_filling_guide') else ''}</textarea>
<br><button>Save form filling guide</button></form></div>

<div class="card"><h3>Screening answer bank</h3>
<div class="meta">One answer per line, as: question topic = your true
answer. Agents use these word for word and never guess a knockout
answer.</div>
<form method="post" action="/settings/answers">
<input type="hidden" name="csrf" value="{csrf}">
<textarea name="answer_bank" rows="6">{esc(bank_lines)}</textarea>
<br><button>Save answers</button></form></div>

<div class="card"><h3>Salary benchmark (editable example)</h3>
<div class="meta">This table ships as an example for one role
family in a few regions. Replace it with your role and your region:
levels are generic (Associate, Mid, Senior, Lead/Principal,
Director/VP) and every cell edits. Floor, target, stretch per
region and level. If a job
posts a range, the answer sits inside it, closest to target, never
below the floor. If it posts none, the benchmark answer is used.
Check every floor: an employer may treat the low end as the number
you would accept.</div>
<form method="post" action="/settings/benchmark">
<input type="hidden" name="csrf" value="{csrf}">
<div class="scroll"><table><tr><th>Region</th><th>Level</th>
<th>Currency</th><th>Floor</th><th>Target</th><th>Stretch</th></tr>
{benchmark_rows}</table></div>
<br><button>Save benchmark</button></form></div>
""" + self.salary_card_html()
        return self.page(handler, "Settings", body, "settings")

    # -- actions ------------------------------------------------------
    def approve_job(self, job):
        if job.get("status") == "discarded" or stage(job) == "discarded":
            raise ValueError(
                "Discarded needs-handoff roles never return to an "
                "active queue and are never resubmitted.")
        if job.get("blacklist_match"):
            raise ValueError("Blacklisted roles never approve. Remove the "
                             "blacklist keyword first.")
        self.store.set_job_status(job["id"], "approved", decided_by="user")
        self.store.update_job(job["id"], workflow_stage="approved")
        self.store.add_event("user_approved", f"User approved job "
                             f"{job['id']}.", job_id=job["id"])

    def save_automatic_applications(self, form):
        """User-only by the unlock gate in handle_post.

        Turning ON needs the confirm tick as well as the toggle, so
        a stray click never enables automatic applications.
        """
        import importlib.util
        import types
        root = Path(__file__).resolve().parent.parent
        package = sys.modules.get("jaw_pipeline")
        if package is None:
            package = types.ModuleType("jaw_pipeline")
            package.__path__ = [str(root / "pipeline")]
            sys.modules["jaw_pipeline"] = package
        if "jaw_pipeline.auto_apply" not in sys.modules:
            spec = importlib.util.spec_from_file_location(
                "jaw_pipeline.auto_apply",
                root / "pipeline" / "auto_apply.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = module
            spec.loader.exec_module(module)
        auto_apply = sys.modules["jaw_pipeline.auto_apply"]
        enabled = form.get("enabled", [""])[0] == "1"
        current = {}
        getter = getattr(self.store, "get_automatic_applications", None)
        if callable(getter):
            current = getter() or {}
        if enabled and current.get("enabled") is not True and \
                form.get("confirm_enable", [""])[0] != "1":
            raise ValueError(
                "Tick the confirm box to turn automatic "
                "applications ON. Nothing was changed.")
        def number(name, cast=float):
            raw = form.get(name, [""])[0].strip()
            if not raw:
                return None
            try:
                return cast(raw)
            except ValueError:
                raise ValueError(f"{name} must be a number.")
        split = lambda name: [part.strip() for part in
                              form.get(name, [""])[0].split(",")
                              if part.strip()]
        data = {
            "enabled": enabled,
            "fit_threshold": number("fit_threshold") or 60,
            "rings": form.get("rings", []),
            "allowed_eligibility": form.get("allowed_eligibility", []),
            "excluded_eligibility": (
                [] if "unclear" in form.get("allowed_eligibility", [])
                else ["unclear"]),
            "require_whitelist_match":
                form.get("require_whitelist_match", [""])[0] == "1",
            "whitelist": current.get("whitelist") or [],
            "blacklist": current.get("blacklist") or [],
            "salary_floor_amount": number("salary_floor_amount"),
            "salary_floor_currency":
                form.get("salary_floor_currency", [""])[0].strip(),
            "salary_floor_period":
                form.get("salary_floor_period", [""])[0].strip(),
            "allowed_countries": split("allowed_countries"),
            "blocked_countries": split("blocked_countries"),
            "enabled_at": current.get("enabled_at"),
            "enabled_by": current.get("enabled_by"),
        }
        try:
            preset = auto_apply.AutomaticApplications.from_dict(data)
        except ValueError as exc:
            raise ValueError(
                f"Automatic applications settings refused: {exc}")
        if preset.enabled and current.get("enabled") is not True:
            preset = preset.turned_on()
        if not preset.enabled:
            preset = preset.turned_off()
        stored = preset.to_dict()
        self.store.set_setting("automatic_applications", stored)
        self.store.add_event(
            "automatic_applications_setting",
            "automatic applications turned "
            + ("ON by the user in Settings" if preset.enabled
               else "OFF by the user in Settings"),
            metadata={"automatic_applications": stored})
        state = "ON" if preset.enabled else "OFF"
        return f"/settings?ok=Automatic+applications+{state}."

    def handle_post(self, handler, path, form):
        """Return (redirect_path) after handling, or raise ValueError."""
        sess = self.session(handler)
        if path == "/unlock":
            if not hmac.compare_digest(form.get("csrf", [""])[0],
                                       sess["csrf"]):
                raise ValueError("Form check failed. Reload and try again.")
            if not self.user_token:
                raise ValueError("JAW_USER_TOKEN is not set on this "
                                 "machine, so unlocking is impossible. "
                                 "Set it and restart the UI.")
            supplied = form.get("token", [""])[0].strip()
            if not hmac.compare_digest(supplied, self.user_token):
                self.store.add_event(
                    "ui_unlock_refused",
                    "Wrong user token at the UI (received "
                    f"{len(supplied)} characters, expected "
                    f"{len(self.user_token)}).")
                raise ValueError(
                    "That token does not match. Still locked. "
                    f"Received {len(supplied)} characters; the token is "
                    f"{len(self.user_token)} characters long.")
            sess["unlocked"] = True
            return "/review?ok=Unlocked.+You+can+approve+and+save+now."
        error = self.require_user(handler, form)
        if error:
            self.store.add_event("ui_change_refused", error)
            raise PermissionError(error)
        if path == "/lock":
            sess["unlocked"] = False
            return "/review?ok=Locked."
        if path == "/instrument/digest-snapshot":
            data = self.instrument_data()
            self.store.set_cursor(
                "delta_digest_snapshot", data.get("snapshot") or {})
            self.store.add_event(
                "delta_digest_snapshot",
                "Delta digest snapshot recorded by the user.")
            return ("/instrument?ok=Snapshot+recorded.+The+next+"
                    "delta+compares+against+these+numbers.")
        if path == "/approve-all":
            if form.get("confirm", [""])[0] != "1":
                raise ValueError("Tick the confirm box first.")
            approved = 0
            for job in self.store.list_jobs():
                if stage(job) != "awaiting_approval":
                    continue  # manual browse never bulk-approves
                if job.get("ring") not in ("ring1", "ring2") \
                        and not job.get("promoted_from_manual"):
                    continue
                if job.get("blacklist_match"):
                    continue
                self.approve_job(job)
                approved += 1
            return f"/review?ok=Approved+{approved}+roles."
        parts = [p for p in path.split("/") if p]
        if len(parts) == 3 and parts[0] == "jobs":
            job = self.store.get_job(int(parts[1]))
            if not job:
                raise ValueError("Role not found.")
            action = parts[2]
            if action == "approve":
                self.approve_job(job)
                return "/review?ok=Role+approved."
            if action == "skip":
                self.store.set_job_status(job["id"], "skipped",
                                          decided_by="user")
                self.store.update_job(job["id"], workflow_stage="skipped")
                return "/review?ok=Role+skipped."
            if action == "promote":
                if job.get("blacklist_match"):
                    raise ValueError("Blacklisted roles cannot be promoted.")
                self.store.update_job(
                    job["id"], workflow_stage="awaiting_approval",
                    promoted_from_manual=1)
                self.store.add_event(
                    "promoted_from_manual",
                    f"Job {job['id']} moved to approval queue; "
                    "not approved.", job_id=job["id"])
                return ("/review?ok=Moved+to+the+approval+queue."
                        "+Not+approved+yet.")
        if len(parts) == 3 and parts[0] == "packets":
            packet = self.store.get_packet(int(parts[1]))
            if not packet:
                raise ValueError("Packet not found.")
            if parts[2] == "approve":
                gate = _writing_pass(
                    str(packet.get("tailored_resume") or "") + "\n"
                    + str(packet.get("cover_letter") or ""),
                    kind="prose")
                packet_text = (str(packet.get("tailored_resume") or "")
                               + str(packet.get("cover_letter") or ""))
                if not gate["passed"] or chr(0x2014) in packet_text \
                        or chr(0x2013) in packet_text:
                    raise ValueError(
                        "Writing gate failed: banned dash present in the "
                        "packet. Rewrite it with a period, comma, "
                        "colon, or plain hyphen before approving.")
                self.store.set_packet_status(packet["id"], "approved",
                                             decided_by="user")
                self.store.update_job(packet["job_id"],
                                      workflow_stage="ready_to_submit")
                return "/pipeline?ok=Packet+approved.+Nothing+sent+yet."
            if parts[2] == "reject":
                self.store.set_packet_status(packet["id"], "rejected",
                                             decided_by="user")
                return "/pipeline?ok=Packet+rejected."
        if path == "/profile/ingest":
            proof = _proof_module()
            if proof is None:
                raise ValueError("Proof ledger unavailable.")
            report = proof.ingest_source(
                self.store, kind="manual",
                label=form.get("label", ["Manual notes"])[0],
                text=form.get("text", [""])[0], reviewed=False)
            return ("/profile?ok=Ledger+ingest:+"
                    f"{report['pulled']}+claims+pulled,+"
                    f"{report['skipped']}+skipped,+"
                    f"{report['capped']}+capped.+"
                    "Claims+start+not+reviewed.")
        if len(parts) == 4 and parts[0] == "profile" \
                and parts[1] == "sources" and parts[3] == "delete":
            counts = self.store.delete_profile_source(int(parts[2]))
            self.store.add_event(
                "ledger_source_deleted",
                f"Profile source {parts[2]} deleted by the user; "
                f"{counts['claims_deleted']} claims cascaded.")
            return ("/profile?ok=Source+deleted;+"
                    f"{counts['claims_deleted']}+claims+cascaded.")
        if len(parts) == 4 and parts[0] == "profile" \
                and parts[1] == "claims" and parts[3] == "review":
            reviewed = form.get("reviewed", ["1"])[0] == "1"
            self.store.set_claim_reviewed(int(parts[2]), reviewed)
            return ("/profile?ok=Claim+marked+"
                    + ("reviewed." if reviewed
                       else "not+reviewed."))
        if path == "/referrals":
            self.store.add_referral({
                "person_name": form.get("person_name", [""])[0],
                "company": form.get("company", [""])[0],
                "role": form.get("role", [""])[0],
                "draft_message": _writing_pass(
                    form.get("draft_message", [""])[0], kind="prose",
                    voice_sample=self.store.get_setting(
                        "voice_sample", "") or None)["text"],
                "status": "draft"})
            return "/referrals?ok=Referral+added."
        if len(parts) == 3 and parts[0] == "referrals" \
                and parts[2] == "status":
            status = form.get("status", ["draft"])[0]
            update = {"id": int(parts[1]), "status": status}
            if status == "asked":
                from datetime import date
                update["asked_date"] = date.today().isoformat()
            self.store.add_referral(update)
            self.store.add_event("referral_status",
                                 f"Referral {parts[1]} marked {status} "
                                 "by the user.")
            return "/referrals?ok=Referral+status+saved."
        if len(parts) == 2 and parts[0] == "tracker":
            fields = {f: form.get(f, [""])[0] for f in EDITABLE_TRACKER}
            voice = self.store.get_setting("voice_sample", "") or None
            for prose in ("notes", "shade", "latest_word"):
                if fields.get(prose):
                    fields[prose] = _writing_pass(
                        fields[prose], kind="prose",
                        voice_sample=voice)["text"]
            self.store.update_job(int(parts[1]), **fields)
            return "/tracker?ok=Tracker+row+saved."
        if path == "/settings/profile":
            profile = self.store.get_setting("profile", {}) or {}
            for key in ("name", "email", "phone", "preferred_title"):
                profile[key] = form.get(key, [""])[0]
            self.store.set_setting("profile", profile)
            self.store.set_setting("home_country",
                                   form.get("home_country", [""])[0])
            self.store.set_setting("master_resume",
                                   form.get("master_resume", [""])[0])
            return "/settings?ok=Profile+saved."
        if path == "/settings/lists":
            split = lambda name: [ln.strip() for ln in
                                  form.get(name, [""])[0].splitlines()
                                  if ln.strip()]
            self.store.set_whitelist(split("whitelist"))
            self.store.set_blacklist(split("blacklist"))
            return "/settings?ok=Keyword+lists+saved."
        if path == "/settings/mode":
            self.store.set_submit_mode(form.get("submit_mode",
                                                ["packet_review"])[0])
            self.store.set_setting("hunt_times",
                                   form.get("hunt_times", [""])[0])
            self.store.set_setting("timezone",
                                   form.get("timezone", [""])[0])
            return "/settings?ok=Mode+and+hunt+times+saved."
        if path == "/settings/automatic-applications":
            return self.save_automatic_applications(form)
        if path == "/settings/autostart":
            enabled = form.get("enabled", [""])[0] == "1"
            self.store.set_setting("autostart_enabled", enabled)
            self.store.add_event(
                "autostart_setting",
                "Autostart " + ("ON" if enabled else "OFF")
                + " by the user in Settings.")
            return ("/settings?ok=Autostart+"
                    + ("ON." if enabled else "OFF."))
        if path == "/settings/notifications":
            data = {
                "enabled": form.get("enabled", [""])[0] == "1",
                "channel": form.get("channel", ["agent_chat"])[0],
                "webhook_url": form.get("webhook_url", [""])[0].strip(),
                "quiet_hours_start":
                    form.get("quiet_hours_start", [""])[0].strip() or None,
                "quiet_hours_end":
                    form.get("quiet_hours_end", [""])[0].strip() or None,
                "timezone": form.get("timezone", [""])[0].strip()
                or "Africa/Lagos",
                "tracker_base_url":
                    form.get("tracker_base_url", [""])[0].strip()
                    or "http://localhost:8766",
            }
            saved = self.store.set_notification_settings(data)
            self.store.add_event(
                "submission_alerts_setting",
                "submission alerts turned "
                + ("ON" if saved["enabled"] else "OFF")
                + " by the user in Settings",
                metadata={"submission_alerts": saved})
            state = "ON" if saved["enabled"] else "OFF"
            return f"/settings?ok=Submission+alerts+{state}."
        if path == "/settings/voice-sample":
            sample = form.get("voice_sample", [""])[0].strip()
            if hasattr(self.store, "set_voice_sample"):
                self.store.set_voice_sample(sample)
            else:
                self.store.set_setting("voice_sample", sample)
            profile = self.store.get_setting("profile", {}) or {}
            profile["voice_sample"] = sample
            self.store.set_setting("profile", profile)
            return "/settings?ok=Voice+sample+saved."
        if path == "/settings/master-cover":
            self.store.set_master_cover_letter(
                form.get("master_cover_letter", [""])[0],
                form.get("master_cover_filename", [""])[0])
            return "/settings?ok=Master+cover+letter+saved."
        if path == "/settings/form-guide":
            self.store.set_form_filling_guide(
                form.get("form_filling_guide", [""])[0])
            return "/settings?ok=Form+filling+guide+saved."
        if path == "/settings/answers":
            bank = {}
            for line in form.get("answer_bank", [""])[0].splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    if key.strip():
                        bank[key.strip()] = _writing_pass(
                            value.strip(),
                            voice_sample=self.store.get_setting(
                                "voice_sample", "") or None)["text"]
            profile = self.store.get_setting("profile", {}) or {}
            profile["answer_bank"] = bank
            self.store.set_setting("profile", profile)
            return "/settings?ok=Answer+bank+saved."
        if path == "/settings/benchmark":
            current = {(r["region"], r["level"]): r
                       for r in self.store.get_salary_benchmark()}
            for name, values in form.items():
                if not name.startswith("bench:"):
                    continue
                _, region_level, field = name.split(":", 2)
                region, level = region_level.split("|", 1)
                row = current.get((region, level))
                if row is None or field not in ("floor", "target",
                                                "stretch"):
                    continue
                try:
                    row[field] = float(values[0])
                except ValueError:
                    raise ValueError(f"Benchmark value for {region} "
                                     f"{level} {field} is not a number.")
            for row in current.values():
                self.store.set_salary_benchmark(
                    row["region"], row["level"], row["currency"],
                    row["period"], row["floor"], row["target"],
                    row["stretch"])
            return "/settings?ok=Salary+benchmark+saved."
        if path == "/settings/text-fallback":
            allowed = form.get("allow_text_fallback", [""])[0] == "1"
            self.store.set_allow_text_fallback(allowed)
            self.store.add_event(
                "allow_text_fallback_setting",
                "labelled text fallback consent turned "
                + ("ON by the user in Settings" if allowed
                   else "OFF by the user in Settings"))
            state = "ON" if allowed else "OFF"
            return f"/settings?ok=Text+fallback+consent+{state}."
        if path == "/settings/master-file":
            upload = form.get("_master_file") or {}
            filename = upload.get("filename") or ""
            data = upload.get("data") or b""
            if not filename or not data:
                raise ValueError(
                    "Choose a PDF or DOCX master file first.")
            module = _master_file_module()
            if module is None:
                raise ValueError("Master file module unavailable.")
            try:
                meta = module.inspect_master_file(data, filename)
            except ValueError as exc:
                raise ValueError(str(exc))
            self.store.set_master_file(meta, data)
            if meta["text"].strip() \
                    and meta["text_extraction"] != "thin":
                self.store.set_setting("master_resume", meta["text"])
            self.store.add_event(
                "master_file_stored",
                f"{filename}: {meta['format']} master stored in "
                f"Settings, {meta['size_bytes']} bytes, sha256 "
                f"{meta['sha256'][:12]}")
            return ("/settings?ok=Master+"
                    f"{meta['format'].upper()}+file+stored.")
        raise ValueError("Unknown action.")


def _parse_multipart(raw: bytes, content_type: str) -> dict:
    """Minimal multipart/form-data parse for the master upload.

    Text fields land as {name: [value]} like parse_qs; the file
    field lands as {"_master_file": {"filename", "data"}}. Stdlib
    only; the upload is one small CV file on a local board."""
    boundary = ""
    for part in content_type.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            boundary = part[len("boundary="):].strip('"')
    form = {}
    if not boundary:
        return form
    marker = ("--" + boundary).encode()
    for chunk in raw.split(marker):
        if not chunk or chunk in (b"--", b"--\r\n", b"\r\n"):
            continue
        # Remove exactly the delimiter CRLF each side; file bytes
        # themselves are never trimmed.
        if chunk.startswith(b"\r\n"):
            chunk = chunk[2:]
        if chunk.endswith(b"--"):
            chunk = chunk[:-2]
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        head, sep, body = chunk.partition(b"\r\n\r\n")
        if not sep:
            continue
        disposition = head.decode("utf-8", "replace")
        name_match = __import__("re").search(
            r'name="([^"]+)"', disposition)
        if not name_match:
            continue
        name = name_match.group(1)
        file_match = __import__("re").search(
            r'filename="([^"]*)"', disposition)
        if file_match is not None:
            form["_master_file"] = {
                "filename": file_match.group(1), "data": body}
        else:
            form[name] = [body.decode("utf-8", "replace")]
    return form


def _disposition(filename):
    """Safe attachment header: ASCII fallback + RFC 5987 UTF-8 name."""
    import re as _re
    from urllib.parse import quote as _quote
    name = str(filename or "download").replace("\\", "/").split("/")[-1]
    name = _re.sub(r'[<>:"/|?*\x00-\x1f]', "_", name).strip(" .")[:180]
    if not name or name.split(".")[0].upper() in (
            "CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))):
        name = "download-" + (name or "file")
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "_")
    return (f'attachment; filename="{ascii_name}"; '
            f"filename*=UTF-8''{_quote(name)}")


def _content_length(headers, cap=10_000_000):
    """Clamped Content-Length: malformed/negative must not hang a thread."""
    try:
        return max(0, min(cap, int(headers.get("Content-Length") or 0)))
    except (TypeError, ValueError):
        return 0


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        new_session = None
        pref_cookie = None

        def log_message(self, *args):
            pass

        def send_body(self, body, content_type="text/html; charset=utf-8",
                      status=200, extra=None):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            if self.new_session:
                self.send_header(
                    "Set-Cookie",
                    f"jaw_session={self.new_session}; HttpOnly; "
                    "SameSite=Strict; Path=/")
            if getattr(self, "pref_cookie", None):
                self.send_header("Set-Cookie", self.pref_cookie)
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def redirect(self, target):
            self.send_response(303)
            self.send_header("Location", target)
            if self.new_session:
                self.send_header(
                    "Set-Cookie",
                    f"jaw_session={self.new_session}; HttpOnly; "
                    "SameSite=Strict; Path=/")
            if getattr(self, "pref_cookie", None):
                self.send_header("Set-Cookie", self.pref_cookie)
            self.end_headers()

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path == "/health":
                    return self.send_body(
                        json.dumps({"ok": True}),
                        "application/json")
                if path in ("/", ""):
                    return self.redirect("/review")
                if path == "/review":
                    return self.send_body(app.review(self))
                if path == "/pipeline":
                    return self.send_body(app.pipeline(self))
                if path == "/profile":
                    return self.send_body(app.profile(self))
                if path == "/artifacts":
                    return self.send_body(app.artifacts(self))
                if path == "/instrument":
                    return self.send_body(app.instrument(self))
                if path == "/api/instrument.json":
                    data = app.instrument_data()
                    data.pop("snapshot", None)
                    return self.send_body(
                        json.dumps(data, indent=2, default=str),
                        "application/json")
                if path == "/events":
                    return self.send_events()
                if path == "/providers":
                    return self.send_body(app.providers(self))
                if path == "/referrals":
                    return self.send_body(app.referrals(self))
                if path == "/tracker":
                    return self.send_body(app.tracker(self))
                if path == "/settings":
                    return self.send_body(app.settings(self))
                parts_dl = [p for p in path.split("/") if p]
                if len(parts_dl) == 3 and parts_dl[0] == "settings" \
                        and parts_dl[1] == "master-file" \
                        and parts_dl[2] in ("pdf", "docx"):
                    stored = app.store.get_master_file(
                        parts_dl[2], include_content=True) \
                        if hasattr(app.store, "get_master_file") \
                        else None
                    if not stored:
                        return self.send_body(
                            "No master file held.", status=404)
                    data = stored.pop("data")
                    ctype = ("application/pdf" if parts_dl[2] == "pdf"
                             else "application/vnd.openxmlformats-"
                                  "officedocument.wordprocessingml."
                                  "document")
                    return self.send_body(
                        data, ctype,
                        extra={"Content-Disposition": _disposition(
                               stored.get("filename")
                               or f"master.{parts_dl[2]}")})
                if len(parts_dl) == 3 and parts_dl[0] == "packets" \
                        and parts_dl[2] == "cv-file":
                    stored = app.store.get_packet_file(
                        int(parts_dl[1]), include_content=True) \
                        if hasattr(app.store, "get_packet_file") \
                        else None
                    if not stored or not stored.get("data"):
                        return self.send_body(
                            "No packet CV file held.", status=404)
                    data = stored.pop("data")
                    ctype = {
                        "pdf": "application/pdf",
                        "docx": "application/vnd.openxmlformats-"
                                "officedocument.wordprocessingml."
                                "document",
                    }.get(stored.get("format"),
                          "text/plain; charset=utf-8")
                    return self.send_body(
                        data, ctype,
                        extra={"Content-Disposition": _disposition(
                               stored.get("filename") or "Resume.pdf")})
                if path == "/tracker/export.csv":
                    out = io.StringIO()
                    writer = csv.DictWriter(out, fieldnames=TRACKER_FIELDS)
                    writer.writeheader()
                    writer.writerows(app.tracker_rows())
                    return self.send_body(
                        out.getvalue(), "text/csv; charset=utf-8",
                        extra={"Content-Disposition":
                               "attachment; filename=tracker.csv"})
                if path == "/evidence/manifest.json":
                    manifest = app.store.evidence_manifest() \
                        if hasattr(app.store, "evidence_manifest") \
                        else {"count": 0, "entries": []}
                    return self.send_body(
                        json.dumps(manifest, indent=2),
                        "application/json",
                        extra={"Content-Disposition":
                               "attachment; filename="
                               "evidence-manifest.json"})
                parts = [p for p in path.split("/") if p]
                if len(parts) == 3 and parts[0] == "tracker" and \
                        parts[2] == "evidence.json":
                    record = app.store.get_submission_evidence(
                        int(parts[1])) if hasattr(
                            app.store, "get_submission_evidence") \
                        else None
                    if record is None:
                        return self.send_body(
                            json.dumps({"evidence": None,
                                        "note": "none held"}, indent=2),
                            "application/json", status=404)
                    return self.send_body(
                        json.dumps(record, indent=2),
                        "application/json",
                        extra={"Content-Disposition":
                               "attachment; filename=evidence-"
                               f"{parts[1]}.json"})
                if path == "/tracker/export.json":
                    return self.send_body(
                        json.dumps(app.tracker_rows(), indent=2),
                        "application/json",
                        extra={"Content-Disposition":
                               "attachment; filename=tracker.json"})
                return self.send_body("Not found.", status=404)
            except Exception as exc:  # keep the board up, say what broke
                return self.send_body(f"Something broke: {esc(exc)}",
                                      status=500)

        def send_events(self):
            """Authenticated SSE live updates. Fails closed: the
            stream needs the unlocked session, because it names
            roles and companies as they move."""
            import time as _time
            sess = app.session(self)
            verdict = _instrument.sse_authorized(
                bool(sess.get("unlocked")), bool(app.user_token)) \
                if _instrument is not None else {
                    "ok": False, "reason": "Instrument unavailable."}
            if not verdict["ok"]:
                return self.send_body(
                    json.dumps({"ok": False,
                                "reason": verdict["reason"]}),
                    "application/json", status=401)
            query = parse_qs(urlparse(self.path).query)
            once = query.get("once", [""])[0] == "1"
            self.send_response(200)
            self.send_header("Content-Type",
                             "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Accel-Buffering", "no")
            if self.new_session:
                self.send_header(
                    "Set-Cookie",
                    f"jaw_session={self.new_session}; HttpOnly; "
                    "SameSite=Strict; Path=/")
            self.end_headers()
            try:
                last_id = None
                deadline = _time.time() + 300
                while True:
                    snap = app.sse_snapshot()
                    if snap["last_transition_id"] != last_id:
                        last_id = snap["last_transition_id"]
                        frame = _instrument.sse_frame(
                            "snapshot", snap, event_id=last_id)
                        self.wfile.write(frame.encode())
                        self.wfile.flush()
                    if once:
                        self.wfile.write(
                            _instrument.sse_heartbeat().encode())
                        self.wfile.flush()
                        return
                    if _time.time() > deadline:
                        return
                    _time.sleep(2)
                    self.wfile.write(
                        _instrument.sse_heartbeat().encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return

        def do_POST(self):
            path = urlparse(self.path).path
            length = _content_length(self.headers)
            raw = self.rfile.read(length)
            ctype = self.headers.get("Content-Type", "")
            if ctype.startswith("multipart/form-data"):
                form = _parse_multipart(raw, ctype)
            else:
                form = parse_qs(raw.decode("utf-8", "replace"))
            try:
                target = app.handle_post(self, path, form)
            except (ValueError, PermissionError) as exc:
                from urllib.parse import quote_plus
                back = self.headers.get("Referer", "/review")
                base = urlparse(back).path or "/review"
                return self.redirect(f"{base}?err={quote_plus(str(exc))}")
            return self.redirect(target)

    return Handler


LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


def bind_verdict(host, env=None):
    """Row 81 token matrix, bind side.

    Reading pages needs no token, so the board must stay on
    loopback unless the user opts in twice: JAW_UI_ALLOW_REMOTE=1
    and a user token set. A remote bind with no token would serve
    the tracker to the network with changes refused but reads
    open, so it refuses to start instead.
    """
    env = os.environ if env is None else env
    if host in LOOPBACK_HOSTS:
        return {"allowed": True, "reason": "loopback bind"}
    if env.get("JAW_UI_ALLOW_REMOTE") != "1":
        return {"allowed": False,
                "reason": f"refusing non-loopback host {host} "
                          "without JAW_UI_ALLOW_REMOTE=1"}
    if not env.get("JAW_USER_TOKEN"):
        return {"allowed": False,
                "reason": "refusing remote bind with no "
                          "JAW_USER_TOKEN set"}
    return {"allowed": True,
            "reason": "remote bind by explicit opt-in with token"}


def main():
    port = int(os.environ.get("JAW_UI_PORT", "8766"))
    host = os.environ.get("JAW_UI_HOST", "127.0.0.1")
    verdict = bind_verdict(host)
    if not verdict["allowed"]:
        print(verdict["reason"])
        return 2
    store = Store(os.environ.get("JAW_DB_PATH") or None)
    store.seed_defaults()
    app = App(store, os.environ.get("JAW_USER_TOKEN", ""))
    server = ThreadingHTTPServer((host, port), make_handler(app))
    print(f"Just Hire Me UI at http://{host}:{port} "
          f"(database: {store.path})")
    if not app.user_token:
        print("JAW_USER_TOKEN is not set: pages are read-only and every "
              "change will be refused.")
    server.serve_forever()


if __name__ == "__main__":
    raise SystemExit(main())
