"""Phase 4 instrument surface for the local UI.

Renders beside the current pages, never instead of them: key
numbers with reconciliation, activity per source and agent, the
claims graph with a table fallback, provider routing with the
rules-only banner, the delta digest, follow-ups, the immutable
transition log, and the Ctrl+K command palette with safety classes.
Read-only. The one write is recording a delta digest snapshot, and
that goes through the unlocked-user POST gate in server.py.
"""
import html
import json
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))
try:
    from jaw_platform import instrument
except Exception:  # package missing: page says so plainly
    instrument = None


def esc(value):
    return html.escape("" if value is None else str(value), quote=True)


def _safe(call, default):
    try:
        return call()
    except Exception:
        return default


def instrument_data(store):
    """All instrument views over the current store rows."""
    if instrument is None:
        return {"error": "Instrument module unavailable."}
    jobs = _safe(lambda: store.list_jobs(), [])
    packets = _safe(lambda: store.list_packets(), [])
    evidence = _safe(lambda: store.list_submission_evidence(), [])
    notifications = _safe(lambda: store.list_notifications(), [])
    dispatch = _safe(lambda: store.list_dispatch(), [])
    events = _safe(lambda: store.list_events(limit=200), [])
    scan_runs = _safe(lambda: store.list_scan_runs(limit=200), [])
    transitions = _safe(lambda: store.list_transitions(limit=200), [])
    claims = _safe(lambda: store.list_claims(limit=1000), [])
    edges = _safe(lambda: store.list_claim_edges(), [])
    sources = _safe(lambda: store.list_profile_sources(), [])
    kpis = instrument.compute_kpis(
        jobs, packets=packets, evidence=evidence,
        notifications=notifications, dispatch=dispatch)
    previous = _safe(
        lambda: store.get_cursor("delta_digest_snapshot"), None)
    if isinstance(previous, str):
        try:
            previous = json.loads(previous)
        except ValueError:
            previous = None
    snapshot = instrument.kpi_snapshot(kpis)
    config = _safe(
        lambda: store.get_setting("provider_routing", {}), {}) or {}
    return {
        "kpis": kpis,
        "activity": instrument.activity_stream(
            events=events, scan_runs=scan_runs,
            transitions=transitions, notifications=notifications,
            limit=50),
        "claims_graph": instrument.claims_graph(claims, edges, sources),
        "provider_routing": instrument.provider_routing_view(
            config=config,
            configured={"ollama": bool(os.environ.get("OLLAMA_HOST"))}),
        "delta_digest": instrument.delta_digest(snapshot, previous),
        "snapshot": snapshot,
        "followups": instrument.followup_queue(jobs),
        "transitions": transitions[:50],
        "palette": instrument.command_palette("", jobs=jobs),
    }


def palette_markup(commands):
    """Ctrl+K dialog. Progressive enhancement: without JavaScript
    the Instrument page lists the same commands as plain links."""
    payload = json.dumps(commands).replace("</", "<\\/")
    return (
        '<dialog id="palette" aria-label="Command palette">'
        '<form method="dialog"><button class="ghost" '
        'aria-label="Close command palette">Close</button></form>'
        '<label for="palette-input">Command palette (Ctrl+K). '
        'It navigates and reads; it never executes a change.</label>'
        '<input id="palette-input" type="search" '
        'placeholder="Type to filter commands" autocomplete="off">'
        '<p class="meta" id="palette-status" role="status">'
        'Loading commands...</p>'
        '<ul id="palette-list"></ul></dialog>'
        f'<script>window.JAW_COMMANDS={payload};'
        "document.addEventListener('keydown',function(e){"
        "if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){"
        "e.preventDefault();var d=document.getElementById('palette');"
        "if(d&&!d.open){d.showModal();renderPalette('');"
        "document.getElementById('palette-input').focus();}}});"
        "function renderPalette(q){var list=document.getElementById"
        "('palette-list');var status=document.getElementById"
        "('palette-status');var cmds=(window.JAW_COMMANDS||[])"
        ".filter(function(c){return c.title.toLowerCase()"
        ".indexOf(q.toLowerCase())>=0;});list.innerHTML='';"
        "if(!cmds.length){status.textContent="
        "'No commands match. Nothing was changed.';return;}"
        "status.textContent=cmds.length+' command(s). Forbidden "
        "commands are shown disabled with the reason.';"
        "cmds.forEach(function(c){var li=document.createElement"
        "('li');var b=document.createElement('button');"
        "b.textContent=c.title+' ['+c.safety_class+']';"
        "b.dataset.safetyClass=c.safety_class;"
        "if(!c.enabled){b.disabled=true;b.title=c.reason||'';"
        "var s=document.createElement('span');s.className='meta';"
        "s.textContent=' '+(c.reason||'');li.appendChild(b);"
        "li.appendChild(s);}else{b.addEventListener('click',"
        "function(){window.location.href=c.href;});"
        "li.appendChild(b);}list.appendChild(li);});}"
        "document.addEventListener('DOMContentLoaded',function(){"
        "var input=document.getElementById('palette-input');"
        "if(input){input.addEventListener('input',function(){"
        "renderPalette(input.value);});}});"
        "</script>")


