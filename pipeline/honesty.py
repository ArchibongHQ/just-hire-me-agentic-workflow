"""Phase 0 honesty surface: proof before prose (v0.7.0).

Pure functions over plain job, scan-run and event dicts. Nothing
here decides, blocks, approves or sends. Gate codes record why a
role was shown, filtered, parked or discarded, with the evidence
that produced the verdict and one plain fix hint. Counts reconcile
exactly, discarded apart from approved. Source diagnostics name
last attempt, last success, failures, error class and one repair
hint; a source that never ran says never_run, never healthy.
Cadence names each slot, its last and next time, outcome and pause
state. Fresh unknown stays unknown: a fresh alert email is not a
fresh posting.

Standard library only. No network, no secrets, no guessing.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover - zoneinfo is stdlib 3.9+
    ZoneInfo = None

# Hunt, digest and heartbeat slots in the user's local time.
HUNT_TIMES = ("06:00", "09:00", "12:00", "15:00", "18:00")
DIGEST_TIMES = ("07:30", "09:00", "12:00", "15:00", "18:00", "21:00")
PIPELINE_EVERY_MINUTES = 10
SELF_IMPROVE_TIME = "07:13"

REPAIR_HINTS = {
    "http_404": ("Board not found. Check the employer seed token "
                 "is still the real board; never guess a token."),
    "http_403": ("Blocked by the source. Slow down, check the "
                 "agent string, respect the source terms."),
    "http_429_rate_limited": ("Rate limited. Wait for the window "
                              "to reset; do not retry in a loop."),
    "timeout": "Source timed out. Check network, then retry once.",
    "bad_payload": ("Source changed shape. Check the parser "
                    "against a fresh sample payload."),
    "network": "Network error. Check connection and proxy.",
    "no_key": ("No free key set. Add one in Settings or leave "
               "the source off; the free flow carries on."),
    "never_run": ("Never run yet. It runs on its next cadence "
                  "slot, or start a hunt."),
}


def _parse(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(
            tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _first(job, *keys, default=None):
    for key in keys:
        if isinstance(job, dict) and job.get(key) not in (None, ""):
            return job[key]
    return default


def _as_list(value):
    if isinstance(value, list):
        return value
    if value in (None, ""):
        return []
    return [value]


def job_status(job):
    stage = str(_first(job, "workflow_stage", "stage", default="")
                or "")
    status = str(job.get("status") or "")
    if stage and stage != status:
        return stage
    return status or stage


def is_discarded(job):
    return bool(job.get("discard_reason")
                or job.get("discarded_at")
                or job_status(job) == "discarded")


def gate_reason_codes(job, threshold=None):
    """Stable reason codes for one job dict. Record-only."""
    codes = []
    status = job_status(job)
    ring = str(job.get("ring") or "unknown")
    eligibility = str(job.get("eligibility") or "unclear")
    evidence = job.get("eligibility_evidence") or {}
    if not isinstance(evidence, dict):
        evidence = {}
    black = _first(job, "blacklist_match", "blacklist_keyword")
    white = _first(job, "whitelist_match", "whitelist_keyword")
    fit = job.get("fit_score")
    try:
        fit = float(fit) if fit is not None else None
    except (TypeError, ValueError):
        fit = None
    if is_discarded(job):
        codes.append("discarded_handoff")
    if black:
        codes.append("blacklist_keyword")
    if eligibility == "country_restricted" or evidence.get(
            "restricted_evidence"):
        codes.append("country_restricted")
    yc_exception = job.get("yc_no_date_exception")
    if isinstance(yc_exception, dict) and \
            yc_exception.get("applied") is True and ring == "unknown":
        # Named exception, tracked as evidence: the missing date did
        # not hold this role. It is not a manual-browse ring.
        codes.append("yc_no_date_exception")
    elif ring in ("ring3", "unknown", "stale"):
        codes.append("manual_browse_ring")
    if ring == "unknown":
        codes.append("posting_date_unknown")
    if white:
        codes.append("whitelist_match")
    if threshold is not None and fit is not None:
        if fit < float(threshold):
            codes.append("below_fit_bar")
        else:
            codes.append("at_or_above_fit_bar")
    if eligibility == "unclear":
        codes.append("eligibility_unclear_no_restriction_evidence")
    elif eligibility:
        codes.append(f"eligibility_{eligibility}")
    if status == "filtered" and not codes:
        codes.append("filtered")
    if status in ("awaiting_approval", "pending", "approved",
                  "applied", "ready_to_submit") and not codes:
        codes.append("shown_for_review")
    return codes


def gate_verdict(job):
    status = job_status(job)
    if is_discarded(job):
        return "discarded"
    if status == "filtered":
        return "filtered"
    if status == "manual_browse":
        return "manual_browse"
    if status == "skipped":
        return "skipped"
    if status == "applied":
        return "applied"
    return "shown"


_FIX_HINTS = {
    "discarded": ("Discarded with its reason kept. It never "
                  "resubmits. A fresh posting of the same role "
                  "can enter as a new role."),
    "filtered": ("Check the evidence. If it is wrong, use the "
                 "user override to move it to review; override "
                 "never approves."),
    "manual_browse": ("Older or unknown-date ring. Move it up by "
                      "hand if you want it; it never auto-queues."),
    "skipped": "You skipped it. Move it back to pending to revive.",
    "applied": "Already applied. Evidence sits on the tracker row.",
    "shown": "Shown for review. Approve, skip, or let the preset decide.",
}


def signal_strip(job, threshold=None, now=None):
    """Fit / Gate / Fresh strip with a plain text fallback.

    fresh_days counts from the posting date only. A discovery or
    alert date never makes a posting fresh (P0 zip regression,
    rejected on adoption).
    """
    fit = job.get("fit_score")
    try:
        fit = float(fit) if fit is not None else None
    except (TypeError, ValueError):
        fit = None
    ring = str(job.get("ring") or "unknown")
    posted = _first(job, "posted_at", "date_posted", "posting_date")
    if ring == "ring1":
        fresh = "ring1_under_24h"
    elif ring == "ring2":
        fresh = "ring2_1_to_7_days"
    elif ring == "ring3":
        fresh = "ring3_8_to_30_days"
    elif ring == "stale":
        fresh = "stale_over_30_days"
    else:
        fresh = "unknown"
    gate = gate_verdict(job)
    posted_dt = _parse(posted)
    now_dt = _parse(now) or datetime.now(timezone.utc)
    fresh_days = (max(0, (now_dt - posted_dt).days)
                  if posted_dt else None)
    eligibility = str(job.get("eligibility") or "")
    if (gate in ("filtered", "discarded")
            or job.get("blacklist_match")
            or job.get("blacklist_keyword")
            or eligibility == "country_restricted"
            or (fresh_days is not None and fresh_days > 30)):
        gate_signal = "blocked"
    elif eligibility in ("", "unclear"):
        gate_signal = "warn"
    else:
        gate_signal = "pass"
    fit_text = f"Fit {fit:g}" if fit is not None else "Fit unknown"
    fresh_text = {
        "ring1_under_24h": "Fresh under 24h",
        "ring2_1_to_7_days": "Fresh 1 to 7 days",
        "ring3_8_to_30_days": "Fresh 8 to 30 days",
        "stale_over_30_days": "Fresh stale",
        "unknown": "Fresh unknown",
    }[fresh]
    return {
        "fit": fit,
        "fit_threshold": threshold,
        "gate": gate,
        "gate_signal": gate_signal,
        "fresh": fresh,
        "fresh_days": fresh_days,
        "posted_at": str(posted) if posted else None,
        "text": f"{fit_text} | Gate {gate} | {fresh_text}",
    }


# Per-rule detail adopted from the P0 package: every fired rule
# carries a label, whether it blocks, what it means and one fix.
# Detail is explanation only; the recorded verdict stays in charge.
_GATE_RULES = {
    "missing_url": ("Missing apply link", True,
                    "No apply link is stored for this role.",
                    "Open the source page and save the real apply link."),
    "blacklist_keyword": ("Blacklist match", True,
                          "A blacklist term matched this posting.",
                          "Leave it filtered; edit the blacklist only "
                          "if the term is a false positive."),
    "country_restricted": ("Country restricted", True,
                           "The posting names a country you cannot "
                           "work from.",
                           "Nothing to do unless the posting adds a "
                           "sponsorship or relocation route."),
    "stale_posting": ("Stale posting", True,
                      "First published more than 30 days ago.",
                      "Check the employer board for a fresh repost."),
    "discarded_handoff": ("Discarded", True,
                          "Discarded with its reason kept.",
                          "It never resubmits; a fresh posting can "
                          "enter as a new role."),
    "below_fit_bar": ("Below your fit bar", False,
                      "Fit is under the bar; kept for review, not "
                      "auto-queued.",
                      "Approve it yourself if the parts the score "
                      "misses matter to you."),
    "manual_browse_ring": ("Manual browse ring", False,
                           "Posted 8 to 30 days ago, or the posting "
                           "date is unknown, so it waits for you.",
                           "Promote from manual browse to review it."),
    "yc_no_date_exception": ("YC no-date exception", False,
                             "Y Combinator role matching the preferred "
                             "title family with no posting date; the "
                             "missing date does not hold it. Every "
                             "other gate is unchanged.",
                             "Review it like any other role; no date "
                             "was guessed."),
    "posting_date_unknown": ("Posting date unknown", False,
                             "No real posting date is stored.",
                             "Open the original posting to check its "
                             "date."),
    "thin_description": ("Thin description", False,
                         "Fewer than 120 words, so evidence is "
                         "limited.",
                         "Open the original posting before deciding."),
    "unclear_eligibility": ("Eligibility unclear", False,
                            "No restriction phrase and no positive "
                            "eligibility signal found.",
                            "Check the posting for a work "
                            "authorisation line before applying."),
    "no_pay_stated": ("Pay not stated", False,
                      "The posting does not state pay.",
                      "Ask for the range in screening if it is a "
                      "blocker."),
    "whitelist_match": ("Whitelist match", False,
                        "A whitelist term matched this posting.",
                        "Review it; whitelisting never approves."),
    "at_or_above_fit_bar": ("At or above fit bar", False,
                            "Fit meets the bar.",
                            "Approve, skip, or let the preset decide."),
    "shown_for_review": ("Shown for review", False,
                         "No blocking rule fired.",
                         "Approve, skip, or let the preset decide."),
    "filtered": ("Filtered", True,
                 "Filtered by the quality gate.",
                 "Check the evidence; the user override can move "
                 "it to review and never approves."),
}


def _gate_rules(job, codes, threshold=None, now=None):
    """Rule-by-rule detail for gate_explain. Explanation only."""
    fired = []

    def fire(code, evidence):
        label, blocking, meaning, fix = _GATE_RULES[code]
        fired.append({"code": code, "label": label,
                      "blocking": blocking,
                      "evidence": str(evidence or "")[:240],
                      "meaning": meaning, "fix": fix})

    url = _first(job, "apply_url", "url", "job_url", "link")
    if not url:
        fire("missing_url", "no apply_url, url or link field")
    posted = _parse(_first(job, "posted_at", "date_posted",
                            "posting_date", "first_published_at"))
    now_dt = _parse(now) or datetime.now(timezone.utc)
    if posted and (now_dt - posted).days > 30:
        fire("stale_posting",
             f"first published {(now_dt - posted).days} days ago")
    text = " ".join(str(job.get(k) or "") for k in
                    ("description", "summary", "body"))
    words = len(re.findall(r"[A-Za-z0-9']+", text))
    if 0 < words < 120:
        fire("thin_description", f"{words} words of posting text")
    eligibility = str(job.get("eligibility") or "")
    if eligibility in ("", "unclear"):
        fire("unclear_eligibility",
             "no restriction phrase and no positive signal")
    if not _first(job, "salary_text", "salary_min",
                  "salary_answer", "salary"):
        fire("no_pay_stated", "no salary field or salary text")
    seen = {r["code"] for r in fired}
    for code in codes:
        mapped = {"eligibility_unclear_no_restriction_evidence":
                  "unclear_eligibility"}.get(code, code)
        if mapped in _GATE_RULES and mapped not in seen:
            fire(mapped, code)
            seen.add(mapped)
    return fired


def gate_explain(job, gate_events=None, threshold=None, now=None):
    """Why this role is shown, filtered, parked or discarded."""
    verdict = gate_verdict(job)
    codes = gate_reason_codes(job, threshold=threshold)
    evidence = []
    fit_reason = str(job.get("fit_reason") or "")
    if fit_reason:
        evidence.append(fit_reason)
    for reason in _as_list(job.get("fit_reasons")):
        if reason and str(reason) not in evidence:
            evidence.append(str(reason))
    elig = job.get("eligibility_evidence") or {}
    if isinstance(elig, dict):
        for item in _as_list(elig.get("restricted_evidence")):
            evidence.append(str(item))
        for item in _as_list(elig.get("positive_signals")):
            evidence.append(str(item))
        for item in _as_list(elig.get("evidence")):
            evidence.append(str(item))
    if job.get("discard_reason"):
        evidence.append(f"discard reason: {job['discard_reason']}")
    if job.get("blocked_reason"):
        evidence.append(f"blocked: {job['blocked_reason']}")
    events = [dict(e) for e in (gate_events or [])]
    rules = _gate_rules(job, codes, threshold=threshold, now=now)
    blocking = [r for r in rules if r["blocking"]]
    warnings = [r for r in rules if not r["blocking"]]
    shown = verdict == "shown"
    if shown:
        human = ("Shown. " + (
            f"{len(warnings)} warning"
            f"{'s' if len(warnings) != 1 else ''} worth reading; "
            "no blocking rule fired." if warnings else
            "No block fired; the role is on the board."))
        next_step = _FIX_HINTS["shown"]
    else:
        first = (blocking or warnings or [None])[0]
        human = (f"{verdict.capitalize()}. " + (
            f"{first['label']}: {first['evidence']}."
            if first else "Read the stored reason."))
        next_step = (first["fix"] if first
                     else _FIX_HINTS.get(verdict, _FIX_HINTS["shown"]))
    return {
        "job_id": job.get("id"),
        "title": _first(job, "title", "role", default=""),
        "company": _first(job, "company", "company_name",
                          default=""),
        "status": job_status(job),
        "ring": job.get("ring"),
        "eligibility": job.get("eligibility") or "unclear",
        "verdict": verdict,
        "shown": shown,
        "human": human,
        "next_step": next_step,
        "stored_reason": fit_reason or None,
        "rules": rules,
        "blocking": blocking,
        "warnings": warnings,
        "rule_codes": codes,
        "reasons": evidence,
        "evidence": evidence,
        "fix_hint": _FIX_HINTS.get(verdict, _FIX_HINTS["shown"]),
        "signal": signal_strip(job, threshold=threshold, now=now),
        "recorded": bool(events),
        "gate_events": events,
        "record_only": True,
        "note": ("Record-only explanation. It changes no decision, "
                 "threshold or approval."),
    }


def honest_counts(jobs):
    """Counts that reconcile exactly, discarded apart."""
    counts = {"total": 0, "pending": 0, "approved_live": 0,
              "discarded": 0, "applied": 0, "skipped": 0,
              "filtered": 0, "manual_browse": 0, "other": 0}
    for job in jobs or []:
        counts["total"] += 1
        if is_discarded(job):
            counts["discarded"] += 1
            continue
        status = job_status(job)
        if status in ("pending", "awaiting_approval"):
            counts["pending"] += 1
        elif status in ("approved", "ready_to_submit", "submitting",
                        "blocked"):
            counts["approved_live"] += 1
        elif status == "applied":
            counts["applied"] += 1
        elif status == "skipped":
            counts["skipped"] += 1
        elif status == "filtered":
            counts["filtered"] += 1
            counts["other"] += 1
        elif status == "manual_browse":
            counts["manual_browse"] += 1
            counts["other"] += 1
        else:
            counts["other"] += 1
    counts["line"] = (
        f"{counts['total']} total = {counts['pending']} pending + "
        f"{counts['approved_live']} approved live + "
        f"{counts['discarded']} discarded + {counts['applied']} "
        f"applied + {counts['skipped']} skipped + "
        f"{counts['other']} other")
    counts["reconciles"] = counts["total"] == (
        counts["pending"] + counts["approved_live"]
        + counts["discarded"] + counts["applied"]
        + counts["skipped"] + counts["other"])
    return counts


def _error_class(run):
    text = " ".join(str(run.get(k) or "") for k in
                    ("summary", "status", "error_kind",
                     "error_detail")).lower()
    meta = run.get("metadata") or {}
    if isinstance(meta, dict):
        text += " " + " ".join(str(v) for v in meta.values()).lower()
    for needle, code in (
            ("http_404", "http_404"), ("404", "http_404"),
            ("http_403", "http_403"), ("403", "http_403"),
            ("429", "http_429_rate_limited"),
            ("rate limit", "http_429_rate_limited"),
            ("timed out", "timeout"), ("timeout", "timeout"),
            ("no key", "no_key"), ("api key", "no_key"),
            ("not valid json", "bad_payload"),
            ("unreadable", "bad_payload"),
            ("network", "network")):
        if needle in text:
            return code
    return "unknown"


def source_diagnostics(scan_runs, known_sources=None, now=None):
    """One diagnostic row per source, never-run named plainly."""
    now = _parse(now) or datetime.now(timezone.utc)
    by_source = {}
    for run in scan_runs or []:
        source = str(run.get("source") or "unknown")
        by_source.setdefault(source, []).append(run)
    for source in known_sources or []:
        by_source.setdefault(str(source), [])
    rows = []
    for source in sorted(by_source):
        runs = sorted(
            by_source[source],
            key=lambda r: _parse(r.get("started_at")
                                 or r.get("created_at"))
            or datetime.min.replace(tzinfo=timezone.utc))
        if not runs:
            rows.append({
                "source": source, "label": "never_run",
                "last_attempt_at": None, "last_success_at": None,
                "attempts": 0, "failures": 0, "successes": 0,
                "consecutive_failures": 0, "degraded": False,
                "found_count": None,
                "error_class": "never_run",
                "repair_hint": REPAIR_HINTS["never_run"],
                "summary": "No run recorded yet."})
            continue
        last = runs[-1]
        last_at = _parse(last.get("started_at")
                         or last.get("created_at"))
        successes = [r for r in runs
                     if str(r.get("status") or "").lower()
                     in ("ok", "success", "completed", "done")]
        failures = [r for r in runs
                    if str(r.get("status") or "").lower()
                    in ("failed", "error")]
        last_success = successes[-1] if successes else None
        last_success_at = _parse(
            (last_success or {}).get("started_at")
            or (last_success or {}).get("created_at"))
        failed_last = str(last.get("status") or "").lower() in (
            "failed", "error")
        if failed_last:
            label = "failed"
            error_class = _error_class(last)
        elif last_at and now - last_at > timedelta(hours=26):
            label = "stale"
            error_class = None
        else:
            label = "fresh"
            error_class = None
        consecutive = 0
        for run in reversed(runs):
            if str(run.get("status") or "").lower() in (
                    "failed", "error"):
                consecutive += 1
            else:
                break
        rows.append({
            "source": source, "label": label,
            "successes": len(successes),
            "consecutive_failures": consecutive,
            "degraded": consecutive >= 3,
            "last_attempt_at": (last_at.isoformat()
                                if last_at else None),
            "last_success_at": (last_success_at.isoformat()
                                if last_success_at else None),
            "attempts": len(runs), "failures": len(failures),
            "found_count": last.get("found_count"),
            "error_class": error_class,
            "repair_hint": (REPAIR_HINTS.get(error_class, "")
                            if error_class else
                            "No repair needed."),
            "summary": str(last.get("summary") or "")})
    return {
        "sources": rows,
        "counts": {
            label: sum(1 for r in rows if r["label"] == label)
            for label in ("fresh", "stale", "failed", "never_run")},
        "note": ("Diagnostics read the health log only. They fetch "
                 "nothing and spend nothing."),
    }


def _zone(name):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    # Africa/Lagos is UTC+1 with no daylight saving.
    return timezone(timedelta(hours=1), name)


def _next_slot(now_local, times):
    candidates = []
    for text in times:
        hour, minute = (int(p) for p in text.split(":"))
        moment = datetime.combine(now_local.date(),
                                  time(hour, minute),
                                  tzinfo=now_local.tzinfo)
        if moment <= now_local:
            moment += timedelta(days=1)
        candidates.append(moment)
    return min(candidates)


def _last_slot(now_local, times):
    candidates = []
    for text in times:
        hour, minute = (int(p) for p in text.split(":"))
        moment = datetime.combine(now_local.date(),
                                  time(hour, minute),
                                  tzinfo=now_local.tzinfo)
        if moment > now_local:
            moment -= timedelta(days=1)
        candidates.append(moment)
    return max(candidates)


def _hhmm_list(raw, fallback):
    times = []
    for token in _as_list(raw) or list(fallback):
        match = re.match(r"^(\d{1,2}):(\d{2})$", str(token).strip())
        if match:
            hour, minute = int(match.group(1)), int(match.group(2))
            if 0 <= hour <= 23 and 0 <= minute <= 59:
                times.append(f"{hour:02d}:{minute:02d}")
    return tuple(sorted(set(times))) or tuple(fallback)


def cadence_status(now=None, scan_runs=None, events=None,
                   timezone_name="Africa/Lagos", paused=None,
                   settings=None):
    """Hunt, pipeline, digest and self-improve slots, honestly.

    Settings may override slot times and carry a global
    cadence_paused_until; defaults stay the shipped schedule.
    """
    settings = settings or {}
    if settings.get("timezone"):
        timezone_name = str(settings["timezone"])
    zone = _zone(timezone_name)
    now_utc = _parse(now) or datetime.now(timezone.utc)
    now_local = now_utc.astimezone(zone)
    paused = dict(paused or {})
    paused_until = _parse(settings.get("cadence_paused_until"))
    global_paused = bool(paused_until and paused_until > now_utc)
    hunt_times = _hhmm_list(settings.get("hunt_times"), HUNT_TIMES)
    digest_times = _hhmm_list(
        settings.get("digest_times") or settings.get("digest_time"),
        DIGEST_TIMES)
    self_times = _hhmm_list(settings.get("self_improve_time"),
                            (SELF_IMPROVE_TIME,))
    runs = list(scan_runs or [])
    evts = list(events or [])

    def latest(matcher):
        moments = []
        for run in runs:
            if matcher(str(run.get("source") or "").lower()):
                moment = _parse(run.get("started_at")
                                or run.get("created_at"))
                if moment:
                    moments.append((moment, run))
        for event in evts:
            if matcher(str(event.get("type") or "").lower()):
                moment = _parse(event.get("created_at"))
                if moment:
                    moments.append((moment, event))
        if not moments:
            return None, None
        moment, row = max(moments, key=lambda pair: pair[0])
        outcome = str(row.get("status") or row.get("type") or "")
        return moment, outcome or None

    def slot(name, times, matcher, schedule_text):
        last_at, outcome = latest(matcher)
        return {
            "name": name, "schedule": schedule_text,
            "times": list(times),
            "timezone": timezone_name,
            "last_at": last_at.isoformat() if last_at else None,
            "last_scheduled_at": _last_slot(
                now_local, times).isoformat(),
            "next_at": _next_slot(now_local, times).isoformat(),
            "outcome": outcome or "no run recorded",
            "paused": bool(paused.get(name)) or global_paused,
        }

    pipeline_next = now_local + timedelta(
        minutes=PIPELINE_EVERY_MINUTES
        - (now_local.minute % PIPELINE_EVERY_MINUTES),
        seconds=-now_local.second,
        microseconds=-now_local.microsecond)
    pipeline_last, pipeline_outcome = latest(
        lambda text: "pipeline" in text or "drive" in text
        or "automation_cycle" in text)
    slots = [
        slot("hunt", hunt_times,
             lambda text: "discovery" in text or "hunt" in text
             or "ats" in text,
             ", ".join(hunt_times)),
        {"name": "pipeline",
         "schedule": f"every {PIPELINE_EVERY_MINUTES} minutes",
         "times": [],
         "timezone": timezone_name,
         "last_at": (pipeline_last.isoformat()
                     if pipeline_last else None),
         "last_scheduled_at": None,
         "next_at": pipeline_next.isoformat(),
         "outcome": pipeline_outcome or "no run recorded",
         "paused": bool(paused.get("pipeline")) or global_paused},
        slot("digest", digest_times,
             lambda text: "digest" in text or "heartbeat" in text
             or "email" in text,
             "07:30 digest, heartbeat 09:00, 12:00, 15:00, "
             "18:00, 21:00"),
        slot("self_improve", self_times,
             lambda text: "self_improve" in text
             or "self-improve" in text,
             "daily about 07:13"),
    ]
    line = "; ".join(
        f"{s['name']} next {s['next_at'][11:16]} "
        f"{timezone_name}" + (" paused" if s["paused"] else "")
        for s in slots)
    next_slot = min(slots, key=lambda s: s["next_at"])
    return {"slots": slots, "line": line,
            "paused": global_paused,
            "paused_until": (paused_until.isoformat()
                             if paused_until else None),
            "summary": {
                "next_slot": next_slot["name"],
                "next_due_at": next_slot["next_at"],
                "without_history": [
                    s["name"] for s in slots
                    if s["outcome"] == "no run recorded"],
            },
            "timezone": timezone_name,
            "now": now_local.isoformat(),
            "note": ("Cadence reads recorded runs only. A slot with "
                     "no recorded run says so; it never invents "
                     "one.")}
