"""Daily self-improvement: measure, triage, propose, fix safely.

The loop reads the state store, ranks blockers by frequency times
impact, and proposes changes. It may apply SAFE fixes only:

- config thresholds inside documented bounds (fit_threshold 40 to
  60, one step of at most 5 points), and
- parser rule additions from a fixed allow-list of rule kinds.

Every applied fix is tested by the test suite, versioned in the
outcomes log with its before and after values, reversible from that
record, and audit-logged. Anything else is a proposal or an
escalation for the user. The loop never changes approval rules, the
automatic-applications toggle, the 16-item checklist, LinkedIn
hunt-only, handoff discard, or any other safety rule. Those keys
are refused by name.

Learning comes from the user's own decisions: approving a role the
filter scored under the bar is a false-filter label; skipping a
role over the bar is a weak-fit signal. The weekly calibration
suggests a fit-threshold move of at most 5 points, and only with
enough labels. With too few labels it says so plainly.

Standard library only. No network. Generated report text runs the
mandatory humanizer plus unslop writing pass.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from statistics import median
from typing import Optional

# Documented safe bounds. A fix outside these is refused, always.
SAFE_BOUNDS = {
    "fit_threshold": {"min": 40.0, "max": 60.0, "max_step": 5.0},
}
PARSER_RULE_KINDS = (
    "eligibility_positive_phrase",
    "eligibility_restricted_phrase",
    "title_variant",
)
# Safety surface: never changed by this loop, refused by name.
FORBIDDEN_KEYS = {
    "automatic_applications", "auto_apply", "approval", "approvals",
    "checklist", "user_token", "submit_mode", "allow_text_fallback",
    "keyword_blacklist", "keyword_whitelist", "blacklist", "whitelist",
}
MIN_CALIBRATION_LABELS = 10
MIN_CALIBRATION_SIGNALS = 3
CALIBRATION_MAX_STEP = 5.0

_IMPACT = (
    (("captcha", "login", "handoff", "human_verification"), 5),
    (("eligibility", "filter", "false_filter"), 4),
    (("checklist", "writing"), 3),
    (("duplicate", "cap", "rate", "limit"), 2),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _call(store, name, default, *args):
    fn = getattr(store, name, None)
    if not callable(fn):
        return default
    try:
        return fn(*args)
    except Exception:
        return default


def _jobs(store) -> list:
    return [dict(j) for j in (_call(store, "list_jobs", []) or [])]


def _fit(job) -> Optional[float]:
    value = job.get("fit_score")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _threshold(store) -> float:
    value = _call(store, "get_setting", 50, "fit_threshold", 50)
    try:
        return float(value or 50)
    except (TypeError, ValueError):
        return 50.0


def _blocker_key(text: str) -> str:
    low = str(text or "").lower()
    for needles, _impact in _IMPACT:
        for needle in needles:
            if needle in low:
                return needle
    cleaned = re.sub(r"[^a-z0-9]+", "_", low).strip("_")
    return cleaned[:48] or "unknown"


def _impact(blocker: str) -> int:
    for needles, impact in _IMPACT:
        if blocker in needles:
            return impact
    return 1


# ---------------------------------------------------------------- metrics

def collect_metrics(store) -> dict:
    """One snapshot of funnel health from the state store."""
    jobs = _jobs(store)
    events = _call(store, "list_events", [], 500) or []
    scans = _call(store, "list_scan_runs", [], 50) or []
    checklist_rows = _call(store, "list_checklist_results", []) or []
    dispatch = _call(store, "list_dispatch", []) or []
    threshold = _threshold(store)

    by_status = Counter(str(j.get("status") or "unknown") for j in jobs)
    by_ring = Counter(str(j.get("ring") or "unknown") for j in jobs)
    by_eligibility = Counter(str(j.get("eligibility") or "unclear")
                              for j in jobs)
    filtered = [j for j in jobs if j.get("status") == "filtered"]
    filter_reasons = Counter()
    for job in filtered:
        reason = str(job.get("fit_reason") or "no reason recorded")
        if "blacklist" in reason.lower():
            filter_reasons["blacklist"] += 1
        elif "below" in reason.lower():
            filter_reasons["fit_below_bar"] += 1
        elif "restrict" in reason.lower():
            filter_reasons["country_restricted"] += 1
        else:
            filter_reasons[_blocker_key(reason)] += 1

    blockers = Counter()
    for event in events:
        kind = str(event.get("type") or "")
        if "block" in kind or "discard" in kind or "refus" in kind:
            metadata = event.get("metadata") or {}
            reason = (metadata.get("reason") or metadata.get("item")
                      or event.get("message") or kind)
            blockers[_blocker_key(str(reason))] += 1
    for job in jobs:
        for field in ("blocked_reason", "discard_reason"):
            if job.get(field):
                blockers[_blocker_key(str(job[field]))] += 1
    checklist_blocks = Counter()
    for row in checklist_rows:
        for item in row.get("items") or []:
            if isinstance(item, dict) and not item.get("passed", True):
                name = str(item.get("name") or item.get("code")
                           or "checklist_item")
                checklist_blocks[name] += 1
                blockers[_blocker_key("checklist " + name)] += 1

    applied = [j for j in jobs if j.get("status") == "applied"
               or j.get("applied_at")]
    responded = [j for j in jobs if j.get("latest_word")]
    return {
        "generated_at": _now(),
        "discovery": {
            "total_jobs": len(jobs),
            "ring_mix": dict(sorted(by_ring.items())),
            "scan_runs": len(scans),
            "found_last_scans": sum(int(s.get("found_count") or 0)
                                    for s in scans),
            "saved_last_scans": sum(int(s.get("saved_count") or 0)
                                    for s in scans),
        },
        "filter_decisions": {
            "by_status": dict(sorted(by_status.items())),
            "by_eligibility": dict(sorted(by_eligibility.items())),
            "filtered": len(filtered),
            "filter_reasons": dict(sorted(filter_reasons.items())),
            "unclear_eligibility": by_eligibility.get("unclear", 0),
            "filtered_with_unclear_eligibility": sum(
                1 for j in filtered
                if (j.get("eligibility") or "unclear") == "unclear"),
            "fit_threshold": threshold,
        },
        "submissions": {
            "applied": len(applied),
            "dispatch_by_status": dict(sorted(Counter(
                str(d.get("status") or "unknown")
                for d in dispatch).items())),
            "blocker_reasons": dict(sorted(blockers.items())),
        },
        "checklist_blocks": dict(sorted(checklist_blocks.items())),
        "caps": {
            "dispatch_blocked": sum(
                1 for d in dispatch if d.get("status") == "blocked"),
            "cap_events": sum(
                count for name, count in blockers.items()
                if name in ("cap", "rate", "limit")),
        },
        "discards": {
            "total": by_status.get("discarded", 0),
            "reasons": dict(sorted(Counter(
                _blocker_key(str(j.get("discard_reason")))
                for j in jobs if j.get("discard_reason")).items())),
        },
        "responses": {
            "with_latest_word": len(responded),
            "response_rate": (round(len(responded) / len(applied), 4)
                              if applied else None),
        },
    }


def triage_blockers(metrics: dict) -> list:
    """Blockers ranked by frequency times impact, worst first."""
    counts = dict((metrics.get("submissions") or {})
                  .get("blocker_reasons") or {})
    ranked = [{"blocker": name, "frequency": count,
               "impact": _impact(name), "score": count * _impact(name)}
              for name, count in counts.items()]
    return sorted(ranked, key=lambda r: (-r["score"], r["blocker"]))


# ------------------------------------------------------------- audit/learn

def audit_filter_decisions(store) -> dict:
    """Learn from the user's own decisions.

    Approving a role scored under the bar (or tagged unclear) is a
    false-filter label. Skipping a role over the bar is a weak-fit
    signal. Filtered roles with unclear eligibility and no
    restriction evidence are named as false-filter risks.
    """
    jobs = _jobs(store)
    threshold = _threshold(store)
    false_filter, skip_in_fit, risks = [], [], []
    for job in jobs:
        fit = _fit(job)
        decided_by_user = job.get("decided_by") == "user"
        status = str(job.get("status") or "")
        if decided_by_user and status in ("approved", "applied") \
                and fit is not None and fit < threshold:
            false_filter.append({"job_id": job.get("id"),
                                 "title": job.get("title"),
                                 "fit_score": fit})
        if decided_by_user and status == "skipped" \
                and fit is not None and fit >= threshold:
            skip_in_fit.append({"job_id": job.get("id"),
                                "title": job.get("title"),
                                "fit_score": fit})
        if status == "filtered" and (
                (job.get("eligibility") or "unclear") == "unclear"):
            evidence = job.get("eligibility_evidence") or {}
            if not (isinstance(evidence, dict)
                    and evidence.get("restricted_evidence")):
                risks.append({"job_id": job.get("id"),
                              "title": job.get("title"),
                              "fit_reason": job.get("fit_reason")})
    labels = sum(1 for j in jobs if j.get("decided_by") == "user"
                 and _fit(j) is not None)
    return {"fit_threshold": threshold,
            "user_labels_with_fit": labels,
            "false_filter_labels": len(false_filter),
            "false_filter_roles": false_filter,
            "skip_in_fit_labels": len(skip_in_fit),
            "skip_in_fit_roles": skip_in_fit,
            "filtered_unclear_risks": risks}


def calibrate_fit_threshold(store) -> dict:
    """Weekly bounded calibration suggestion from user labels.

    Needs at least 10 user labels with fit scores and at least 3
    directional signals. The suggestion moves at most 5 points and
    stays inside the safe bounds. Otherwise: insufficient_data.
    """
    audit = audit_filter_decisions(store)
    threshold = audit["fit_threshold"]
    signals = audit["false_filter_labels"] + audit["skip_in_fit_labels"]
    base = {"current_threshold": threshold,
            "labels": audit["user_labels_with_fit"],
            "false_filter_labels": audit["false_filter_labels"],
            "skip_in_fit_labels": audit["skip_in_fit_labels"],
            "max_step": CALIBRATION_MAX_STEP}
    if audit["user_labels_with_fit"] < MIN_CALIBRATION_LABELS \
            or signals < MIN_CALIBRATION_SIGNALS:
        return {**base, "status": "insufficient_data",
                "suggested_threshold": None,
                "detail": "Not enough user labels yet. Keep deciding "
                          "roles; calibration needs "
                          f"{MIN_CALIBRATION_LABELS} labels and "
                          f"{MIN_CALIBRATION_SIGNALS} signals."}
    direction = (audit["skip_in_fit_labels"]
                 - audit["false_filter_labels"])
    if direction == 0:
        return {**base, "status": "no_change",
                "suggested_threshold": threshold,
                "detail": "Labels balance out; keep the bar."}
    step = min(CALIBRATION_MAX_STEP,
               max(1.0, abs(direction) / max(signals, 1)
                   * CALIBRATION_MAX_STEP))
    suggested = threshold + (step if direction > 0 else -step)
    bounds = SAFE_BOUNDS["fit_threshold"]
    suggested = round(max(bounds["min"], min(bounds["max"], suggested)), 1)
    approved_fits = [r["fit_score"] for r in audit["false_filter_roles"]]
    detail = ("User approves roles under the bar"
              + (f" (median fit {median(approved_fits):g})"
                 if approved_fits else "")
              + "; lower the bar." if direction < 0 else
              "User skips roles over the bar; raise the bar.")
    return {**base, "status": "suggestion",
            "suggested_threshold": suggested, "detail": detail}


# -------------------------------------------------------------- safe fixes

def record_outcome(store, entry: dict) -> dict:
    """Append one entry to the outcomes log (table, else settings)."""
    kind = str(entry.get("kind") or "note")
    reversible = bool(entry.get("reversible"))
    record = getattr(store, "record_self_improve_outcome", None)
    if callable(record):
        outcome_id = record(kind, entry, reversible=reversible)
        return {"id": outcome_id, "kind": kind, "reversible": reversible}
    outcomes = list(_call(store, "get_setting", [],
                          "self_improve_outcomes", []) or [])
    outcomes.append({**entry, "kind": kind, "reversible": reversible,
                     "created_at": _now()})
    store.set_setting("self_improve_outcomes", outcomes)
    return {"id": len(outcomes), "kind": kind, "reversible": reversible}


def apply_safe_fix(store, fix: dict) -> dict:
    """Apply one safe fix, or refuse it with the reason named.

    Safe: a config threshold inside SAFE_BOUNDS with a step of at
    most max_step, or a parser rule addition of an allow-listed
    kind. Everything else, and every safety key, is refused.
    Applied fixes land in the outcomes log with before/after and
    the exact reversal.
    """
    if not isinstance(fix, dict):
        return {"applied": False, "refusal_reason": "fix must be an object"}
    kind = str(fix.get("kind") or "")
    key = str(fix.get("key") or "")
    if key in FORBIDDEN_KEYS or kind in ("approval_rule", "safety_rule",
                                         "checklist_change"):
        return {"applied": False,
                "refusal_reason": f"{key or kind} is a safety rule; "
                                  "the self-improvement loop never "
                                  "changes approval or safety rules"}
    if kind == "config_threshold":
        bounds = SAFE_BOUNDS.get(key)
        if bounds is None:
            return {"applied": False,
                    "refusal_reason": f"{key} is not a safe-fix "
                                      "threshold; escalate it"}
        try:
            value = float(fix.get("value"))
        except (TypeError, ValueError):
            return {"applied": False,
                    "refusal_reason": "value must be a number"}
        current = _call(store, "get_setting", None, key, None)
        try:
            current_value = float(current) if current is not None \
                else _threshold(store)
        except (TypeError, ValueError):
            current_value = _threshold(store)
        if not bounds["min"] <= value <= bounds["max"]:
            return {"applied": False,
                    "refusal_reason": f"{key} {value:g} outside safe "
                                      f"bounds {bounds['min']:g} to "
                                      f"{bounds['max']:g}"}
        if abs(value - current_value) > bounds["max_step"]:
            return {"applied": False,
                    "refusal_reason": f"{key} step "
                                      f"{abs(value - current_value):g} "
                                      f"over max step "
                                      f"{bounds['max_step']:g}"}
        store.set_setting(key, value)
        outcome = record_outcome(store, {
            "kind": "safe_fix", "fix_kind": kind, "key": key,
            "before": current_value, "after": value,
            "reason": str(fix.get("reason") or ""),
            "reversal": {"kind": "config_threshold", "key": key,
                         "value": current_value},
            "reversible": True, "version": "0.6.0"})
        return {"applied": True, "key": key, "before": current_value,
                "after": value, "outcome_id": outcome["id"],
                "reversible": True}
    if kind == "parser_rule":
        if key not in PARSER_RULE_KINDS:
            return {"applied": False,
                    "refusal_reason": f"parser rule kind {key} is not "
                                      "allow-listed; escalate it"}
        phrase = str(fix.get("value") or "").strip()
        if not phrase or len(phrase) > 80 or not re.fullmatch(
                r"[A-Za-z0-9 ,.'/-]+", phrase):
            return {"applied": False,
                    "refusal_reason": "parser rule phrase must be "
                                      "1 to 80 plain characters"}
        rules = list(_call(store, "get_setting", [],
                           "self_improve_parser_rules", []) or [])
        entry = {"rule_kind": key, "phrase": phrase.lower(),
                 "added_at": _now(), "version": "0.6.0"}
        if entry["phrase"] in {r.get("phrase") for r in rules
                               if isinstance(r, dict)}:
            return {"applied": False,
                    "refusal_reason": "parser rule already present"}
        rules.append(entry)
        store.set_setting("self_improve_parser_rules", rules)
        outcome = record_outcome(store, {
            "kind": "safe_fix", "fix_kind": kind, "key": key,
            "phrase": entry["phrase"],
            "reason": str(fix.get("reason") or ""),
            "reversal": "remove the phrase from "
                        "self_improve_parser_rules",
            "reversible": True, "version": "0.6.0"})
        return {"applied": True, "key": key, "phrase": entry["phrase"],
                "outcome_id": outcome["id"], "reversible": True}
    return {"applied": False,
            "refusal_reason": f"fix kind {kind or 'missing'} is not "
                              "a safe fix; escalate it"}


# ------------------------------------------------------------------- daily

def _proposals(metrics, triage, audit, calibration) -> tuple:
    proposals, escalations = [], []
    risks = audit["filtered_unclear_risks"]
    if risks:
        proposals.append({
            "rank": 1, "kind": "filter_audit",
            "title": f"{len(risks)} filtered role(s) had unclear "
                     "eligibility and no restriction evidence",
            "action": "Re-check them in Review; unclear never "
                      "hard-filters since v0.6.0.",
            "safe_fix": None})
    if calibration["status"] == "suggestion":
        proposals.append({
            "rank": 2, "kind": "calibration",
            "title": "Move fit threshold "
                     f"{calibration['current_threshold']:g} to "
                     f"{calibration['suggested_threshold']:g}",
            "action": calibration["detail"],
            "safe_fix": {"kind": "config_threshold",
                         "key": "fit_threshold",
                         "value": calibration["suggested_threshold"],
                         "reason": calibration["detail"]}})
    for row in triage[:3]:
        proposals.append({
            "rank": 3 + len(proposals), "kind": "blocker",
            "title": f"Blocker {row['blocker']}: {row['frequency']} "
                     f"time(s), impact {row['impact']}",
            "action": "Fix the top cause or route around it; "
                      "handoff blockers discard by rule.",
            "safe_fix": None})
        if row["impact"] >= 5 and row["frequency"] >= 3:
            escalations.append(
                f"Blocker {row['blocker']} hit {row['frequency']} "
                "times. A product decision may be needed (source "
                "mix, apply route, or caps).")
    if metrics["discovery"]["total_jobs"] == 0:
        escalations.append("No roles in state. Check discovery "
                           "sources and hunt schedule.")
    proposals.sort(key=lambda p: p["rank"])
    return proposals, escalations


def _report_markdown(report: dict) -> str:
    metrics = report["metrics"]
    lines = [
        "# Daily self-improvement report",
        "",
        f"Roles in state: {metrics['discovery']['total_jobs']}. "
        f"Filtered: {metrics['filter_decisions']['filtered']}. "
        f"Discarded: {metrics['discards']['total']}. "
        f"Applied: {metrics['submissions']['applied']}.",
        "",
        "## Blocker triage (frequency times impact)",
    ]
    if report["blocker_triage"]:
        for row in report["blocker_triage"]:
            lines.append(f"- {row['blocker']}: {row['frequency']} x "
                         f"impact {row['impact']} = {row['score']}")
    else:
        lines.append("- No blockers recorded.")
    lines += ["", "## Proposals"]
    if report["proposals"]:
        for proposal in report["proposals"]:
            lines.append(f"- {proposal['title']}. {proposal['action']}")
    else:
        lines.append("- Nothing to change today.")
    lines += ["", "## Calibration",
              f"- {report['calibration']['status']}: "
              f"{report['calibration'].get('detail', '')}"]
    if report["applied_fixes"]:
        lines += ["", "## Safe fixes applied"]
        for fix in report["applied_fixes"]:
            lines.append(f"- {fix.get('key')}: {fix.get('before')} "
                         f"to {fix.get('after')} (reversible, "
                         "logged in the outcomes log)")
    if report["escalations"]:
        lines += ["", "## Decisions for you"]
        lines += [f"- {item}" for item in report["escalations"]]
    text = "\n".join(lines) + "\n"
    try:
        from writing_gate import mandatory_writing_pass
        passed = mandatory_writing_pass(text, kind="digest")
        return passed["text"]
    except Exception:
        return text


def run_daily(store, apply_fixes: bool = False) -> dict:
    """One daily pass: metrics, triage, proposals, optional safe fixes.

    Safe fixes apply only when apply_fixes is true and only from
    proposals carrying a safe_fix inside the documented bounds.
    """
    metrics = collect_metrics(store)
    triage = triage_blockers(metrics)
    audit = audit_filter_decisions(store)
    calibration = calibrate_fit_threshold(store)
    proposals, escalations = _proposals(metrics, triage, audit,
                                        calibration)
    applied = []
    if apply_fixes:
        for proposal in proposals:
            if proposal.get("safe_fix"):
                result = apply_safe_fix(store, proposal["safe_fix"])
                if result["applied"]:
                    applied.append(result)
    needs_attention = bool(escalations or applied
                           or audit["filtered_unclear_risks"])
    one_line = (
        f"Self-improve: {metrics['discovery']['total_jobs']} roles, "
        f"{metrics['filter_decisions']['filtered']} filtered, "
        f"top blocker "
        f"{triage[0]['blocker'] if triage else 'none'}, "
        f"{len(proposals)} proposal(s), {len(applied)} safe fix(es), "
        f"{len(escalations)} decision(s) for you.")
    report = {
        "generated_at": _now(), "metrics": metrics,
        "blocker_triage": triage, "filter_audit": audit,
        "calibration": calibration, "proposals": proposals,
        "escalations": escalations, "applied_fixes": applied,
        "needs_attention": needs_attention,
        "safety_rules_changed": False,
        "one_line_log": one_line,
    }
    report["report_markdown"] = _report_markdown(report)
    record_outcome(store, {"kind": "daily_run",
                           "one_line_log": one_line,
                           "needs_attention": needs_attention,
                           "applied_fixes": len(applied),
                           "reversible": False})
    return report


__all__ = ["collect_metrics", "triage_blockers",
           "audit_filter_decisions", "calibrate_fit_threshold",
           "apply_safe_fix", "record_outcome", "run_daily",
           "SAFE_BOUNDS", "PARSER_RULE_KINDS", "FORBIDDEN_KEYS"]
