"""Source health rows for the Sources screen (rows 17 and 79).

The board and the repo UI already show fresh, stale, failed and never
run with a failure count. What was missing is the degraded label: a
source failing again and again must read as degraded, with its
failure count, not as one more failed run. This module turns scan
runs into display rows with that label. It reads recorded runs only
and never guesses a source healthy or dead.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

DEGRADED_AFTER_CONSECUTIVE_FAILURES = 3
STALE_AFTER_HOURS = 26


def _parse(moment):
    if moment is None:
        return None
    if isinstance(moment, datetime):
        return moment if moment.tzinfo else moment.replace(
            tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(
            str(moment).replace("Z", "+00:00"))
    except ValueError:
        return None


def source_health_ui_rows(scan_runs, *, known_sources=(), now=None):
    """One row per source: label, failure count, last run, found count.

    Labels: fresh, stale, failed, degraded, never run. Degraded wins
    over failed and stale when the last three or more recorded runs
    all failed, because that is the state the user must act on.
    """
    now = _parse(now) or datetime.now(timezone.utc)
    by_source = {}
    for run in scan_runs or []:
        source = str(run.get("source") or "unknown")
        moment = _parse(run.get("started_at") or run.get("created_at"))
        if moment is None:
            continue
        by_source.setdefault(source, []).append((moment, run))
    for source in known_sources:
        by_source.setdefault(str(source), [])
    rows = []
    for source in sorted(by_source):
        runs = sorted(by_source[source], key=lambda item: item[0])
        if not runs:
            rows.append({
                "source": source, "label": "never run", "degraded": False,
                "attempts": 0, "failures": 0,
                "consecutive_failures": 0, "last_run": None,
                "found_count": None,
                "note": "No run recorded yet. The next hunt records "
                        "one; this source is not healthy or dead yet.",
            })
            continue
        failures = sum(1 for _, run in runs
                       if str(run.get("status") or "") in
                       ("failed", "error"))
        consecutive = 0
        for _, run in reversed(runs):
            if str(run.get("status") or "") in ("failed", "error"):
                consecutive += 1
            else:
                break
        last_moment, last_run = runs[-1]
        degraded = consecutive >= DEGRADED_AFTER_CONSECUTIVE_FAILURES
        if degraded:
            label = "degraded"
            note = (f"{consecutive} runs failed in a row. Check the "
                    "source before the next hunt relies on it.")
        elif str(last_run.get("status") or "") in ("failed", "error"):
            label, note = "failed", "The last run broke."
        elif now - last_moment > timedelta(hours=STALE_AFTER_HOURS):
            label = "stale"
            note = "No run inside 26 hours. A dead feed shows here."
        else:
            label, note = "fresh", "Ran inside 26 hours."
        rows.append({
            "source": source, "label": label, "degraded": degraded,
            "attempts": len(runs), "failures": failures,
            "consecutive_failures": consecutive,
            "last_run": last_moment.astimezone(
                timezone.utc).isoformat(),
            "found_count": last_run.get("found_count"),
            "note": note,
        })
    return rows


def render_source_health_html(rows):
    """Small escaped HTML table for the repo Sources screen."""
    if not rows:
        return ('<div class="card"><h3>Source health</h3>'
                '<div class="meta">No source has run yet.</div></div>')
    body = []
    for row in rows:
        chip = {"fresh": "good", "degraded": "bad",
                "failed": "warn", "stale": "warn"}.get(
                    row["label"], "warn")
        body.append(
            "<tr><td>{}</td>"
            '<td><span class="chip {}">{}</span></td>'
            "<td>{}</td><td>{}</td><td>{}</td></tr>".format(
                html.escape(str(row["source"])), chip,
                html.escape(str(row["label"])),
                html.escape(str(row["failures"])),
                html.escape(str(row["last_run"] or "never")[:16]),
                html.escape(str(row["note"]))))
    return ('<div class="card"><h3>Source health</h3>'
            '<div class="meta">Degraded means three or more runs '
            'failed in a row. The failure count is shown, never '
            'hidden.</div><table><thead><tr><th>Source</th>'
            '<th>Health</th><th>Failures</th><th>Last run (UTC)</th>'
            '<th>Note</th></tr></thead><tbody>'
            + "".join(body) + "</tbody></table></div>")
