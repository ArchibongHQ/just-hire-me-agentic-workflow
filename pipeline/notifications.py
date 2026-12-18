"""Submission-success notifications: format, deep link, quiet hours.

One alert per successful submission. The store keeps an outbox row
per evidence record (unique on evidence id), so a retry can never
notify twice. This module is the one place that turns a job plus its
immutable evidence into the message the user sees, builds the tracker
deep link, works out quiet-hours deferral, and posts the optional
webhook. Standard library only.

Message copy runs the mandatory writing gate (humanizer plus unslop,
banned dash count zero) before it is stored in the outbox. Facts stay
facts: company, role, route and the confirmation wording are copied
from the record, never rewritten into something smoother. The gate
runs on the assembled text and the tracker link is appended after,
so the link can never be mangled by a copy pass.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TIMEZONE = "Africa/Lagos"
DEFAULT_TRACKER_BASE_URL = "http://localhost:8766"
NOTIFICATION_CHANNELS = ("agent_chat", "webhook", "telegram")
# Dropped channel kept readable for old stored rows: it maps to
# agent chat on read, so nobody can pick a channel that is gone.
LEGACY_CHANNEL_MAP = {"whatsapp": "agent_chat"}
NOTIFICATION_STATUSES = ("pending", "sent", "suppressed", "failed")
# Evidence sources that describe history, not a live send happening
# now. They get a suppressed outbox row for audit and never alert.
HISTORICAL_SOURCES = ("backfill", "historical", "import", "demo",
                      "demo seed", "seed")

NOTIFICATION_DEFAULTS = {
    "enabled": True,
    "channel": "agent_chat",
    "webhook_url": "",
    "quiet_hours_start": None,
    "quiet_hours_end": None,
    "timezone": DEFAULT_TIMEZONE,
    "tracker_base_url": DEFAULT_TRACKER_BASE_URL,
}

_CONFIRMATION_LIMIT = 240
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _writing_pass(text):
    """Mandatory humanizer plus unslop pass, loaded by path.

    The pipeline package may be imported without the repo root on
    sys.path, so writing_gate is loaded from its file when a plain
    import fails. If it cannot load at all, the banned dash rewrite
    still runs here: a notification never ships with one.
    """
    try:
        from writing_gate import mandatory_writing_pass
    except Exception:
        try:
            import importlib.util
            from pathlib import Path
            path = Path(__file__).resolve().parent.parent / "writing_gate.py"
            spec = importlib.util.spec_from_file_location(
                "jaw_writing_gate", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            mandatory_writing_pass = module.mandatory_writing_pass
        except Exception:
            cleaned = (text or "").replace(chr(0x2014), "-") \
                .replace(chr(0x2013), "-")
            return {"text": cleaned, "passed": True}
    return mandatory_writing_pass(text, kind="digest")


# Fixed offsets for no-DST zones, used when the platform has no IANA
# tz database (stock Windows ships none and stdlib has no tzdata).
_FIXED_OFFSETS = {"Africa/Lagos": 1, "UTC": 0, "Etc/UTC": 0}


def resolve_timezone(name):
    """ZoneInfo for ``name``, falling back to Africa/Lagos, then UTC."""
    for candidate in (name, DEFAULT_TIMEZONE):
        if candidate:
            try:
                return ZoneInfo(str(candidate))
            except (ZoneInfoNotFoundError, ValueError, KeyError):
                if str(candidate) in _FIXED_OFFSETS:
                    return timezone(
                        timedelta(hours=_FIXED_OFFSETS[str(candidate)]))
                continue
    return timezone.utc


def parse_hhmm(value):
    """'HH:MM' to a time, None for blank, ValueError for anything else."""
    if value in (None, ""):
        return None
    match = _HHMM_RE.match(str(value).strip())
    if not match:
        raise ValueError(
            f"quiet hours must use 24h HH:MM, got {value!r}")
    return time(int(match.group(1)), int(match.group(2)))


def validate_notification_settings(data, current=None):
    """Merge and validate submission-alert settings. Returns a dict.

    Unknown keys are ignored. The channel is agent_chat (the agent
    sends each alert in chat), webhook (POST to webhook_url), or
    telegram (the linked bot sends it; see docs/telegram-alerts.md).
    A stored legacy whatsapp value maps to agent_chat on read.
    Quiet hours need both ends, in 24h HH:MM local time, and the two
    ends must differ. The timezone must be a real IANA name and the
    tracker base URL must be http or https.
    """
    merged = dict(NOTIFICATION_DEFAULTS)
    if isinstance(current, dict):
        merged.update({k: v for k, v in current.items()
                       if k in NOTIFICATION_DEFAULTS})
    if data is not None and not isinstance(data, dict):
        raise ValueError("notification settings must be an object")
    for key, value in dict(data or {}).items():
        if key in NOTIFICATION_DEFAULTS:
            merged[key] = value
    merged["enabled"] = merged.get("enabled") is True
    channel = str(merged.get("channel") or "agent_chat").strip().lower()
    channel = LEGACY_CHANNEL_MAP.get(channel, channel)
    if channel not in NOTIFICATION_CHANNELS:
        raise ValueError(
            f"notification channel must be one of "
            f"{NOTIFICATION_CHANNELS}, got {channel!r}")
    merged["channel"] = channel
    webhook_url = str(merged.get("webhook_url") or "").strip()
    if webhook_url and not webhook_url.lower().startswith(
            ("http://", "https://")):
        raise ValueError("webhook_url must start with http:// or https://")
    if channel == "webhook" and not webhook_url:
        raise ValueError(
            "channel webhook needs a webhook_url to post alerts to")
    merged["webhook_url"] = webhook_url
    start = parse_hhmm(merged.get("quiet_hours_start"))
    end = parse_hhmm(merged.get("quiet_hours_end"))
    if (start is None) != (end is None):
        raise ValueError(
            "quiet hours need both a start and an end, or neither")
    if start is not None and start == end:
        raise ValueError("quiet hours start and end must differ")
    merged["quiet_hours_start"] = start.strftime("%H:%M") if start else None
    merged["quiet_hours_end"] = end.strftime("%H:%M") if end else None
    tz_name = str(merged.get("timezone") or DEFAULT_TIMEZONE).strip()
    try:
        ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError, KeyError):
        # Missing tz database (stock Windows) is not an unknown name:
        # accept known fixed-offset zones, reject the rest.
        if tz_name not in _FIXED_OFFSETS:
            raise ValueError(f"unknown timezone: {tz_name!r}")
    merged["timezone"] = tz_name
    base_url = str(merged.get("tracker_base_url")
                   or DEFAULT_TRACKER_BASE_URL).strip().rstrip("/")
    if not base_url.lower().startswith(("http://", "https://")):
        raise ValueError(
            "tracker_base_url must start with http:// or https://")
    merged["tracker_base_url"] = base_url
    return merged


def tracker_deep_link(base_url, job_id, evidence_id=None):
    """Deep link to one submission on the tracker.

    Shape: {base}/tracker?job=<id>#evidence-<evidence_id>. The job
    param makes the tracker jump to the page holding that row; the
    fragment names the evidence panel to open. Without an evidence
    id the link still lands on the highlighted row.
    """
    base = str(base_url or DEFAULT_TRACKER_BASE_URL).strip().rstrip("/")
    link = f"{base}/tracker?job={int(job_id)}"
    if evidence_id is not None:
        link += f"#evidence-{int(evidence_id)}"
    return link


def _clean(value):
    return " ".join(str(value or "").split())


def _markdown_safe(value):
    return _clean(value).replace("[", "(").replace("]", ")")


def confirmation_summary(receipt, limit=_CONFIRMATION_LIMIT):
    """Confirmation wording, whitespace collapsed, cut at a word."""
    text = _clean(receipt)
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    return (cut or text[:limit]) + "..."


def _parse_stamp(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        stamp = value
    else:
        try:
            stamp = datetime.fromisoformat(
                str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def format_submitted_time(value, tz_name=DEFAULT_TIMEZONE):
    """Submitted time in the user's timezone, e.g. WAT for Lagos."""
    stamp = _parse_stamp(value)
    if stamp is None:
        return "time not recorded"
    zone = resolve_timezone(tz_name)
    local = stamp.astimezone(zone)
    name = getattr(zone, "key", str(tz_name or DEFAULT_TIMEZONE))
    abbrev = local.strftime("%Z")
    # Windows without tzdata falls back to a fixed offset whose
    # abbreviation is UTC+01:00. Lagos is WAT year round; say so.
    if name == "Africa/Lagos" and abbrev.startswith("UTC"):
        abbrev = "WAT"
    label = local.strftime("%d %b %Y, %H:%M") + f" {abbrev}"
    return f"{label} ({name})"