def _tiles(kpis):
    tiles = [
        (kpis["total_jobs"], "Roles on the board"),
        (kpis["pending_approval"], "Awaiting your approval"),
        (kpis["manual_browse"], "Manual browse"),
        (kpis["applied_total"], "Applied"),
        (kpis["responses_total"], "Responses"),
        (f"{round(kpis['response_rate'] * 100)}%", "Response rate"),
        (kpis["packets_ready"], "Packets ready"),
        (kpis["evidence_complete"], "Complete evidence"),
        (kpis["alerts_pending"], "Alerts pending"),
        (kpis["followups_due"], "Follow-ups due"),
    ]
    return ('<div class="counts">' + "".join(
        f'<div class="count"><b>{esc(value)}</b>{esc(label)}</div>'
        for value, label in tiles) + "</div>")


def _table(headers, rows, empty):
    if not rows:
        return f'<div class="card">{esc(empty)}</div>'
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in rows)
    return (f'<div class="scroll" tabindex="0"><table>'
            f"<thead><tr>{head}</tr></thead><tbody>{body}</tbody>"
            "</table></div>")


def render_body(data, csrf=""):
    if data.get("error"):
        return (f'<h2>Instrument</h2><div class="notice err" '
                f'role="alert">{esc(data["error"])}</div>')
    kpis = data["kpis"]
    recon = kpis["reconciliation"]
    parts = [
        "<h2>Instrument</h2>",
        '<p class="meta">Key numbers, live activity, the claims '
        "graph, provider routing and the delta digest. This page "
        "reads; it never approves, submits or spends. Press "
        "Ctrl+K for the command palette.</p>",
        '<p class="meta" id="sse-status" role="status">'
        "Live updates: connecting when unlocked. The stream needs "
        "your unlocked session and stays off otherwise.</p>",
        '<h2 id="kpis">Key numbers</h2>',
        _tiles(kpis),
        '<div class="card"><h3>Reconciliation</h3>'
        f'<p class="meta">Counts reconcile: '
        f'{"yes" if recon["ok"] else "NO, investigate"}. '
        "Status split: " + esc(", ".join(
            f"{k} {v}" for k, v in kpis["by_status"].items()))
        + ". Ring split: " + esc(", ".join(
            f"{k} {v}" for k, v in kpis["by_ring"].items()))
        + ". Source split: " + esc(", ".join(
            f"{k} {v}" for k, v in
            sorted(kpis["by_source"].items()))) + ".</p></div>",
    ]

    activity = data["activity"]
    parts.append('<h2 id="activity">Activity stream</h2>')
    parts.append(
        '<p class="meta">By source: ' + esc(", ".join(
            f"{k} {v}" for k, v in
            sorted(activity["by_source"].items())) or "none yet")
        + ". By agent: " + esc(", ".join(
            f"{k} {v}" for k, v in
            sorted(activity["by_agent"].items())) or "none yet")
        + ".</p>")
    parts.append(_table(
        ["When", "Kind", "Source", "Agent", "What happened"],
        [[esc(e["at"][:19].replace("T", " ")), esc(e["kind"]),
          esc(e["source"]), esc(e["agent"]), esc(e["message"])]
         for e in activity["entries"]],
        "No activity yet. Hunts, decisions and alerts will land "
        "here as they happen."))

    graph = data["claims_graph"]
    parts.append('<h2 id="graph">Claims graph</h2>')
    counts = graph["counts"]
    parts.append(
        f'<p class="meta">{counts["claims"]} claims, '
        f'{counts["edges"]} links, {counts["reviewed"]} reviewed, '
        f'{counts["orphans"]} unlinked.'
        + (f' Showing the first {graph["cap"]} nodes; the table '
           "below lists what is drawn." if graph["truncated"]
           else "") + "</p>")
    if graph["nodes"]:
        by_id = {n["id"]: n for n in graph["nodes"]}
        lines = "".join(
            f'<line x1="{by_id[e["from"]]["x"]}" '
            f'y1="{by_id[e["from"]]["y"]}" '
            f'x2="{by_id[e["to"]]["x"]}" '
            f'y2="{by_id[e["to"]]["y"]}" '
            'stroke="currentColor" stroke-width="0.4" '
            'opacity="0.5"/>'
            for e in graph["edges"]
            if e["from"] in by_id and e["to"] in by_id)
        dots = "".join(
            f'<circle cx="{n["x"]}" cy="{n["y"]}" r="2.2" '
            f'fill="{"#166534" if n["reviewed"] else "#92400e"}">'
            f'<title>{esc(n["text"])}</title></circle>'
            for n in graph["nodes"])
        parts.append(
            '<div class="card"><svg viewBox="0 0 100 100" '
            'width="320" height="320" role="img" '
            'aria-label="Claims graph. Green claims are reviewed, '
            'amber claims are not reviewed yet. The table below '
            f'carries the same data.">{lines}{dots}</svg></div>')
        parts.append(_table(
            ["Claim", "Kind", "Source", "Reviewed", "Links"],
            [[esc(n["text"]), esc(n["kind"]), esc(n["source"]),
              "yes" if n["reviewed"] else "not yet",
              esc(n["degree"])] for n in graph["nodes"]],
            "No claims yet."))
    else:
        parts.append(
            '<div class="card">No claims yet. Ingest a profile '
            "source on the Profile tab and the graph draws "
            "itself.</div>")

    routing = data["provider_routing"]
    parts.append('<h2 id="routing">Provider routing</h2>')
    parts.append(
        f'<div class="notice ok" role="status">'
        f'{esc(routing["banner"])}</div>')
    parts.append(_table(
        ["Step", "Configured provider", "Model", "Runs on",
         "Note"],
        [[esc(s["step"]), esc(s["provider"]),
          esc(s["model"] or "none"), esc(s["effective_provider"]),
          esc(s["note"] or "allowlisted")]
         for s in routing["steps"]],
        "No routing steps."))
    parts.append(
        '<p class="meta">Allowlist: '
        + esc(", ".join(routing["allowlist"]))
        + ". Secrets are never rendered on this page or in any "
        "instrument output.</p>")

    parts.append('<h2 id="digest">Delta digest</h2>')
    parts.append(
        f'<div class="card"><pre>{esc(data["delta_digest"]["text"])}'
        "</pre>"
        f'<form class="inline" method="post" '
        f'action="/instrument/digest-snapshot">'
        f'<input type="hidden" name="csrf" value="{esc(csrf)}">'
        "<button>Record snapshot for the next delta</button>"
        "</form>"
        '<p class="meta">Recording needs your unlocked session. '
        "Reading this page changes nothing.</p></div>")

    followups = data["followups"]
    parts.append('<h2 id="followups">Follow-ups</h2>')
    rows = [[esc(r["title"]), esc(r["company"]),
             esc(r["follow_up_date"]), "due now"]
            for r in followups["due"]]
    rows += [[esc(r["title"]), esc(r["company"]),
              esc(r["follow_up_date"]), "upcoming"]
             for r in followups["upcoming"]]
    rows += [[esc(r["title"]), esc(r["company"]),
              esc(r["suggested_date"] or "set a date"),
              "missing date, suggested"]
             for r in followups["missing_date"]]
    parts.append(_table(
        ["Role", "Company", "Date", "State"], rows,
        "No follow-ups due, upcoming or missing a date."))

    parts.append("<h2>Transition log</h2>")
    parts.append(
        '<p class="meta">Immutable: every job, packet and '
        "dispatch status change, recorded once and never "
        "edited.</p>")
    parts.append(_table(
        ["When", "Entity", "From", "To", "Actor", "Reason"],
        [[esc(str(t.get("created_at") or "")[:19].replace("T", " ")),
          esc(f"{t.get('entity')} {t.get('entity_id')}"),
          esc(t.get("from_status") or "new"),
          esc(t.get("to_status")), esc(t.get("actor")),
          esc(t.get("reason"))]
         for t in data["transitions"]],
        "No transitions recorded yet."))

    parts.append('<h2 id="palette-section">Command palette</h2>')
    parts.append(
        '<p class="meta">Ctrl+K anywhere on the board. Safety '
        "classes: navigate and read are safe; user_action only "
        "opens the page where you act unlocked; forbidden "
        "commands are listed disabled with the reason. The "
        "palette never executes a change.</p>")
    items = []
    for command in data["palette"]["commands"]:
        label = (f'{esc(command["title"])} '
                 f'<span class="chip">'
                 f'{esc(command["safety_class"])}</span>')
        if command["enabled"]:
            items.append(
                f'<li data-safety-class="'
                f'{esc(command["safety_class"])}">'
                f'<a href="{esc(command["href"])}">{label}</a></li>')
        else:
            items.append(
                f'<li data-safety-class="forbidden">'
                f'<button disabled aria-disabled="true">'
                f"{label}</button> "
                f'<span class="meta">{esc(command["reason"])}'
                "</span></li>")
    parts.append(
        '<div class="card"><ul aria-label="Command palette">'
        + "".join(items) + "</ul></div>")

    parts.append(
        "<script>(function(){var el=document.getElementById"
        "('sse-status');if(!window.EventSource||!el){return;}"
        "var src=new EventSource('/events');"
        "src.addEventListener('snapshot',function(e){try{var d="
        "JSON.parse(e.data);el.textContent='Live updates: on. '"
        "+d.kpis.total_jobs+' roles, '+d.kpis.applied_total+"
        "' applied, '+d.kpis.pending_approval+' awaiting your "
        "approval.';}catch(err){el.textContent='Live updates: "
        "received an unreadable snapshot.';}});"
        "src.onerror=function(){el.textContent='Live updates: "
        "off. Unlock with your user token to watch the stream.';"
        "src.close();};})();</script>")
    return "".join(parts)
