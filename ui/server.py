#!/usr/bin/env python3
"""Just Hire Me local web UI.

Local-first screens for the agentic workflow: Review, Pipeline,
Referrals, Tracker, Settings. Python standard library only, so the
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
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "state"))
from jaw_state import Store  # noqa: E402

RING_LABELS = {
    "ring1": "Ring 1 — posted in the last 24 hours",
    "ring2": "Ring 2 — posted 1 to 7 days ago",
    "ring3": "Manual browse — posted 8 to 30 days ago",
    "unknown": "Manual browse — posting date unknown",
    "stale": "Stale — over 30 days old",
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
TRACKER_FIELDS = [
    "id", "company", "title", "location", "work_mode", "industry",
    "role_family", "source", "ring", "fit_score", "stage",
    "eligibility", "date_posted", "applied_at", "application_method",
    "salary_answer", "salary_answer_currency", "salary_answer_source",
    "follow_up_date", "notes", "confirmation_text",
]
EDITABLE_TRACKER = ["location", "work_mode", "industry", "role_family",
                    "follow_up_date", "notes"]

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#17202a;--muted:#5b6b7a;--line:#dde3e8;
--accent:#14532d;--accent2:#166534;--warn:#92400e;--bad:#991b1b;--chip:#eef2f5}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif;
background:var(--bg);color:var(--ink)}
header{background:var(--card);border-bottom:1px solid var(--line);padding:10px 16px;
display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
header h1{font-size:18px;margin:0}header .sub{color:var(--muted);font-size:13px}
nav{display:flex;flex-wrap:wrap;gap:6px;margin-left:auto}
nav a{padding:6px 12px;border-radius:999px;text-decoration:none;color:var(--ink);
border:1px solid var(--line);background:var(--card);font-size:14px}
nav a.on{background:var(--accent);color:#fff;border-color:var(--accent)}
main{max-width:1080px;margin:0 auto;padding:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:14px 16px;margin:0 0 12px}
.card h3{margin:0 0 4px;font-size:16px}.meta{color:var(--muted);font-size:13px}
.chip{display:inline-block;background:var(--chip);border-radius:999px;
padding:1px 9px;font-size:12px;margin:2px 4px 2px 0}
.chip.good{background:#dcfce7}.chip.warn{background:#fef3c7}.chip.bad{background:#fee2e2}
button{background:var(--accent2);color:#fff;border:0;border-radius:8px;
padding:7px 14px;font-size:14px;cursor:pointer}
button.ghost{background:var(--card);color:var(--ink);border:1px solid var(--line)}
button.danger{background:var(--bad)}
form.inline{display:inline-block;margin:4px 6px 0 0}
input,select,textarea{font:inherit;padding:7px 9px;border:1px solid var(--line);
border-radius:8px;max-width:100%}textarea{width:100%}
label{display:block;font-size:13px;color:var(--muted);margin:10px 0 3px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;
vertical-align:top;word-break:break-word}
.scroll{overflow-x:auto}
.notice{border-radius:10px;padding:10px 14px;margin:0 0 12px;font-size:14px}
.notice.ok{background:#dcfce7}.notice.err{background:#fee2e2}
.counts{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 14px}
.count{background:var(--card);border:1px solid var(--line);border-radius:10px;
padding:8px 14px}.count b{font-size:20px;display:block}
details{margin-top:8px}summary{cursor:pointer;color:var(--accent2);font-size:14px}
pre{white-space:pre-wrap;word-break:break-word;background:var(--chip);
border-radius:8px;padding:10px;font-size:13px}
h2{font-size:17px;margin:22px 0 10px}h2:first-child{margin-top:0}
@media(max-width:640px){main{padding:10px}nav{margin-left:0}button{padding:8px 12px}}
"""


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def stage(job):
    """Logical stage: workflow_stage when set, else store status."""
    value = str(job.get("workflow_stage") or "")
    if value in ("awaiting_approval", "manual_browse", "approved",
                 "ready_to_submit", "submitting", "blocked", "failed",
                 "skipped", "filtered", "applied"):
        return value
    status = str(job.get("status") or "pending")
    if status == "pending":
        return "manual_browse" if job.get("ring") in ("ring3", "unknown") \
            else "awaiting_approval"
    return status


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

    # -- page shell ---------------------------------------------------
    def page(self, handler, title, body, active=""):
        sess = self.session(handler)
        tabs = [("review", "Review"), ("pipeline", "Pipeline"),
                ("referrals", "Referrals"), ("tracker", "Tracker"),
                ("settings", "Settings")]
        nav = "".join(
            f'<a href="/{key}" class="{"on" if key == active else ""}">'
            f"{label}</a>" for key, label in tabs)
        if sess["unlocked"]:
            auth = ('<span class="chip good">Unlocked</span>'
                    f'<form class="inline" method="post" action="/lock">'
                    f'<input type="hidden" name="csrf" value="{sess["csrf"]}">'
                    f'<button class="ghost">Lock</button></form>')
        else:
            auth = (f'<form class="inline" method="post" action="/unlock">'
                    f'<input type="hidden" name="csrf" value="{sess["csrf"]}">'
                    f'<input type="password" name="token" '
                    f'placeholder="User token" autocomplete="current-password"> '
                    f'<button>Unlock</button></form>')
        query = parse_qs(urlparse(handler.path).query)
        notice = ""
        if query.get("ok"):
            notice = f'<div class="notice ok">{esc(query["ok"][0])}</div>'
        if query.get("err"):
            notice = f'<div class="notice err">{esc(query["err"][0])}</div>'
        return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, "
                "initial-scale=1\">"
                f"<title>{esc(title)} — Just Hire Me</title>"
                f"<style>{CSS}</style></head><body>"
                f"<header><h1>Just Hire Me</h1>"
                f"<span class=\"sub\">Agentic Workflow — your board</span>"
                f"{auth}<nav>{nav}</nav></header>"
                f"<main>{notice}{body}</main></body></html>")

    def csrf(self, handler):
        return self.session(handler)["csrf"]

    def form(self, handler, action, label, cls="", extra=""):
        return (f'<form class="inline" method="post" action="{action}">'
                f'<input type="hidden" name="csrf" value="{self.csrf(handler)}">'
                f'{extra}<button class="{cls}">{esc(label)}</button></form>')

    # -- Review -------------------------------------------------------
    def job_card(self, handler, job, actions=True):
        chips = []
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
        if job.get("funded_badge"):
            chips.append('<span class="chip good">Recently funded</span>')
        if job.get("whitelist_match"):
            chips.append(f'<span class="chip good">Whitelisted: '
                         f'{esc(job["whitelist_match"])}</span>')
        if job.get("blacklist_match"):
            chips.append(f'<span class="chip bad">Blacklisted: '
                         f'{esc(job["blacklist_match"])}</span>')
        meta = " · ".join(str(x) for x in (
            job.get("company"), job.get("location"), job.get("work_mode"),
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
        return (f'<div class="card"><h3>{esc(job.get("title"))}</h3>'
                f'<div class="meta">{esc(meta)}{apply_link}</div>'
                f'<div>{"".join(chips)}</div>{reason}{buttons}</div>')

    def review(self, handler):
        jobs = [j for j in self.store.list_jobs()
                if stage(j) in ("awaiting_approval", "manual_browse")]
        queue = [j for j in jobs if stage(j) == "awaiting_approval"]
        body = ["<h2>Review — roles waiting for your decision</h2>"]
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
            body.append(f"<h2>{esc(RING_LABELS[ring])} ({len(group)})</h2>")
            body += [self.job_card(handler, j) for j in group]
        return self.page(handler, "Review", "".join(body), "review")

    # -- Pipeline -----------------------------------------------------
    def pipeline(self, handler):
        jobs = self.store.list_jobs()
        packets = self.store.list_packets()
        by_job = {}
        for packet in packets:
            by_job.setdefault(packet["job_id"], []).append(packet)
        buckets = {"awaiting_tailoring": [], "ready": [],
                   "checklist_blocked": [], "needs_handoff": [],
                   "applied": []}
        for job in jobs:
            st = stage(job)
            job_packets = by_job.get(job["id"], [])
            latest = job_packets[-1] if job_packets else None
            checklist = self.store.latest_checklist(latest["id"]) \
                if latest else None
            if st == "applied":
                buckets["applied"].append(job)
            elif st in ("blocked", "failed") or job.get("blocked_reason"):
                buckets["needs_handoff"].append(job)
            elif checklist and not checklist["all_passed"]:
                buckets["checklist_blocked"].append(job)
            elif st in ("ready_to_submit", "submitting") or latest:
                buckets["ready"].append(job)
            elif st == "approved":
                buckets["awaiting_tailoring"].append(job)
        labels = {"awaiting_tailoring": "Awaiting tailoring",
                  "ready": "Ready", "checklist_blocked": "Checklist blocked",
                  "needs_handoff": "Needs your hand", "applied": "Applied"}
        counts = "".join(
            f'<div class="count"><b>{len(buckets[k])}</b>{labels[k]}</div>'
            for k in labels)
        body = [f"<h2>Pipeline</h2><div class=\"counts\">{counts}</div>"]
        for key, label in labels.items():
            if not buckets[key]:
                continue
            body.append(f"<h2>{label} ({len(buckets[key])})</h2>")
            for job in buckets[key]:
                body.append(self.pipeline_card(handler, job,
                                               by_job.get(job["id"], [])))
        return self.page(handler, "Pipeline", "".join(body), "pipeline")

    def pipeline_card(self, handler, job, packets):
        parts = [self.job_card(handler, job, actions=False)[:-6]]  # strip </div>
        if job.get("blocked_reason"):
            parts.append(f'<div class="meta">Blocked: '
                         f'{esc(job["blocked_reason"])}</div>')
        if job.get("confirmation_text"):
            parts.append(f'<div class="meta">Proof: '
                         f'{esc(job["confirmation_text"])}</div>')
        if job.get("salary_answer") is not None:
            parts.append(
                f'<div class="meta">Salary answer: '
                f'{esc(job["salary_answer"])} '
                f'{esc(job.get("salary_answer_currency"))} — '
                f'{esc(job.get("salary_answer_source"))}</div>')
        for packet in packets:
            parts.append(self.packet_card(handler, packet))
        parts.append("</div>")
        return "".join(parts)

    def packet_card(self, handler, packet):
        removed = packet.get("diff_removed") or []
        proof = ("Removed from master: nothing" if not removed
                 else f"Removed from master: {', '.join(map(str, removed))} "
                      f"— this breaks the add-only rule")
        evidence = packet.get("requirement_evidence_map") or {}
        rows = ""
        if isinstance(evidence, dict):
            for req, found in evidence.items():
                rows += (f"<tr><td>{esc(req)}</td><td>{esc(found)}</td></tr>")
        checklist = self.store.latest_checklist(packet["id"])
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
            f'<details><summary>Packet #{packet["id"]} — '
            f'{esc(packet.get("status"))}, ATS {esc(packet.get("ats_score"))}'
            f'</summary>'
            f'<div class="meta">{esc(proof)}</div>'
            f'<div class="meta">Keywords matched: '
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

    # -- Referrals ----------------------------------------------------
    def referrals(self, handler):
        rows = self.store.list_referrals()
        body = ["<h2>Referrals</h2>",
                '<div class="card"><div class="meta">Your agent drafts. '
                'You approve and send every message yourself. Nothing '
                'sends from here.</div></div>']
        if not rows:
            body.append('<div class="card">No referrals yet.</div>')
        for ref in rows:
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
                f'<select name="status">'
                + "".join(f'<option {"selected" if ref.get("status") == s else ""}>'
                          f'{s}</option>'
                          for s in ("draft", "asked", "replied",
                                    "referred", "declined", "closed"))
                + '</select> <button class="ghost">Save status</button></form>')
            body.append(f'<div class="card"><h3>{esc(ref.get("person_name"))}'
                        f'</h3><div class="meta">{esc(meta)}</div>{draft}'
                        f'{status_form}</div>')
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
    def tracker_rows(self):
        rows = []
        for job in self.store.list_jobs():
            row = {f: job.get(f) for f in TRACKER_FIELDS}
            row["stage"] = stage(job)
            rows.append(row)
        return rows

    def tracker(self, handler):
        rows = self.tracker_rows()
        body = ["<h2>Tracker</h2>",
                '<div class="card"><a href="/tracker/export.csv">'
                'Download CSV</a> · <a href="/tracker/export.json">'
                'Download JSON</a></div>']
        if not rows:
            body.append('<div class="card">No roles tracked yet.</div>')
        for row in rows:
            cells = "".join(f"<td>{esc(row[f])}</td>" for f in
                            ("company", "title", "ring", "fit_score",
                             "stage", "eligibility", "applied_at",
                             "follow_up_date"))
            fields = "".join(
                f'<label>{f.replace("_", " ").title()}</label>'
                f'<input name="{f}" value="{esc(row.get(f))}">'
                for f in EDITABLE_TRACKER)
            body.append(
                f'<div class="card"><div class="scroll"><table><tr>'
                f'<th>Company</th><th>Title</th><th>Ring</th><th>Fit</th>'
                f'<th>Stage</th><th>Eligibility</th><th>Applied</th>'
                f'<th>Follow up</th></tr><tr>{cells}</tr></table></div>'
                f'<details><summary>Edit fields</summary>'
                f'<form method="post" action="/tracker/{row["id"]}">'
                f'<input type="hidden" name="csrf" '
                f'value="{self.csrf(handler)}">{fields}<br>'
                f'<button>Save</button></form></details></div>')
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
<label>Master resume (tailoring only ever adds to this; nothing is removed)</label>
<textarea name="master_resume" rows="12">{esc(store.get_setting('master_resume', ''))}</textarea>
<br><button>Save profile</button></form></div>

<div class="card"><h3>Keyword lists</h3>
<div class="meta">One keyword per line. Whitelisted titles always reach
Review. Blacklist wins over whitelist. Saving re-checks the board;
roles you skipped stay skipped.</div>
<form method="post" action="/settings/lists">
<input type="hidden" name="csrf" value="{csrf}">
<label>Whitelist (seeded with one example title — replace with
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
Auto — packets approve themselves after I approve the role</option>
</select>
<label>Hunt times (comma separated, 24h)</label>
<input name="hunt_times" value="{esc(store.get_setting('hunt_times', '06:00, 09:00, 12:00, 15:00, 18:00'))}">
<label>Timezone</label>
<input name="timezone" value="{esc(store.get_setting('timezone', ''))}"
 placeholder="e.g. Africa/Lagos">
<br><button>Save</button></form></div>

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
"""
        return self.page(handler, "Settings", body, "settings")

    # -- actions ------------------------------------------------------
    def approve_job(self, job):
        if job.get("blacklist_match"):
            raise ValueError("Blacklisted roles never approve. Remove the "
                             "blacklist keyword first.")
        self.store.set_job_status(job["id"], "approved", decided_by="user")
        self.store.update_job(job["id"], workflow_stage="approved")
        self.store.add_event("user_approved", f"User approved job "
                             f"{job['id']}.", job_id=job["id"])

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
            supplied = form.get("token", [""])[0]
            if not hmac.compare_digest(supplied, self.user_token):
                self.store.add_event("ui_unlock_refused",
                                     "Wrong user token at the UI.")
                raise ValueError("That token does not match. Still locked.")
            sess["unlocked"] = True
            return "/review?ok=Unlocked.+You+can+approve+and+save+now."
        error = self.require_user(handler, form)
        if error:
            self.store.add_event("ui_change_refused", error)
            raise PermissionError(error)
        if path == "/lock":
            sess["unlocked"] = False
            return "/review?ok=Locked."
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
                self.store.set_packet_status(packet["id"], "approved",
                                             decided_by="user")
                self.store.update_job(packet["job_id"],
                                      workflow_stage="ready_to_submit")
                return "/pipeline?ok=Packet+approved.+Nothing+sent+yet."
            if parts[2] == "reject":
                self.store.set_packet_status(packet["id"], "rejected",
                                             decided_by="user")
                return "/pipeline?ok=Packet+rejected."
        if path == "/referrals":
            self.store.add_referral({
                "person_name": form.get("person_name", [""])[0],
                "company": form.get("company", [""])[0],
                "role": form.get("role", [""])[0],
                "draft_message": form.get("draft_message", [""])[0],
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
            self.store.update_job(int(parts[1]), **fields)
            return "/tracker?ok=Tracker+row+saved."
        if path == "/settings/profile":
            profile = self.store.get_setting("profile", {}) or {}
            for key in ("name", "email", "phone"):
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
        if path == "/settings/answers":
            bank = {}
            for line in form.get("answer_bank", [""])[0].splitlines():
                if "=" in line:
                    key, value = line.split("=", 1)
                    if key.strip():
                        bank[key.strip()] = value.strip()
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
        raise ValueError("Unknown action.")


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        new_session = None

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
            self.end_headers()

        def do_GET(self):
            path = urlparse(self.path).path
            try:
                if path in ("/", ""):
                    return self.redirect("/review")
                if path == "/review":
                    return self.send_body(app.review(self))
                if path == "/pipeline":
                    return self.send_body(app.pipeline(self))
                if path == "/referrals":
                    return self.send_body(app.referrals(self))
                if path == "/tracker":
                    return self.send_body(app.tracker(self))
                if path == "/settings":
                    return self.send_body(app.settings(self))
                if path == "/tracker/export.csv":
                    out = io.StringIO()
                    writer = csv.DictWriter(out, fieldnames=TRACKER_FIELDS)
                    writer.writeheader()
                    writer.writerows(app.tracker_rows())
                    return self.send_body(
                        out.getvalue(), "text/csv; charset=utf-8",
                        extra={"Content-Disposition":
                               "attachment; filename=tracker.csv"})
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

        def do_POST(self):
            path = urlparse(self.path).path
            length = int(self.headers.get("Content-Length") or 0)
            form = parse_qs(self.rfile.read(length).decode("utf-8",
                                                           "replace"))
            try:
                target = app.handle_post(self, path, form)
            except (ValueError, PermissionError) as exc:
                from urllib.parse import quote_plus
                back = self.headers.get("Referer", "/review")
                base = urlparse(back).path or "/review"
                return self.redirect(f"{base}?err={quote_plus(str(exc))}")
            return self.redirect(target)

    return Handler


def main():
    port = int(os.environ.get("JAW_UI_PORT", "8766"))
    host = os.environ.get("JAW_UI_HOST", "127.0.0.1")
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
    main()