def _fit_label(job):
    score = job.get("fit_score")
    if isinstance(score, (int, float)):
        return f"{score:g}/100"
    fit = _clean(job.get("fit"))
    return fit or "not recorded"


def _location_label(job):
    location = _clean(job.get("location"))
    mode = _clean(job.get("work_mode"))
    if location and mode and mode.casefold() not in location.casefold():
        return f"{location} ({mode})"
    return location or mode or "not recorded"


def _route_label(job, evidence):
    route = _clean(evidence.get("apply_route")
                   or job.get("application_method"))
    if not route:
        return "not recorded"
    return route.replace("_", " ")


def format_submission_alert(job, evidence, base_url=None,
                            tz=DEFAULT_TIMEZONE):
    """Markdown alert for one successful submission.

    Company, role, location, submitted time in the user's timezone,
    route, fit, the confirmation summary, and a hyperlinked tracker
    deep link to this exact submission. One message per submission;
    alerts are never batched into a digest.
    """
    job = dict(job or {})
    evidence = dict(evidence or {})
    link = tracker_deep_link(base_url, job.get("id"),
                             evidence.get("id"))
    title = _markdown_safe(job.get("title") or job.get("role")
                           or "Role not recorded")
    company = _markdown_safe(job.get("company")
                             or "Company not recorded")
    submitted = evidence.get("submitted_at") or job.get("applied_at")
    lines = [
        f"**Application submitted: {title} at {company}**",
        f"- Location: {_markdown_safe(_location_label(job))}",
        f"- Submitted: {format_submitted_time(submitted, tz)}",
        f"- Route: {_markdown_safe(_route_label(job, evidence))}",
        f"- Fit: {_markdown_safe(_fit_label(job))}",
    ]
    summary = confirmation_summary(
        evidence.get("confirmation_receipt")
        or job.get("confirmation_text"))
    if summary:
        lines.append(
            f'- Confirmation: "{_markdown_safe(summary)}"')
    body = _writing_pass("\n".join(lines))["text"].rstrip()
    return f"{body}\n[View submission on tracker]({link})"


def build_notification_payload(job, evidence, base_url=None,
                               tz=DEFAULT_TIMEZONE, channel="agent_chat"):
    """Outbox payload: the formatted message plus its link and facts."""
    job = dict(job or {})
    evidence = dict(evidence or {})
    link = tracker_deep_link(base_url, job.get("id"),
                             evidence.get("id"))
    return {
        "kind": "submission_success",
        "channel": channel,
        "job_id": job.get("id"),
        "evidence_id": evidence.get("id"),
        "company": job.get("company"),
        "role": job.get("title") or job.get("role"),
        "location": _location_label(job),
        "submitted_at": evidence.get("submitted_at")
        or job.get("applied_at"),
        "timezone": tz or DEFAULT_TIMEZONE,
        "route": _route_label(job, evidence),
        "fit": _fit_label(job),
        "confirmation_summary": confirmation_summary(
            evidence.get("confirmation_receipt")
            or job.get("confirmation_text")),
        "tracker_url": link,
        "message": format_submission_alert(job, evidence, base_url, tz),
    }


def in_quiet_hours(moment, start, end):
    """True when local time ``moment`` sits inside quiet hours.

    ``start`` and ``end`` are time objects or HH:MM strings. A window
    that wraps midnight (22:00 to 07:00) works. The end minute itself
    is outside the window, so delivery resumes on the dot.
    """
    start_t = parse_hhmm(start) if isinstance(start, str) else start
    end_t = parse_hhmm(end) if isinstance(end, str) else end
    if start_t is None or end_t is None or start_t == end_t:
        return False
    local = moment.timetz().replace(tzinfo=None) \
        if isinstance(moment, datetime) else moment
    if start_t < end_t:
        return start_t <= local < end_t
    return local >= start_t or local < end_t


def quiet_hours_defer_until(now, start, end, tz_name=DEFAULT_TIMEZONE):
    """When a deferred alert may go out, or None if not in quiet hours.

    ``now`` is an aware datetime. Deferral never drops an alert: the
    outbox row stays pending with this time attached, and the drain
    picks it up once the window ends.
    """
    start_t = parse_hhmm(start) if isinstance(start, str) else start
    end_t = parse_hhmm(end) if isinstance(end, str) else end
    if start_t is None or end_t is None:
        return None
    zone = resolve_timezone(tz_name)
    local = now.astimezone(zone) if now.tzinfo else \
        now.replace(tzinfo=timezone.utc).astimezone(zone)
    if not in_quiet_hours(local, start_t, end_t):
        return None
    end_at = datetime.combine(local.date(), end_t, tzinfo=zone)
    if end_at <= local:
        end_at += timedelta(days=1)
    return end_at


def send_webhook(url, payload, timeout=10, opener=None):
    """POST one alert to the user's webhook. Stdlib urllib only.

    Returns {"ok": True, "status": <http status>} on a 2xx reply.
    Any failure returns {"ok": False, "error": ...} instead of
    raising, so the caller can keep the outbox row pending, count
    the attempt, and try again on the next drain. ``opener`` is a
    test seam: a callable taking (request, timeout) like
    urllib.request.urlopen.
    """
    if not str(url or "").lower().startswith(("http://", "https://")):
        return {"ok": False, "error": "webhook_url must be http or https"}
    message = ""
    if isinstance(payload, dict):
        message = str(payload.get("message") or "")
    body = json.dumps({"text": message, "notification": payload},
                      ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "User-Agent": "just-hire-me-notifications/0.6.0"})
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200) or 200)
    except urllib.error.HTTPError as exc:
        return {"ok": False, "status": exc.code,
                "error": f"webhook replied HTTP {exc.code}"}
    except Exception as exc:  # network down, DNS, timeout: stay pending
        return {"ok": False, "error": f"webhook send failed: {exc}"}
    if 200 <= status < 300:
        return {"ok": True, "status": status}
    return {"ok": False, "status": status,
            "error": f"webhook replied HTTP {status}"}
