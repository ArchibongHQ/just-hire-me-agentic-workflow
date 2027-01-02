#!/usr/bin/env python3
"""Standalone MCP server for Just Hire Me (Agentic Workflow).

Python 3.12, standard library only. No pip installs.
Transports: stdio (default) and Streamable HTTP (POST /mcp).
Protocol: MCP over JSON-RPC 2.0 (initialize, tools/list, tools/call, ping).

State lives in the sibling `jaw_state` package (../state/). This server
codes against that interface and adds an adapter layer so small naming
differences in stored dicts do not break tools.

Safety rules enforced here (see ../RULEBOOK.md and ../AGENT-MANUAL.md):
- User-only tools need user_token == env JAW_USER_TOKEN and
  user_initiated=true. If JAW_USER_TOKEN is unset they refuse everything.
  Refusals are logged as `approval_blocked` events.
- Tailoring refuses roles the user has not approved and
  country-restricted roles. Tailoring is add-only. The master CV
  file the user uploaded (PDF and/or DOCX twins) is the design:
  packets carry the exact tailored file built from it. PDF uploads
  by default (words edited inside the DOCX, converted to PDF,
  page count verified against the master; a conversion page
  mismatch falls back to the exact PDF master flagged or blocks);
  DOCX uploads only when the form asks for Word or DOCX only.
  Never a plain re-render. A text fallback is labelled and needs
  the user consent setting allow_text_fallback (default false).
- Sending refuses packets that fail the 16-item checklist.
- One agent per application. Every approved application creates its
  own dispatch task and agent record. Concurrency is governed by a
  CPU and load cap, the per-site cap is 5 starts per hour, and
  dispatched, running and queued are reported apart with wait
  reasons. Batch claiming is retired.
- Every submitted application records immutable evidence: CV and
  cover letter as sent, screening questions and answers, salary
  answer, apply route and URL, timestamp, confirmation receipt and
  the attempt chain. A submission with missing evidence is labelled
  incomplete with the missing fields named, never silently complete.
- Every successful submission notifies the user. Recording evidence
  with a confirmation receipt queues one alert in the notification
  outbox, unique on evidence id so retries never double-notify.
  The agent MUST drain the outbox after every submission batch
  (list_pending_notifications) and send each alert promptly in
  chat, one message per submission with its tracker deep link,
  then mark_notification_sent. Alerts are never batched away.
  Failed and discarded roles never notify as success, historical
  evidence is suppressed, and quiet hours defer, never drop.
- LinkedIn is hunt-only. Nothing is ever sent inside LinkedIn.
- Needs-handoff roles are discarded, not parked: a handoff outcome
  (CAPTCHA, login wall, needs_user) discards the role at once, out
  of every active queue, reason in the tracker and the digest,
  never resubmitted, never counted in sitting totals.
- Automatic applications: one Settings toggle, DEFAULT OFF, only
  the user turns it on (set_automatic_applications is user-only).
  ON, roles fitting the user's preset parameters auto-approve with
  parameter-match proof in the audit log, then auto-tailor and
  apply. Caps, the 16-item checklist, LinkedIn hunt-only, no
  duplicates and the CAPTCHA stop still apply. OFF, the manual
  approval guard is unchanged.
- Nothing is invented. Missing data is reported plainly.
- Six read-only extra tools (score_job_fit, evaluate_lead_quality,
  extract_lead_intel, get_pending_approvals, get_tracker_summary,
  ats_fetch) delegate to ../jaw_platform/mcp_extras.py. They never
  approve, send, or mutate state. If that package is missing they
  return status "unavailable" plainly instead of faking a result.
  ats_fetch makes no network call unless JAW_ATS_ALLOW_NETWORK=1.
- Proof ledger (Phase 1): claims trace to profile sources and
  start unreviewed; unreviewed claims never explain a role or feed
  fit. Matching is rules only, offline hash labelled, no model.
  Fit v2 surfacing never changes the stored fit score or fit bar.
- Seven read-only provider tools (provider_capabilities,
  top10_strong_fits, best_paying_jobs, salary_benchmark, find_execs,
  exec_posts, draft_exec_outreach) delegate to ../providers/service.py.
  They never approve, send, or mutate state; outreach is drafts only.
  Spend never stalls the hunt: a paid, quota-exhausted or unconnected
  provider pivots to the next free/default adapter, the result names
  the tier that served it, and skipped tiers are named plainly. When
  no tier can serve they return status "unavailable" with the connect
  link instead of faking a result. Budget caps come from the server
  environment only (JAW_PROVIDER_FREE_CREDIT_CAP and the paid caps,
  default zero); provider keys likewise, never from tool arguments.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

SERVER_NAME = "just-hire-me-agentic-workflow"
SERVER_VERSION = "0.19.3"
DEFAULT_PROTOCOL = "2024-11-05"
BATCH_LIMIT = 15
MAX_WORKERS = 5
CADENCE_MINUTES = 10
RATE_LIMIT_PER_SITE_PER_HOUR = 5
STUCK_AFTER_HOURS = 4

# Stock machine wording. Enforced in code (anti-sameness rule).
BANNED_PHRASES = [
    "delve", "leverage synergies", "synergy", "results-driven",
    "detail-oriented professional", "passionate about", "excited to apply",
    "i am writing to express my interest", "dynamic team player",
    "think outside the box", "proven track record", "fast-paced environment",
    "utilize", "facilitate", "in conclusion", "great question",
    "cutting-edge", "game-changer", "world-class", "best-in-class",
    "seamless", "robust solutions", "drive innovation", "spearheaded",
    "tapestry", "realm", "furthermore", "moreover", "additionally,",
    "it is important to note", "plays a crucial role", "crucial role",
]

# Keyword lexicon used by the deterministic tailoring stub. Agents may
# supply better packets through save_packet; this stub never calls an LLM.
KEYWORD_LEXICON = [
    "product management", "roadmap", "roadmapping", "user research",
    "a/b testing", "ab testing", "experimentation", "analytics", "sql",
    "python", "javascript", "typescript", "react", "api", "apis",
    "stakeholder management", "stakeholders", "prioritisation",
    "prioritization", "backlog", "sprint", "agile", "scrum", "kanban",
    "metrics", "kpi", "kpis", "okr", "okrs", "retention", "activation",
    "conversion", "onboarding", "growth", "pricing", "monetisation",
    "monetization", "payments", "fintech", "marketplace", "b2b", "b2c",
    "saas", "mobile", "ios", "android", "web", "data analysis",
    "dashboards", "funnel", "cohort", "segmentation", "wireframes",
    "prototyping", "figma", "jira", "notion", "crm", "salesforce",
    "hubspot", "customer interviews", "usability testing", "discovery",
    "delivery", "launch", "go-to-market", "positioning", "messaging",
    "competitive analysis", "market research", "requirements",
    "user stories", "acceptance criteria", "documentation", "training",
    "support", "operations", "automation", "ai", "machine learning",
    "llm", "prompt engineering", "workflow", "integration", "integrations",
    "security", "compliance", "accessibility", "localisation",
    "localization", "internationalisation", "remote", "distributed team",
    "cross-functional", "leadership", "mentoring", "hiring", "budget",
    "forecasting", "reporting", "excel", "google sheets", "tableau",
    "looker", "amplitude", "mixpanel", "segment", "hubspot",
]

STOPWORDS = set(
    "the and for with you your our are will this that from have has who "
    "work working team role job years year experience strong ability "
    "skills including etc within across into about their they them then "
    "than more most other such each all any can may should would".split()
)

USER_ONLY_TOOLS = {
    "approve_all_roles", "approve_all_packets", "set_job_status",
    "decide_packet", "override_fit", "promote_from_manual_browse",
    "update_packet", "set_automatic_applications",
    "set_allow_text_fallback",
}

# ACTION-API.md name -> tool name (snake_case). Documented in README too.
ACTION_NAME_MAP = {
    "approveallroles": "approve_all_roles",
    "approveallpackets": "approve_all_packets",
    "setjobstatus": "set_job_status",
    "decidepacket": "decide_packet",
    "overridefit": "override_fit",
    "promotefrommanualbrowse": "promote_from_manual_browse",
    "updatepacket": "update_packet",
    "getworkflowstate": "get_workflow_state",
    "listjobs": "list_jobs",
    "refreshdiscovery": "refresh_discovery",
    "refreshdigest": "refresh_digest",
    "savediscoveredjobs": "save_discovered_jobs",
    "savescanresults": "save_scan_results",
    "savejobdescription": "save_job_description",
    "saveexternalapplylink": "save_external_apply_link",
    "driveworkflow": "drive_workflow",
    "runautomationcycle": "run_automation_cycle",
    "preparepacket": "prepare_packet",
    "savepacket": "save_packet",
    "submitallready": "submit_all_ready",
    "requestsubmission": "request_submission",
    "checkstucksubmissions": "check_stuck_submissions",
    "savesubmissionresult": "save_submission_result",
    "refreshapplicationstatus": "refresh_application_status",
    "sendheartbeat": "send_heartbeat",
    "updateprofile": "update_profile",
    "importresumefile": "import_resume_file",
    "setmasterfile": "set_master_file",
    "getmasterfilestatus": "get_master_file_status",
    "downloadmasterfile": "download_master_file",
    "getpacketfile": "get_packet_file",
    "setallowtextfallback": "set_allow_text_fallback",
    "setmastercoverletter": "set_master_cover_letter",
    "getmastercoverletter": "get_master_cover_letter",
    "setformfillingguide": "set_form_filling_guide",
    "getformfillingguide": "get_form_filling_guide",
    "setapplicationdetails": "set_application_details",
    "updatetrackerrow": "update_tracker_row",
    "scorejobfit": "score_job_fit",
    "evaluateleadquality": "evaluate_lead_quality",
    "extractleadintel": "extract_lead_intel",
    "getpendingapprovals": "get_pending_approvals",
    "gettrackersummary": "get_tracker_summary",
    "atsfetch": "ats_fetch",
    "providercapabilities": "provider_capabilities",
    "top10strongfits": "top10_strong_fits",
    "bestpayingjobs": "best_paying_jobs",
    "salarybenchmark": "salary_benchmark",
    "findexecs": "find_execs",
    "execposts": "exec_posts",
    "draftexecoutreach": "draft_exec_outreach",
    "selfimprovereport": "self_improve_report",
    "selfimproverun": "self_improve_run",
    "selfimprovecalibrate": "self_improve_calibrate",
    "selfimproveaudit": "self_improve_audit",
    "getautomaticaapplications": "get_automatic_applications",
    "setautomaticaapplications": "set_automatic_applications",
    "evaluateautomaticaapplication": "evaluate_automatic_application",
    "discardhandoffrole": "discard_handoff_role",
    "listpendingnotifications": "list_pending_notifications",
    "marknotificationsent": "mark_notification_sent",
    "getnotificationsettings": "get_notification_settings",
    "updatenotificationsettings": "update_notification_settings",
    "gateexplain": "gate_explain",
    "sourcediagnostics": "source_diagnostics",
    "cadencestatus": "cadence_status",
    "ledgeringest": "ledger_ingest",
    "ledgerupsertclaim": "ledger_upsert_claim",
    "ledgerlink": "ledger_link",
    "ledgerquery": "ledger_query",
    "ledgerexplainrole": "ledger_explain_role",
    "ledgerprofile": "ledger_profile",
    "ledgerdeletesource": "ledger_delete_source",
    "ledgerbackfillmaster": "ledger_backfill_master",
    "recordfitfeedback": "record_fit_feedback",
    "artifactgenerate": "artifact_generate",
    "artifactlist": "artifact_list",
    "runreachsweep": "run_reach_sweep",
    "recordsweeppresence": "record_sweep_presence",
    "detectclosedroles": "detect_closed_roles",
    "profileingest": "profile_ingest",
    "onboardingrun": "onboarding_run",
    "sourcecalibration": "source_calibration",
    "dashboardkpis": "dashboard_kpis",
    "activitystream": "activity_stream",
    "claimsgraph": "claims_graph",
    "providerroutingstatus": "provider_routing_status",
    "deltadigest": "delta_digest",
    "followupqueue": "followup_queue",
    "transitionlog": "transition_log",
}


class ToolError(Exception):
    """Plain, final-for-this-run tool error."""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_now() -> str:
    return now_utc().isoformat()


def parse_dt(value):
    """Parse an ISO date/datetime string. Return aware datetime or None."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d %b %Y", "%B %d, %Y"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def first(d: dict, *keys, default=None):
    for key in keys:
        if isinstance(d, dict) and d.get(key) not in (None, ""):
            return d[key]
    return default


def as_dict(value) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def as_list(value) -> list:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except json.JSONDecodeError:
            return [v.strip() for v in value.split(",") if v.strip()]
    return []


def ring_for(posted_at, now=None):
    """Freshness ring from the real posting date. None means over 30 days."""
    dt = parse_dt(posted_at)
    if dt is None:
        return "unknown"
    age = (now or now_utc()) - dt
    if age < timedelta(hours=24):
        return "ring1"
    if age <= timedelta(days=7):
        return "ring2"
    if age <= timedelta(days=30):
        return "ring3"
    return None  # stale: over 30 days, dropped


def canonical_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlparse(str(url).strip())
    host = (parsed.netloc or "").lower().removeprefix("www.")
    path = (parsed.path or "").rstrip("/")
    return f"{host}{path}".lower()


def _yc_module():
    return _pipeline_module("yc_exception")


def yc_exception_evidence(ctx, job):
    """Labelled YC no-date exception evidence for a job, or None.

    Recorded evidence is revalidated; otherwise the exception is
    computed from the user's configured preferred titles. This is
    the only path that lifts the missing-date hold, and it lifts
    nothing else.
    """
    module = _yc_module()
    recorded = module.recorded_exception(job)
    if recorded:
        return recorded
    if ctx is None:
        return None
    return module.exception_for(job, ctx.preferred_titles())


def is_linkedin(url: str) -> bool:
    return "linkedin.com" in (url or "").lower()


def domain_of(url: str) -> str:
    return (urlparse(url or "").netloc or "").lower().removeprefix("www.")


# --------------------------------------------------------------------------
# State store loading + adapter
# --------------------------------------------------------------------------

def load_store_class():
    """Import jaw_state.Store from ../state, JAW_STATE_PATH, or sys.path."""
    candidates = []
    env_path = os.environ.get("JAW_STATE_PATH")
    if env_path:
        candidates.append(Path(os.path.expandvars(env_path)).expanduser())
    here = Path(__file__).resolve().parent
    candidates.append(here.parent / "state")
    candidates.append(here / "state")
    for cand in candidates:
        if (cand / "jaw_state").exists() or (cand / "jaw_state.py").exists():
            if str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
            break
    try:
        import jaw_state  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "jaw_state package not found. Expected it in ../state/ "
            "(or set JAW_STATE_PATH to the folder that contains it). "
            f"Import error: {exc}"
        ) from exc
    return jaw_state.Store


# Logical stages this server reasons in, mapped to the store model:
# job status is pending/approved/skipped/filtered/applied and the finer
# stage lives in workflow_stage.
LOGICAL_TO_STORE = {
    "awaiting_approval": ("pending", "awaiting_approval"),
    "manual_browse": ("pending", "manual_browse"),
    "pending": ("pending", "awaiting_approval"),
    "approved": ("approved", "approved"),
    "ready_to_submit": ("approved", "ready_to_submit"),
    "submitting": ("approved", "submitting"),
    "blocked": ("approved", "blocked"),
    "failed": ("approved", "failed"),
    "skipped": ("skipped", "skipped"),
    "filtered": ("filtered", "filtered"),
    "applied": ("applied", "applied"),
    "discarded": ("discarded", "discarded"),
    "needs_handoff": ("discarded", "discarded"),
}
RING_ORDER = {"ring1": 0, "ring2": 1, "ring3": 2, "unknown": 3, "stale": 4}
FIELD_ALIASES = {
    "confirmation": "confirmation_text",
    "retry_count": "submission_retry_count",
    "proof_link": "proof_url",
    "promoted_from_manual_browse": "promoted_from_manual",
    "submission_reason": "blocked_reason",
    "description": "job_description",
    "posted_at": "date_posted",
    "external_apply_url": "apply_url",
}


def normalise_ring(value):
    if value in (1, "1", "ring1"):
        return "ring1"
    if value in (2, "2", "ring2"):
        return "ring2"
    if value in (3, "3", "ring3"):
        return "ring3"
    return str(value) if value else "unknown"


def translate_job_for_store(job: dict) -> dict:
    data = {}
    for key, value in dict(job).items():
        if key in ("id", "created_at", "updated_at", "packets",
                   "approved_by_user", "approved_at", "message_id",
                   "external_apply_not_found", "apply_note",
                   "eligibility_overruled", "fit_overridden",
                   "salary_asked", "knockout_questions",
                   "knockout_answers", "auto_approved",
                   "whitelist_keyword",
                   "blacklist_keyword", "badge_evidence"):
            continue
        data[FIELD_ALIASES.get(key, key)] = value
    if job.get("whitelist_keyword") is not None:
        data["whitelist_match"] = job["whitelist_keyword"]
    if job.get("blacklist_keyword") is not None:
        data["blacklist_match"] = job["blacklist_keyword"]
    status = data.get("status")
    if status in LOGICAL_TO_STORE:
        store_status, stage = LOGICAL_TO_STORE[status]
        data["status"] = store_status
        # A store-level status round trip must not demote a finer
        # stage: updating tracker fields on a ready role used to
        # reset it to approved and out of the submit queue.
        finer = {"approved": ("ready_to_submit", "submitting",
                              "blocked", "failed"),
                 "pending": ("awaiting_approval", "manual_browse")}
        if data.get("workflow_stage") not in finer.get(status, ()):
            data["workflow_stage"] = stage
    if data.get("ring") is not None:
        data["ring"] = normalise_ring(data["ring"])
    return data


class StoreAdapter:
    """Normalises the sibling store interface.

    Known interface: Store(path), init_db(), get_setting/set_setting,
    save_job(dict)->id, get_job(id), list_jobs(status, ring),
    set_job_status(id, status, decided_by), save_packet(dict)->id,
    get_packet(id), list_packets(job_id, status),
    save_checklist_result(packet_id, items), latest_checklist(packet_id),
    add_event(type, message, job_id), list_events(limit),
    get_cursor/set_cursor, add_referral/list_referrals,
    export_json/import_json, seed_defaults().
    Optional richer methods (update_job, update_packet) are used when present.
    """

    def __init__(self, store):
        self.store = store
        for method in ("init_db", "seed_defaults"):
            fn = getattr(store, method, None)
            if callable(fn):
                try:
                    fn()
                except TypeError:
                    pass

    # -- settings ---------------------------------------------------------
    def get_setting(self, key, default=None):
        fn = self.store.get_setting
        for args in ((key, default), (key,)):
            try:
                value = fn(*args)
                return default if value is None else value
            except TypeError:
                continue
        return default

    def set_setting(self, key, value):
        return self.store.set_setting(key, value)

    # -- jobs -------------------------------------------------------------
    def save_job(self, job: dict):
        result = self.store.save_job(translate_job_for_store(job))
        return int(result)

    def get_job(self, job_id):
        job = self.store.get_job(job_id)
        return dict(job) if job else None

    def list_jobs(self, status=None, ring=None):
        fn = self.store.list_jobs
        for args in ((), (None, None)):
            try:
                rows = fn(*args)
                break
            except TypeError:
                continue
        else:
            rows = []
        jobs = [dict(r) for r in (rows or [])]
        if status is not None:
            jobs = [j for j in jobs if job_status(j) == status]
        if ring is not None:
            jobs = [j for j in jobs
                    if normalise_ring(j.get("ring")) == normalise_ring(ring)]
        return jobs

    def set_job_status(self, job_id, status, decided_by="automation"):
        store_status, stage = LOGICAL_TO_STORE.get(
            status, (status, status))
        if status in ("ready_to_submit", "submitting", "blocked",
                      "failed"):
            # Stage-only move on an already user-approved role. Do not
            # re-decide approval; automation must never approve.
            return self.store.update_job(job_id, workflow_stage=stage)
        result = self.store.set_job_status(job_id, store_status,
                                           decided_by)
        # Record the finer stage alongside the store status.
        try:
            self.store.update_job(job_id, workflow_stage=stage)
        except Exception:
            pass
        return result

    def update_job(self, job: dict):
        """Persist field changes. Prefer a real update; else save_job merge."""
        data = translate_job_for_store(job)
        fn = getattr(self.store, "update_job", None)
        if callable(fn) and job.get("id") is not None:
            return fn(job["id"], **data)
        merged = dict(data)
        if job.get("id") is not None:
            merged["id"] = job["id"]
        return int(self.store.save_job(merged))

    # -- packets ----------------------------------------------------------
    def save_packet(self, packet: dict):
        data = dict(packet)
        if data.get("supported_keywords") is not None:
            data.setdefault("keywords_matched", data["supported_keywords"])
        if data.get("missing_keywords") is not None:
            data.setdefault("keywords_missing", data["missing_keywords"])
        if data.get("keyword_coverage_percent") is not None:
            data.setdefault("ats_score", data["keyword_coverage_percent"])
        return int(self.store.save_packet(data))

    def get_packet(self, packet_id):
        packet = self.store.get_packet(packet_id)
        return dict(packet) if packet else None

    def list_packets(self, job_id=None, status=None):
        fn = self.store.list_packets
        for args in ((job_id, status), (job_id,), ()):
            try:
                rows = fn(*args)
                break
            except TypeError:
                continue
        else:
            rows = []
        packets = [dict(r) for r in (rows or [])]
        if job_id is not None:
            packets = [p for p in packets
                       if str(first(p, "job_id", "role_id")) == str(job_id)]
        if status is not None:
            packets = [p for p in packets if packet_status(p) == status]
        return packets

    def update_packet(self, packet: dict):
        fn = getattr(self.store, "update_packet", None)
        if callable(fn):
            try:
                return fn(packet)
            except TypeError:
                return fn(packet.get("id"), packet)
        return self.store.save_packet(packet)

    # -- checklist / events / cursor --------------------------------------
    def save_checklist(self, packet_id, items):
        try:
            return self.store.save_checklist_result(packet_id, items)
        except TypeError:
            return self.store.save_checklist_result(packet_id, json.dumps(items))

    def latest_checklist(self, packet_id):
        fn = getattr(self.store, "latest_checklist", None)
        if not callable(fn):
            return None
        result = fn(packet_id)
        if isinstance(result, dict):
            return as_list(first(result, "items", "checklist", default=result))
        return as_list(result)

    def add_event(self, event_type, message, job_id=None, metadata=None):
        fn = self.store.add_event
        attempts = [(event_type, message, job_id, metadata),
                    (event_type, message, job_id),
                    (event_type, message)]
        for args in attempts:
            try:
                return fn(*args)
            except TypeError:
                continue

    def discard_job(self, job_id, reason="", source="handoff"):
        fn = getattr(self.store, "discard_job", None)
        if not callable(fn):
            raise ToolError(
                "the state store cannot discard roles; update it "
                "before recording handoff outcomes")
        return dict(fn(job_id, reason, source))

    def approve_job_automatic(self, job_id, audit):
        fn = getattr(self.store, "approve_job_automatic", None)
        if not callable(fn):
            raise ToolError(
                "the state store cannot record automatic approvals "
                "with audit proof; nothing was approved")
        return dict(fn(job_id, audit))

    def list_events(self, limit=50):
        fn = self.store.list_events
        for args in ((limit,), ()):
            try:
                rows = fn(*args)
                break
            except TypeError:
                continue
        else:
            rows = []
        return [dict(r) if isinstance(r, dict) else {"message": str(r)}
                for r in (rows or [])][:limit]

    def list_referrals(self):
        fn = getattr(self.store, "list_referrals", None)
        if not callable(fn):
            return []
        try:
            return [dict(r) for r in (fn() or [])]
        except TypeError:
            return []

    def get_salary_benchmark(self):
        fn = getattr(self.store, "get_salary_benchmark", None)
        if not callable(fn):
            return []
        try:
            return [dict(r) for r in (fn() or [])]
        except TypeError:
            return []

    def get_cursor(self, name="drive_workflow", default=None):
        fn = getattr(self.store, "get_cursor", None)
        if not callable(fn):
            return default
        for args in ((name,), ()):
            try:
                value = fn(*args)
                break
            except TypeError:
                continue
        else:
            return default
        if isinstance(value, dict):
            return value.get(name, value.get("value", default))
        return default if value is None else value

    def set_cursor(self, name, value):
        fn = getattr(self.store, "set_cursor", None)
        if not callable(fn):
            return
        for args in ((name, value), (value,)):
            try:
                return fn(*args)
            except TypeError:
                continue


# Field accessors tolerant of naming variants in stored dicts.
def job_status(job: dict) -> str:
    """Logical stage: workflow_stage when set, else the store status."""
    stage = str(job.get("workflow_stage") or "")
    if stage in LOGICAL_TO_STORE:
        return stage
    status = str(first(job, "status", "state", default="") or "")
    if status == "pending":
        ring = normalise_ring(job.get("ring"))
        if ring in ("ring3", "unknown") and not job.get(
                "promoted_from_manual") and not (
                ring == "unknown"
                and yc_exception_evidence(None, job)):
            return "manual_browse"
        return "awaiting_approval"
    return status


def is_discarded(job: dict) -> bool:
    return (job_status(job) == "discarded"
            or str(job.get("status") or "") == "discarded"
            or bool(job.get("discarded_at")))


def packet_status(packet: dict) -> str:
    return str(first(packet, "status", "stage", "state", default="") or "")


def job_title(job): return str(first(job, "title", "role", "job_title", default="") or "")
def job_company(job): return str(first(job, "company", "company_name", default="") or "")
def job_url(job): return str(first(job, "apply_url", "url", "canonical_url", "link", default="") or "")
def packet_resume(p): return str(first(p, "tailored_resume", "resume", "resume_text", default="") or "")
def packet_cover(p): return str(first(p, "cover_letter", "cover", default="") or "")


# --------------------------------------------------------------------------
# Eligibility, keyword lists, fit
# --------------------------------------------------------------------------

def _filters_module():
    """Load scoring.filters (evidence-based filter rules, v0.6.0)."""
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from scoring import filters
    return filters


def eligibility_evidence_for(text, home_country="", regions=(),
                             location=""):
    return _filters_module().eligibility_evidence(
        text, home_country=home_country, regions=regions,
        location=location)


def tag_eligibility(text: str, home_country: str = "",
                    regions=(), location: str = "") -> str:
    """Tag from real posting evidence. Never guess: unclear stays
    unclear, and country_restricted needs explicit restriction
    evidence naming a place outside home and regions."""
    return eligibility_evidence_for(
        text, home_country, regions, location)["tag"]


def match_keyword_list(job: dict, keywords, kind="blacklist") -> str:
    """Exact-phrase match on word boundaries (v0.6.0).

    Whitelist counts in the title only. Blacklist counts in title
    and company, then the description with negated mentions
    ignored, so "no gambling clients" never blacklists a legit
    role and a description mention never promotes a wrong role.
    """
    title = job_title(job)
    if kind == "blacklist":
        title = title + " " + job_company(job)
    desc = str(first(job, "description", "job_description",
                     default="") or "")
    return _filters_module().keyword_match(title, desc, keywords,
                                           kind=kind)


def banned_phrases_in(text: str):
    return _pipeline_module("checklist_checks").banned_phrases_precise(
        text, BANNED_PHRASES)


def _writing_pass(text, kind="prose", master=None, voice_sample=None):
    """Mandatory humanizer plus unslop pass. Banned dash counts zero.

    voice_sample is the user writing sample (2 to 3 paragraphs) for
    voice matching. It never overrides the banned dash rule and no
    detector outcome is promised."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master,
                                  voice_sample=voice_sample)


def _pipeline_module(name):
    """Load a pipeline module by path, without package side effects.

    Modules load under a stub package so relative imports between
    pipeline modules (auto_apply -> consent, handoff_discard)
    resolve, while pipeline/__init__ itself never runs here.
    """
    import importlib.util
    import types
    root = Path(__file__).resolve().parents[1]
    package = sys.modules.get("jaw_pipeline")
    if package is None:
        package = types.ModuleType("jaw_pipeline")
        package.__path__ = [str(root / "pipeline")]
        sys.modules["jaw_pipeline"] = package
    full_name = f"jaw_pipeline.{name}"
    if full_name in sys.modules:
        return sys.modules[full_name]
    path = root / "pipeline" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(full_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[full_name] = module
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------
# Deterministic add-only tailoring stub (no LLM call)
# --------------------------------------------------------------------------

def jd_keywords(description: str):
    low = (description or "").lower()
    found = []
    for kw in KEYWORD_LEXICON:
        if re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", low):
            if kw not in found:
                found.append(kw)
    return found


def keyword_supported(keyword: str, master: str) -> bool:
    """Supported only if the master resume truly backs it.

    Exact phrase in master, or every content word of the phrase in master.
    """
    low = (master or "").lower()
    if keyword.lower() in low:
        return True
    words = [w for w in re.findall(r"[a-z0-9]+", keyword.lower())
             if w not in STOPWORDS and len(w) > 2]
    return bool(words) and all(
        re.search(r"(?<![a-z0-9])" + re.escape(w) + r"s?(?![a-z0-9])", low)
        for w in words)


def requirement_evidence_map(description: str, master: str):
    master_lines = [ln.strip(" -*•\t") for ln in (master or "").splitlines()
                    if ln.strip()]
    requirements = []
    for raw in re.split(r"[\n•·;]+", description or ""):
        line = raw.strip(" -*\t")
        if len(line) < 25 or len(line) > 300:
            continue
        if re.search(r"\b(experience|knowledge|skills?|ability|familiar|"
                     r"proficien|background|track record|years|degree|"
                     r"understanding|expertise)\b", line, re.I):
            requirements.append(line)
        if len(requirements) >= 12:
            break
    if not requirements:
        for kw in jd_keywords(description)[:8]:
            requirements.append(f"Experience with {kw}")
    result = []
    for req in requirements:
        req_words = {w for w in re.findall(r"[a-z0-9]+", req.lower())
                     if w not in STOPWORDS and len(w) > 3}
        best, best_overlap = "", 0
        for line in master_lines:
            overlap = len(req_words & set(re.findall(r"[a-z0-9]+", line.lower())))
            if overlap > best_overlap:
                best, best_overlap = line, overlap
        if best and best_overlap >= 2:
            result.append({"requirement": req, "status": "Evidence found",
                           "evidence": best})
        else:
            result.append({"requirement": req, "status": "Evidence not found",
                           "evidence": ""})
    return result


def master_specifics(master: str, limit=3):
    lines = [ln.strip(" -*•▪·\t") for ln in (master or "").splitlines() if ln.strip()]
    numbered = [ln for ln in lines if re.search(r"\d", ln) and len(ln) > 20]
    return numbered[:limit]


def _cover_letter_module():
    """Canonical cover-letter builder/checker from the writing package.

    Same loader pattern as pipeline/email_apply.py and
    pipeline/checklist_checks.py. Returns None when the writing
    package cannot be loaded; callers fail closed, never fall back
    to a pitch fragment.
    """
    try:
        from jaw_writing import cover_letter
        return cover_letter
    except ImportError:
        writing_dir = str(Path(__file__).resolve().parents[1] / "writing")
        if writing_dir not in sys.path:
            sys.path.insert(0, writing_dir)
        try:
            from jaw_writing import cover_letter
            return cover_letter
        except ImportError:
            return None


def _master_file_module():
    """Master CV file preservation module, loaded by path.

    Returns None when the writing package is missing; callers fail
    closed on file tailoring rather than re-rendering from text."""
    import importlib.util
    path = (Path(__file__).resolve().parents[1] / "writing"
            / "jaw_writing" / "master_file.py")
    if not path.exists():
        return None
    name = "jaw_master_file"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _masters_with_content(ctx):
    store = ctx.db.store
    fn = getattr(store, "list_master_files", None)
    if not callable(fn):
        return {}
    files = fn(include_content=True) or {}
    return {fmt: meta for fmt, meta in files.items() if meta}


def _packet_file_public(meta):
    if not meta:
        return None
    return {k: v for k, v in dict(meta).items()
            if k not in ("data", "content")}


def build_and_store_packet_file(ctx, job, packet, fields):
    """Build the exact CV file this packet uploads and store it.

    Words are edited inside the DOCX master, or the PDF master bytes
    go up unchanged with the flag. Agent-supplied file metadata
    (cv_file) is recorded as supplied and gated by lineage; its
    bytes are stored when content_base64 rides along. Nothing here
    re-renders a formatted master from text."""
    store = ctx.db.store
    save = getattr(store, "save_packet_file", None)
    if not callable(save) or not packet.get("id"):
        return None
    supplied = fields.get("cv_file") if isinstance(
        fields.get("cv_file"), dict) else None
    if supplied:
        meta = {
            "filename": supplied.get("filename"),
            "format": str(supplied.get("format") or "").lower()
                .lstrip("."),
            "source": supplied.get("source")
                or "agent_supplied_file",
            "sha256": supplied.get("sha256"),
            "master_format": supplied.get("master_format"),
            "master_sha256": supplied.get("master_sha256"),
            "size_bytes": supplied.get("size_bytes") or 0,
            "page_count": supplied.get("page_count"),
            "headings": as_list(supplied.get("headings")),
            "proof": as_dict(supplied.get("proof")),
            "flags": as_list(supplied.get("flags")),
        }
        content = None
        if supplied.get("content_base64"):
            content = base64.b64decode(supplied["content_base64"])
        return _packet_file_public(
            save(packet["id"], job.get("id"), meta, content))
    module = _master_file_module()
    if module is None:
        meta = {"filename": None, "format": None,
                "source": "no_master_file", "sha256": None,
                "master_format": None, "master_sha256": None,
                "size_bytes": 0, "page_count": None, "headings": [],
                "proof": {"method": "unavailable"},
                "flags": ["master file module unavailable; packet "
                          "file not built, nothing re-rendered"]}
        return _packet_file_public(
            save(packet["id"], job.get("id"), meta, None))
    profile = ctx.profile()
    name = str(first(profile, "full_name", "name", default="")
               or "").strip()
    if not name:
        name = " ".join(str(profile.get(k) or "").strip()
                        for k in ("first_name", "last_name")).strip()
    accepted = (fields.get("accepted_cv_formats")
                or job.get("accepted_cv_formats")
                or job.get("cv_formats"))
    built = module.build_packet_file(
        _masters_with_content(ctx),
        keywords=as_list(fields.get("added_keywords")),
        candidate_name=name,
        role_title=job_title(job),
        accepted_formats=as_list(accepted) if accepted else None,
        allow_text_fallback=ctx.allow_text_fallback(),
        tailored_text=packet_resume(packet))
    meta = {k: built.get(k) for k in (
        "filename", "format", "source", "sha256", "master_format",
        "master_sha256", "size_bytes", "page_count", "headings",
        "proof", "flags")}
    meta["keywords_in_file"] = built.get("keywords_in_file") or []
    meta["keywords_for_cover_letter"] = (
        built.get("keywords_for_cover_letter") or [])
    meta["upload_instruction"] = built.get("upload_instruction")
    stored = save(packet["id"], job.get("id"), meta, built.get("data"))
    public = _packet_file_public(stored)
    public["keywords_in_file"] = meta["keywords_in_file"]
    public["keywords_for_cover_letter"] = (
        meta["keywords_for_cover_letter"])
    public["upload_instruction"] = meta["upload_instruction"]
    return public


def _today_wat():
    """Today in Nigerian time (WAT, Africa/Lagos), for the letter date."""
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Africa/Lagos")).date()
    except Exception:  # no tzdata: WAT is UTC+1 year round
        return datetime.now(timezone(timedelta(hours=1))).date()


def _jd_matched_specifics(master: str, job: dict, added_keywords,
                          limit=2):
    """Master specifics as wins, best JD match first, at most `limit`.

    Candidates are the numbered master lines (same pool as
    master_specifics). Ranking is word overlap with the job title and
    description, with a bonus for supported JD keywords the line
    carries. Original master order breaks ties, so the pick is
    deterministic. Contact/header lines never become wins.
    """
    # Rejoin wrapped master lines first: a line ending in a hyphen or
    # a comma, or followed by a lowercase continuation, is one fact
    # split by PDF/text extraction, not two.
    lines = []
    prev_hyphen = False
    for raw in (master or "").splitlines():
        line = re.sub(r"\s+", " ", raw.strip(" -*•▪·\t")).strip()
        if not line:
            continue
        if lines and (prev_hyphen or lines[-1].endswith(",")
                      or (line[:1].islower()
                          and not lines[-1].endswith((".", "!", "?", ":", ";")))):
            # Hyphen wrap: the stripped line lost the trailing
            # hyphen; put it back between the halves, no space.
            lines[-1] += ("-" if prev_hyphen else " ") + line
        else:
            lines.append(line)
        prev_hyphen = raw.rstrip().endswith("-")
    candidates = []
    for line in lines:
        # A win needs a number that is a result, not only a date:
        # strip years and month names, then require a digit left.
        undated = re.sub(
            r"\b(?:19|20)\d{2}\b|\b(?:January|February|March|April|May|"
            r"June|July|August|September|October|November|December)\b",
            " ", line, flags=re.I)
        if not (re.search(r"\d", undated) and len(line) > 20):
            continue
        if "@" in line or "linkedin.com" in line.lower():
            continue
        if line.count("|") >= 2:  # skills/contact separator rows
            continue
        if "years of experience" in line.lower():
            continue  # profile summary, not a win
        if line not in candidates:
            candidates.append(line)
    description = str(first(job, "description", "job_description",
                            default="") or "")
    jd_words = {w for w in re.findall(
        r"[a-z0-9]+", f"{job_title(job)} {description}".lower())
        if w not in STOPWORDS and len(w) > 2}
    keyword_words = {w for kw in (added_keywords or [])
                     for w in re.findall(r"[a-z0-9]+", str(kw).lower())
                     if w not in STOPWORDS and len(w) > 2}

    def score(indexed):
        index, line = indexed
        words = set(re.findall(r"[a-z0-9]+", line.lower()))
        # JD overlap first; a long line is a weaker win paragraph.
        length_penalty = max(0, len(line.split()) - 40) // 10
        return (-(len(words & jd_words)
                  + 2 * len(words & keyword_words)) + length_penalty,
                index)

    ranked = [line for _, line in sorted(enumerate(candidates), key=score)]
    return ranked[:limit]


def _win_paragraph(specific: str, frame: str) -> str:
    """One master specific as a win paragraph.

    The fact is kept as written in the master; a plain frame puts it
    in the letter's own words, so the win is never a verbatim resume
    line. Banned dashes become plain hyphens. A specific longer than
    the writing item's sentence limit is split at a clause boundary
    into shorter sentences, words unchanged.
    """
    text = re.sub(r"\s+", " ", str(specific or "")).strip()
    for dash in (chr(0x2014), chr(0x2013)):
        text = text.replace(dash, "-")
    text = text.rstrip(".")
    sentences = [f"{frame}: {text}."]
    split = []
    for sentence in sentences:
        while len(sentence.split()) > 34:  # writing item limit is 35
            words = sentence.split()
            # Prefer a semicolon clause, then ", and", then any comma,
            # nearest the middle, so both halves stay whole clauses.
            cut = None
            for marks in ((";",), (",",)):
                options = [i for i in range(8, len(words) - 4)
                           if words[i].endswith(marks)
                           and (marks == (";",)
                                or words[i + 1].lower() == "and"
                                or cut is None)]
                if marks == (",",):
                    and_options = [i for i in options
                                   if words[i + 1].lower() == "and"]
                    options = and_options or options
                if options:
                    cut = min(options,
                              key=lambda i: abs(i - len(words) // 2))
                    break
            if cut is None:
                break
            head = " ".join(words[:cut + 1]).rstrip(";,") + "."
            tail = " ".join(words[cut + 1:])
            tail = tail[0].upper() + tail[1:] if tail else tail
            split.append(head)
            sentence = tail
        split.append(sentence)
    return " ".join(split)


def build_cover_letter(job: dict, profile: dict, master: str,
                       added_keywords) -> str:
    """Full cover letter from the writing package builder.

    Header with profile name and contact details, date today in WAT,
    company and position lines, greeting naming the hiring contact
    when the job records one (else Dear Hiring Manager), opening
    naming role and company, at most two JD-matched master specifics
    as wins, closing with thanks, reiterated interest and an
    interview invite, Sincerely sign-off and Resume Encl. There is
    no pitch-fragment form; a missing writing package fails closed.
    """
    module = _cover_letter_module()
    if module is None:
        raise ToolError(
            "cover letter builder unavailable (writing package not "
            "found); refusing to draft a pitch fragment")
    job = job or {}
    profile = profile or {}
    company = job_company(job) or "your company"
    title = job_title(job) or "this role"
    name = str(first(profile, "full_name", "name", default="") or "").strip()
    if not name:
        name = " ".join(str(profile.get(k) or "").strip()
                        for k in ("first_name", "last_name")).strip()
    letter_profile = {
        "full_name": name,
        "email": first(profile, "email", "contact_email", default=""),
        "phone": profile.get("phone") or "",
        "location": profile.get("location") or "",
        "linkedin": first(profile, "linkedin", "linkedin_url",
                          default=""),
        "website": first(profile, "website", "portfolio_url",
                         default=""),
    }
    manager = str(first(job, "hiring_manager", "recipient_name",
                        "contact_name", default="") or "").strip()
    letter_job = {
        "company": company,
        "title": title,
        "hiring_manager": manager,
        "salary_asked": bool(job.get("salary_asked")),
    }
    for key in ("jd_subject", "subject_line", "email_subject",
                "dictated_subject", "referral", "referred_by"):
        if job.get(key):
            letter_job[key] = job[key]
    frames = ["One result that fits this role",
              "A second result that fits this role"]
    specifics = _jd_matched_specifics(master, job, added_keywords, 2)
    wins = [_win_paragraph(spec, frames[i])
            for i, spec in enumerate(specifics)]
    skills = [str(k) for k in (added_keywords or [])[:6] if str(k).strip()]
    if wins and skills:
        wins[-1] += (" The parts of my background closest to this "
                     f"role: {', '.join(skills)}.")
    opening_reason = None
    if skills:
        opening_reason = (f"the role calls for {', '.join(skills[:3])}, "
                          "and my work has centred on exactly that")
    letter = module.build_cover_letter(
        {}, letter_profile, letter_job,
        date_value=_today_wat(), wins=wins or None,
        opening_reason=opening_reason,
        salary_asked=bool(job.get("salary_asked")),
        salary_line=job.get("salary_line"),
        resume_text=master)
    return letter["text"].strip()


def tailor_packet(job: dict, profile: dict, master: str) -> dict:
    """Add-only tailoring. Removed is always empty by construction."""
    description = str(first(job, "description", "job_description",
                            default="") or "")
    keywords = jd_keywords(description)
    supported = [k for k in keywords if keyword_supported(k, master)]
    missing = [k for k in keywords if k not in supported]
    already_exact = [k for k in supported if k.lower() in master.lower()]
    to_add = [k for k in supported if k not in already_exact]
    tailored = master.rstrip()
    additions = []
    if to_add:
        section = ("Relevant skills for this role: "
                   + ", ".join(to_add) + ".")
        tailored = tailored + "\n\n" + section
        additions.append(section)
    cover = build_cover_letter(job, profile, master, supported)
    banned = banned_phrases_in(tailored + "\n" + cover)
    evidence = requirement_evidence_map(description, master)
    coverage = (round(100 * len(supported) / len(keywords))
                if keywords else 100)
    return {
        "tailored_resume": tailored,
        "cover_letter": cover,
        "diff_proof": {
            "additions": additions,
            "rewordings": [],
            "removed": [],
            "removed_from_master": "nothing",
        },
        "added_keywords": to_add,
        "supported_keywords": supported,
        "missing_keywords": missing,
        "unsupported_keywords": missing,
        "keyword_coverage_percent": coverage,
        "requirement_evidence_map": evidence,
        "banned_phrases_found": banned,
        "specifics": master_specifics(master, 3),
        "reviewer_notes": (
            "Deterministic add-only stub. Keywords added only where the "
            "master resume supports them. Unsupported keywords are listed "
            "as missing, never claimed. An agent may supply a better "
            "packet through save_packet."),
        "scores": {"keyword_coverage_percent": coverage},
        "tailoring_method": "deterministic_stub_no_llm",
    }


def diff_removed(master: str, tailored: str):
    """Lines in the master that are missing from the tailored text."""
    return _pipeline_module("checklist_checks").resume_removed(
        master, tailored)


# --------------------------------------------------------------------------
# 16-item pre-submission checklist (RULEBOOK.md). Hard fail = no send.
# --------------------------------------------------------------------------

CHECKLIST_NAMES = [
    "role_approved_by_user",
    "packet_approved_or_auto_mode",
    "resume_proof_add_only",
    "writing_plain",
    "cover_letter_correct",
    "contact_details_match_profile",
    "external_apply_page_only",
    "no_duplicate_application",
    "posting_open_ring_from_real_date",
    "rate_caps_respected",
    "ats_basics",
    "eligibility_tag_present_not_restricted",
    "knockout_questions_checked",
    "salary_answer_from_picking_rule",
    "anti_sameness",
    "requirement_evidence_map_present",
]


_GREETING = re.compile(r"^(dear|hello|hi)\b", re.I)
_SIGNOFF = re.compile(
    r"^(kind regards|best regards|regards|sincerely|thank you|thanks|"
    r"yours)\b", re.I)


def body_paragraphs(letter: str):
    """Cover-letter body paragraphs, from the writing package.

    Delegates to cover_letter_body_paragraphs: header contact and
    date lines, company and position lines, greeting, Sincerely
    sign-off, signature, and Resume Encl. never count. The rule is
    3-4 of these. The local count below is only a fallback for a
    missing writing package, where the structure gate in the
    writing item already fails closed.
    """
    module = _cover_letter_module()
    if module is not None:
        return module.cover_letter_body_paragraphs(letter)
    paras = [p for p in (letter or "").split("\n\n") if p.strip()]
    body = []
    for i, para in enumerate(paras):
        first_line = para.splitlines()[0].strip()
        if i == 0 and _GREETING.match(first_line) \
                and len(para.split()) <= 8:
            continue
        if _SIGNOFF.match(first_line) and len(para.split()) <= 10:
            continue
        if len(para.split()) <= 4 and i == len(paras) - 1:
            continue  # signature name line
        body.append(para)
    return body


def run_checklist(ctx, job: dict, packet: dict):
    """Return list of 16 dicts: item, name, passed, detail."""
    profile = ctx.profile()
    master = ctx.master_resume()
    resume = packet_resume(packet)
    cover = packet_cover(packet)
    diff = as_dict(first(packet, "diff_proof", default={}))
    removed = as_list(diff.get("removed")) if diff else []
    if master and resume:
        removed = sorted(set(removed) | set(diff_removed(master, resume)))
    checks = _pipeline_module("checklist_checks")
    banned = banned_phrases_in(cover)
    evidence = as_list(first(packet, "requirement_evidence_map",
                             "evidence_map", default=[]))
    auto_mode = ctx.submit_mode() == "auto"
    automatic_on = ctx.automatic_applications().enabled
    company, title = job_company(job), job_title(job)
    apply_url = str(first(job, "external_apply_url", "apply_url", "url",
                          default="") or "")
    eligibility = str(first(job, "eligibility", "eligibility_tag",
                            default="") or "")
    overruled = bool(job.get("eligibility_overruled"))

    items = []

    def add(idx, passed, detail):
        items.append({"item": CHECKLIST_NAMES[idx - 1], "number": idx,
                      "name": CHECKLIST_NAMES[idx - 1],
                      "passed": bool(passed), "detail": detail})

    approved = ((job_status(job) in ("approved", "ready_to_submit",
                                     "submitting")
                 and not is_discarded(job)) or bool(
        job.get("approved_by_user"))) and not job.get("closed_at")
    basis = ("user preset (automatic applications)"
             if approved and job.get("decided_by") == "automation"
             else "user")
    add(1, approved, "role status: " + (job_status(job) or "unknown")
        + f"; approval basis: {basis if approved else 'none'}"
        + (f"; role is closed since {job.get('closed_at')}"
           if job.get("closed_at") else ""))

    pkt_ok = packet_status(packet) == "approved" or auto_mode or (
        automatic_on and job.get("decided_by") == "automation")
    add(2, pkt_ok, f"packet status: {packet_status(packet) or 'unknown'}; "
                   f"submit mode: {ctx.submit_mode()}; "
                   f"automatic applications: "
                   f"{'on' if automatic_on else 'off'}")

    # Item 3 also carries the page/format check, still one of 16.
    # Over-length against the master pages is a warning in the
    # detail, never a cut. A plain tiny regenerated CV (byte size
    # collapsed, master headings missing) hard-fails this item.
    fmt_source = dict(diff)
    for key in ("rendered_pdf_pages", "pdf_pages", "rendered_pages",
                "master_pages", "rendered_bytes", "pdf_bytes",
                "master_bytes", "missing_headings"):
        if packet.get(key) not in (None, ""):
            fmt_source[key] = packet[key]
    format_check = checks.resume_format_check(
        master, resume,
        rendered_pages=first(fmt_source, "rendered_pdf_pages",
                             "pdf_pages", "rendered_pages"),
        master_pages=first(fmt_source, "master_pages", default=2),
        rendered_bytes=first(fmt_source, "rendered_bytes",
                             "pdf_bytes"),
        master_bytes=fmt_source.get("master_bytes"))
    proof_detail = ("Removed from master: nothing" if not removed
                    else f"removed from master: {removed[:5]}")
    if format_check["detail"] not in proof_detail:
        proof_detail += "; " + format_check["detail"]
    # Item 3 also carries the master CV file gate, still one of 16:
    # the uploaded file traces to the master file (same format
    # family, headings verbatim, pages equal or flagged, hash
    # lineage), a tiny plain regeneration hard-fails, and a text
    # re-render fails whenever a master file exists.
    masters = {}
    list_masters = getattr(ctx.db.store, "list_master_files", None)
    if callable(list_masters):
        masters = {fmt: meta for fmt, meta in
                   (list_masters() or {}).items() if meta}
    packet_file = packet.get("packet_file")
    if not packet_file:
        get_file = getattr(ctx.db.store, "get_packet_file", None)
        if callable(get_file) and packet.get("id"):
            packet_file = get_file(packet["id"])
    file_check = checks.master_cv_file_check(
        masters=masters, packet_file=packet_file or {},
        allow_text_fallback=ctx.allow_text_fallback(),
        rendered_bytes=first(fmt_source, "rendered_bytes",
                             "pdf_bytes"))
    proof_detail += "; " + file_check["detail"]
    # Item 3 also carries the CV fact check, still one of 16: every
    # number, title word, credential, and heading in the packet must
    # trace to the master CV. An invented metric hard-fails here.
    fact_check = checks.cv_fact_check(master, resume, cover) \
        if master and resume else {"passed": True, "detail": ""}
    if fact_check.get("detail"):
        proof_detail += "; " + fact_check["detail"]
    add(3, bool(resume) and not removed and format_check["passed"]
        and file_check["passed"] and fact_check["passed"],
        proof_detail)

    cover_file = packet.get("packet_cover_file") or {}
    writing = checks.writing_check(
        cover, resume, BANNED_PHRASES, company=company, title=title,
        salary_asked=bool(job.get("salary_asked")),
        cover_template_ids=as_list(first(
            packet, "cover_template_ids", "coverTemplateIds", default=[])),
        cover_bank_version=first(
            packet, "cover_bank_version", "coverBankVersion"),
        cover_rendered_pages=first(
            packet, "cover_rendered_pages", "cover_pdf_pages",
            "cover_pages", default=first(
                cover_file, "page_count", "pageCount",
                default=_cover_bank().cover_rendered_pages(cover)
                if cover else None)))
    add(4, writing["passed"], writing["detail"])

    # One rule everywhere: 3-4 BODY paragraphs. Header, greeting,
    # Sincerely sign-off, signature, and Resume Encl. are not body
    # paragraphs and do not count (cover_letter_body_paragraphs).
    paragraphs = body_paragraphs(cover)
    # Placeholder employer names ("Jobgether partner company") contain
    # the aggregator name, and other roles carry that aggregator as
    # their company. Naming the placeholder then tripped the
    # other-company check forever: heal rebuilt the letter, the letter
    # named its own company, and the check still failed. A name that
    # is part of this job's own company name is not another company.
    # The base name alone also satisfies "company named" for a
    # placeholder, so the letter never has to print the placeholder.
    company_base = company
    for suffix in (" partner company", " partner", " (partner)"):
        if company.lower().endswith(suffix):
            company_base = company[: -len(suffix)].strip()
            break
    company_named = bool(company) and (
        company.lower() in cover.lower()
        or (company_base and company_base.lower() in cover.lower()))
    other_companies = [
        job_company(j) for j in ctx.db.list_jobs()
        if job_company(j) and job_company(j) != company
        and job_company(j).lower() not in company.lower()
        and company.lower() not in job_company(j).lower()
        and job_company(j).lower() in cover.lower()]
    cover_ok = (3 <= len(paragraphs) <= 4 and company
                and company_named
                and (not title or title.lower() in cover.lower())
                and not other_companies)
    add(5, cover_ok,
        f"{len(paragraphs)} body paragraphs (rule: 3-4 body, "
        f"greeting/sign-off not counted); company named: "
        f"{bool(company and company.lower() in cover.lower())}; "
        f"other companies named: {other_companies or 'none'}")

    contact = checks.contact_match(profile, resume + "\n" + cover)
    add(6, contact["passed"], contact["detail"])

    route = checks.apply_route(apply_url)
    add(7, route["passed"], route["detail"])
    if route.get("action"):
        items[-1]["action"] = route["action"]
        items[-1]["permanent_fail"] = False

    duplicates = [j for j in ctx.db.list_jobs()
                  if str(j.get("id")) != str(job.get("id"))
                  and job_status(j) in ("applied", "submitting")
                  and _yc_module().is_duplicate_of(job, j)]
    add(8, not duplicates,
        "no duplicate application (guard: company+title+location "
        "and URL)" if not duplicates
        else f"duplicate of job ids {[d.get('id') for d in duplicates]} "
             "(guard: company+title+location and URL)")

    ring = job.get("ring")
    closed = bool(job.get("posting_closed")) or job_status(job) == "closed"
    yc_exception = yc_exception_evidence(ctx, job)
    if yc_exception and not closed:
        add(9, True,
            f"ring: {ring}; closed: {closed}; "
            + yc_exception["detail"])
    else:
        add(9, ring not in (None, "") and not closed,
            f"ring: {ring}; closed: {closed}")

    site = domain_of(apply_url)
    recent = 0
    for event in ctx.db.list_events(200):
        if str(first(event, "type", "event_type", default="")) != "submission_started":
            continue
        when = parse_dt(first(event, "created_at", "at", "timestamp"))
        msg = str(first(event, "message", default="") or "")
        if when and when >= now_utc() - timedelta(hours=1) and (
                not site or site in msg):
            recent += 1
    add(10, recent < RATE_LIMIT_PER_SITE_PER_HOUR,
        f"{recent} sends started to {site or 'site'} in the last hour "
        f"(cap {RATE_LIMIT_PER_SITE_PER_HOUR})")

    coverage = first(packet, "keyword_coverage_percent", "ats_score",
                     default=None)
    if coverage is None:
        coverage = as_dict(packet.get("scores")).get("keyword_coverage_percent")
    words = len(resume.split())
    add(11, bool(resume) and coverage is not None,
        f"keyword coverage recorded: {coverage}; resume words: {words}"
        + ("; over-length flagged, not cut" if words > 1100 else ""))

    add(12, bool(eligibility)
        and (eligibility != "country_restricted" or overruled),
        f"eligibility: {eligibility or 'missing'}"
        + (" (user overruled)" if overruled else ""))

    knockouts = as_list(first(job, "knockout_questions", default=[]))
    knockout_answers = as_dict(first(job, "knockout_answers", default={}))
    list_answers = getattr(ctx.db.store, "list_screening_answers", None)
    if callable(list_answers):
        try:
            for row in list_answers(job.get("id")) or []:
                question = str(row.get("question") or "")
                if question and question not in knockouts:
                    knockouts.append(question)
                if question and row.get("answer"):
                    knockout_answers[question] = row["answer"]
        except Exception as exc:  # noqa: BLE001
            # Fail closed: a store error must not read as zero questions.
            knockouts.append(
                f"knockout answers unverified (store error: {exc})")
    # Absence of wording is not a question and never hard-stops.
    # Only real explicit wording gates, ambiguous only when real
    # restriction wording names no country.
    verdict = checks.knockout_verdict(knockouts, knockout_answers)
    add(13, verdict["passed"], verdict["detail"])

    salary = {}
    if isinstance(job.get("salary_answer"), (int, float)):
        salary = {"amount": job["salary_answer"],
                  "currency": job.get("salary_answer_currency"),
                  "source": job.get("salary_answer_source")}
    else:
        salary = as_dict(job.get("salary_answer")) or as_dict(
            first(packet, "salary_answer", default={}))
    salary_asked = bool(job.get("salary_asked"))
    if salary:
        amount = salary.get("amount")
        add(14, amount not in (None, 0, 1, 999999)
            and bool(salary.get("currency")) and bool(salary.get("source")),
            f"salary answer: {salary}")
    else:
        add(14, not salary_asked,
            "no salary question recorded; nothing to answer"
            if not salary_asked else
            "salary asked but no picking-rule answer recorded")

    specifics = as_list(first(packet, "specifics", default=[])) or \
        master_specifics(resume, 3)
    other_covers = [packet_cover(other) for other in ctx.db.list_packets()
                    if str(other.get("id")) != str(packet.get("id"))]
    sameness = checks.anti_sameness(cover, other_covers, specifics,
                                    BANNED_PHRASES)
    add(15, sameness["passed"], sameness["detail"])

    add(16, bool(evidence),
        f"{len(evidence)} requirements mapped; missing marked, not hidden"
        if evidence else "requirement-evidence map missing")

    # Phase 2 checklist extension, folded into items 3, 4, 11
    # and 16. The count stays 16 and nothing is waived. A suite
    # arms on first explicit generation: migrated-by-reference
    # rows alone never block a legacy packet, and once armed all
    # six artifacts must be ready, banned-free, add-only and
    # cited before anything sends.
    try:
        list_artifacts = getattr(ctx.db.store, "list_artifacts", None)
        rows = list_artifacts(packet_id=packet.get("id")) \
            if callable(list_artifacts) and packet.get("id") else []
    except Exception:
        rows = []
    armed = any(row.get("model_or_rules")
                != "migrated_by_reference" for row in rows)
    if armed:
        extension = _pipeline_module("artifacts").checklist_extension(
            rows, packet, banned_phrases=BANNED_PHRASES)
        for subcheck in extension["subchecks"]:
            item = items[subcheck["checklist_item"] - 1]
            item["passed"] = bool(item["passed"]
                                  and subcheck["passed"])
            item["detail"] += ("; artifact extension "
                               + subcheck["name"] + ": "
                               + subcheck["detail"])
    else:
        items[10]["detail"] += (
            "; artifact suite not started for this packet; the "
            "extension arms on first artifact generation")
    return items


# --------------------------------------------------------------------------
# Workflow context and tools
# --------------------------------------------------------------------------

class Context:
    def __init__(self, db: StoreAdapter, user_token: str = ""):
        self.db = db
        self.user_token = user_token or ""

    def profile(self) -> dict:
        return as_dict(self.db.get_setting("profile", {}))

    def voice_sample(self) -> str:
        direct = self.db.get_setting("voice_sample", "")
        if isinstance(direct, str) and direct.strip():
            return direct
        return str(self.profile().get("voice_sample") or "")

    def master_resume(self) -> str:
        direct = self.db.get_setting("master_resume", "")
        if isinstance(direct, str) and direct.strip():
            return direct
        profile = self.profile()
        return str(first(profile, "master_resume", "resume_text",
                         "master_resume_text", default="") or "")

    def master_file_status(self) -> dict:
        fn = getattr(self.db.store, "master_file_status", None)
        if callable(fn):
            return fn()
        return {"files": {"pdf": None, "docx": None},
                "held_formats": [],
                "twin_status": "no master CV file held",
                "allow_text_fallback": False}

    def allow_text_fallback(self) -> bool:
        fn = getattr(self.db.store, "get_allow_text_fallback", None)
        return bool(fn()) if callable(fn) else False

    def submit_mode(self) -> str:
        mode = self.db.get_setting("submit_mode", None) or \
            self.profile().get("submit_mode") or "packet_review"
        return "auto" if str(mode).lower().startswith("auto") else "packet_review"

    def keyword_list(self, name, default):
        value = self.db.get_setting(name, None)
        if value is None:
            value = self.profile().get(name, default)
        return [str(v) for v in as_list(value)]

    def whitelist(self):
        value = self.db.get_setting("keyword_whitelist", None)
        if value is None:
            value = self.keyword_list("whitelist",
                                      ["Associate Product Manager"])
        return [str(v) for v in as_list(value)]

    def blacklist(self):
        value = self.db.get_setting("keyword_blacklist", None)
        if value is None:
            value = self.keyword_list("blacklist", [])
        return [str(v) for v in as_list(value)]

    def preferred_titles(self):
        """Configured preferred titles for the YC no-date exception.

        Most explicit first: preferred_title settings and profile,
        then target titles, then the title whitelist, then the
        generic starting default setup replaces.
        """
        settings = {}
        for key in ("preferred_titles", "preferred_title",
                    "target_titles", "target_title"):
            value = self.db.get_setting(key, None)
            if value not in (None, "", []):
                settings[key] = value
        return _yc_module().preferred_titles(
            profile=self.profile(), settings=settings,
            whitelist=self.whitelist())

    def home_country(self):
        return str(self.db.get_setting("home_country", "")
                   or self.profile().get("home_country")
                   or self.profile().get("country") or "")

    def regions(self):
        value = self.db.get_setting("regions", None)
        if value is None:
            value = self.profile().get("regions") or []
        return [str(v) for v in as_list(value)]

    def fit_threshold(self):
        try:
            return float(self.db.get_setting("fit_threshold", 60) or 60)
        except (TypeError, ValueError):
            return 50.0

    def automatic_applications(self):
        """The user's preset, OFF unless they turned it on.

        Keyword lists fall back to the Settings whitelist/blacklist
        when the preset does not carry its own, so the preset the
        user edits in one place is the preset that decides.
        """
        module = _pipeline_module("auto_apply")
        stored = self.db.get_setting("automatic_applications", None)
        preset = module.AutomaticApplications.from_dict(stored)
        data = preset.to_dict()
        if not data["whitelist"]:
            data["whitelist"] = self.whitelist()
        if not data["blacklist"]:
            data["blacklist"] = self.blacklist()
        return module.AutomaticApplications.from_dict(data)

    def log(self, event_type, message, job_id=None, metadata=None):
        try:
            self.db.add_event(event_type, message, job_id, metadata)
        except Exception:
            pass  # logging must never break the tool itself

    def require_user(self, tool_name, args):
        """User-only gate. Automation cannot forge this: the token comes
        only from the env var the user sets on the server process."""
        supplied = str(args.get("user_token") or "")
        initiated = args.get("user_initiated") is True
        ok = bool(self.user_token) and initiated and bool(supplied) and \
            hmac.compare_digest(supplied, self.user_token)
        if not ok:
            if not self.user_token:
                reason = ("JAW_USER_TOKEN is not set on the server, so "
                          "user-only tools refuse everything")
            elif not initiated:
                reason = "user_initiated=true is required"
            else:
                reason = "user_token does not match"
            self.log("approval_blocked",
                     f"{tool_name} refused: {reason}. "
                     "Only the user's own action may call this tool.")
            raise ToolError(
                f"{tool_name} is user-only and was refused: {reason}. "
                "The refusal was logged. Do not retry in this run.")


def public_job(job: dict) -> dict:
    return {k: v for k, v in job.items() if k not in ("user_token",)}


def classify_new_job(ctx: Context, raw: dict, source_kind: str):
    """Apply rings, keyword lists, eligibility at save time.

    Returns (job_dict, dropped_reason_or_None).
    """
    job = dict(raw)
    job["title"] = job_title(job)
    job["company"] = job_company(job)
    url = str(first(job, "apply_url", "url", "link", default="") or "")
    job["url"] = url
    job["apply_url"] = url
    job["canonical_url"] = canonical_url(
        str(first(job, "canonical_url", default="") or url))
    job.setdefault("source", source_kind)
    posted = first(job, "posted_at", "posting_date", "date_posted")
    if posted:
        job["posted_at"] = str(posted)
    ring = ring_for(posted)
    if ring is None:
        return job, "over_30_days_dropped"
    job["ring"] = ring
    # YC no-date exception: a Y Combinator role matching the
    # preferred title family with no posting date is not dropped or
    # held for the missing date. Evidence is stamped on the role;
    # blacklist, eligibility and fit below decide as usual.
    yc_exception = yc_exception_evidence(ctx, job)
    if yc_exception:
        job["yc_no_date_exception"] = yc_exception
    description = str(first(job, "description", "job_description",
                            default="") or "")
    job["description"] = description
    evidence = eligibility_evidence_for(
        description, ctx.home_country(), ctx.regions(),
        location=str(job.get("location") or ""))
    if not job.get("eligibility") or (
            job.get("eligibility") == "country_restricted"
            and not evidence["restricted_evidence"]):
        job["eligibility"] = evidence["tag"]
    job["eligibility_evidence"] = evidence
    black = match_keyword_list(job, ctx.blacklist(), kind="blacklist")
    white = match_keyword_list(job, ctx.whitelist(), kind="whitelist")
    job["blacklist_keyword"] = black
    job["whitelist_keyword"] = white
    fit = job.get("fit_score")
    try:
        fit = float(fit) if fit is not None else None
    except (TypeError, ValueError):
        fit = None
    if fit is not None:
        job["fit_score"] = fit
    threshold = ctx.fit_threshold()
    restricted = bool(evidence["restricted_evidence"])
    filters = _filters_module()
    reasons = filters.fit_reasons_list(
        job, eligibility=evidence, fit_score=fit, threshold=threshold,
        whitelist_hit=white, blacklist_hit=black)
    if black:
        job["status"] = "filtered"
        job["fit_reason"] = f"Blacklisted: {black}"
    elif restricted:
        job["status"] = "filtered"
        job["fit_reason"] = ("Country-restricted: " + "; ".join(
            evidence["restricted_evidence"]))
    elif ring in ("ring3", "unknown") and not yc_exception:
        job["status"] = "manual_browse"
        job["fit_reason"] = (f"Whitelisted: {white}" if white else
                             "Manual browse ring; user moves it by hand")
    elif white:
        job["status"] = "awaiting_approval"
        job["fit_reason"] = f"Whitelisted: {white}"
    elif fit is not None and fit < threshold:
        near_miss = fit >= threshold - 15
        if filters.is_product_title(job["title"]) or near_miss:
            job["status"] = "awaiting_approval"
            job["fit_reason"] = (
                f"Fit score {fit:g} below bar {threshold:g}; kept "
                "for review (eligibility "
                f"{job['eligibility']}, no restriction evidence)")
            reasons.append("kept for review: unclear or positive "
                           "eligibility never hard-filters")
        else:
            job["status"] = "filtered"
            job["fit_reason"] = (f"Fit score {fit:g} below bar "
                                 f"{threshold:g}")
    else:
        job["status"] = "awaiting_approval"
        job.setdefault("fit_reason", "")
    if yc_exception:
        reasons.append(yc_exception["detail"])
        if job["status"] == "awaiting_approval":
            label = yc_exception["label"]
            job["fit_reason"] = (
                f"{job['fit_reason']}; {label}"
                if job.get("fit_reason") else label)
    job["fit_reasons"] = reasons
    job["workflow_stage"] = job["status"]
    return job, None


def save_jobs_batch(ctx, raw_jobs, source_kind):
    saved, dropped, duplicates = [], [], []
    existing = ctx.db.list_jobs()

    # Save-time identity stays as it was: distinct openings with
    # the same title both stay on the board. The duplicate guard by
    # company+title+location and by URL decides at application
    # time (checklist item 8, auto-approve, duplicate check), so a
    # role is never applied to twice.
    def dedupe_identity(j):
        # Stored rows carry a full canonical URL, new rows a
        # host-and-path one. Normalise both or the URL guard
        # never matches an existing role.
        url = canonical_url(str(
            j.get("canonical_url") or job_url(j) or ""))
        if url:
            return ("url", url)
        return ("ct", job_company(j).lower(), job_title(j).lower(),
                str(j.get("location") or "").strip().lower())

    seen_keys = {dedupe_identity(j) for j in existing
                 if job_company(j) and job_title(j)}
    seen_messages = {str(j.get("message_id")) for j in existing
                     if j.get("message_id")}
    for raw in raw_jobs or []:
        if not isinstance(raw, dict):
            dropped.append({"reason": "not_an_object", "job": str(raw)[:80]})
            continue
        job, drop_reason = classify_new_job(ctx, raw, source_kind)
        if drop_reason:
            dropped.append({"title": job_title(job),
                            "company": job_company(job),
                            "reason": drop_reason})
            continue
        key = dedupe_identity(job)
        message_id = str(job.get("message_id") or "")
        if (message_id and message_id in seen_messages) or (
                key in seen_keys and job_company(job)
                and job_title(job)):
            duplicates.append({"title": job_title(job),
                               "company": job_company(job),
                               "reason": "duplicate_company_title_or_message"})
            continue
        job_id = ctx.db.save_job(job)
        _record_gate_event(ctx, {**job, "id": job_id},
                           source=source_kind)
        entry = {"id": job_id, "title": job_title(job),
                 "company": job_company(job), "ring": job.get("ring"),
                 "status": job.get("status"),
                 "eligibility": job.get("eligibility"),
                 "fit_reason": job.get("fit_reason", ""),
                 "fit_reasons": job.get("fit_reasons", [])}
        if job.get("yc_no_date_exception"):
            entry["yc_no_date_exception"] = job["yc_no_date_exception"]
            ctx.log("yc_no_date_exception",
                    job["yc_no_date_exception"]["detail"], job_id)
        saved.append(entry)
        seen_keys.add(key)
        if message_id:
            seen_messages.add(message_id)
    ctx.log("jobs_saved",
            f"{source_kind}: saved {len(saved)}, dropped {len(dropped)}, "
            f"duplicates {len(duplicates)}")
    return {"saved": saved, "saved_count": len(saved),
            "dropped": dropped, "duplicates": duplicates}


def latest_packet_for(ctx, job_id, statuses=None):
    packets = ctx.db.list_packets(job_id)
    if statuses:
        packets = [p for p in packets if packet_status(p) in statuses]
    if not packets:
        return None
    return sorted(packets, key=lambda p: str(p.get("id")))[-1]


def set_status(ctx, job, status, decided_by="automation", **fields):
    job = dict(job)
    job["status"] = status
    job["updated_at"] = iso_now()
    job.update(fields)
    # Never report a status the store did not persist: a failed write
    # on the approval path must surface, not diverge silently.
    ctx.db.set_job_status(job.get("id"), status, decided_by)
    try:
        ctx.db.update_job(job)
    except Exception as exc:  # noqa: BLE001
        job["persist_warning"] = f"extra fields not saved: {exc}"
    return job


def approve_job(ctx, job):
    return set_status(ctx, job, "approved", decided_by="user",
                      approved_by_user=True, approved_at=iso_now())


# -- read tools ------------------------------------------------------------

def _packets_ready(jobs, packets):
    """Ready packets, honestly counted.

    Latest active packet per job only, status ready or approved,
    owner not discarded. Discarded approved packets and superseded
    packets never count as ready.
    """
    job_by_id = {str(j.get("id")): j for j in jobs or []}
    latest = {}
    for packet in packets or []:
        if packet_status(packet) in ("superseded", "discarded",
                                     "rejected", "submitted"):
            continue
        owner_id = str(first(packet, "job_id", "role_id"))
        current = latest.get(owner_id)
        if current is None or str(packet.get("id")) >= str(
                current.get("id")):
            latest[owner_id] = packet
    out = []
    for owner_id, packet in latest.items():
        owner = job_by_id.get(owner_id, {})
        if not owner or is_discarded(owner):
            continue
        if packet_status(packet) in ("ready", "approved"):
            out.append({"packet_id": packet.get("id"),
                        "job_id": first(packet, "job_id", "role_id")})
    return sorted(out, key=lambda row: str(row["job_id"]))


def _honesty():
    return _pipeline_module("honesty")


def _record_gate_event(ctx, job, source="classify"):
    """Record-only gate codes. Failure never breaks the save."""
    try:
        honesty = _honesty()
        explained = honesty.gate_explain(
            job, threshold=ctx.fit_threshold())
        record = getattr(ctx.db.store, "record_gate_event", None)
        if callable(record):
            record(job.get("id"), explained["verdict"],
                   explained["rule_codes"], explained["evidence"],
                   source=source)
    except Exception:
        pass


def tool_gate_explain(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    events = []
    list_events = getattr(ctx.db.store, "list_gate_events", None)
    if callable(list_events):
        try:
            events = list_events(job_id=job.get("id"))
        except Exception:
            events = []
    return _honesty().gate_explain(
        job, gate_events=events, threshold=ctx.fit_threshold())


def tool_source_diagnostics(ctx, args):
    store = _store(ctx)
    runs = []
    list_runs = getattr(store, "list_scan_runs", None)
    if callable(list_runs):
        try:
            runs = list_runs(limit=1000)
        except Exception:
            runs = []
    known = ["discovery", "email_scan", "ats_sweep", "greenhouse",
             "lever", "ashby", "workable", "smartrecruiters",
             "recruitee", "personio", "breezy", "rss", "hn_hiring",
             "jsearch", "adzuna", "remotive", "jobicy",
             "github_jobs", "reddit_jobs", "hn_who_is_hiring"]
    return _honesty().source_diagnostics(runs, known_sources=known)


def tool_cadence_status(ctx, args):
    store = _store(ctx)
    runs, events = [], []
    if callable(getattr(store, "list_scan_runs", None)):
        try:
            runs = store.list_scan_runs(limit=1000)
        except Exception:
            runs = []
    try:
        events = ctx.db.list_events(limit=500)
    except Exception:
        events = []
    settings = {}
    try:
        settings = ctx.db.get_setting("cadence_paused", {}) or {}
    except Exception:
        settings = {}
    paused = settings if isinstance(settings, dict) else {}
    tz_name = str(args.get("timezone") or ctx.db.get_setting(
        "timezone", "") or ctx.profile().get("timezone")
        or "Africa/Lagos")
    cadence_settings = {}
    try:
        stored = ctx.db.get_setting("cadence_settings", {}) or {}
        if isinstance(stored, dict):
            cadence_settings = stored
    except Exception:
        cadence_settings = {}
    return _honesty().cadence_status(
        scan_runs=runs, events=events, timezone_name=tz_name,
        paused=paused, settings=cadence_settings)


def _cover_bank():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "writing"))
    from jaw_writing import cover_bank
    return cover_bank


def tool_get_cover_template_bank(ctx, args):
    """Cover template bank agents browse before drafting."""
    cover_bank = _cover_bank()
    job = None
    job_id = args.get("job_id")
    if job_id:
        job = next((j for j in ctx.db.list_jobs()
                    if str(j.get("id")) == str(job_id)), None)
    selected = cover_bank.select_cover_templates(job) if job else []
    return {
        "version": cover_bank.COVER_BANK_VERSION,
        "sources": list(cover_bank.COVER_BANK_SOURCES),
        "templates": [dict(t) for t in cover_bank.COVER_TEMPLATE_BANK],
        "selected_template_ids": [t["id"] for t in selected],
        "instruction": (cover_bank.cover_bank_instruction(job)
                        if job else
                        "Browse the bank before drafting. Record the "
                        "selected template ids and bank version on the "
                        "packet. Humanizer plus unslop runs after "
                        "drafting. The rendered cover PDF must be "
                        "exactly one page; the checklist hard-fails "
                        "anything else."),
    }


def tool_grow_gaps(ctx, args):
    """Repeated missing proof terms across strong matches (Grow view)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scoring.grow import grow_gaps
    from scoring.proof import proof_fit
    master = ctx.master_resume() or ""
    matches = []
    for job in ctx.db.list_jobs():
        fit = job.get("fit_score")
        if fit is None:
            continue
        proof = proof_fit(str(job.get("description") or ""), master,
                          profile=ctx.profile())
        matches.append({"fit": fit, "missing": proof["missing"],
                        "company": job_company(job),
                        "title": job_title(job)})
    return grow_gaps(matches,
                     min_fit=int(args.get("min_fit") or 65),
                     limit=int(args.get("limit") or 10))


def tool_get_workflow_state(ctx, args):
    jobs = ctx.db.list_jobs()
    packets = ctx.db.list_packets()
    by_status = Counter(job_status(j) for j in jobs)
    by_ring = Counter(str(j.get("ring")) for j in jobs)

    def brief(job):
        return {"id": job.get("id"), "title": job_title(job),
                "company": job_company(job), "ring": job.get("ring"),
                "status": job_status(job),
                "eligibility": job.get("eligibility")}

    ordered = sorted(jobs, key=lambda j: (RING_ORDER.get(
        normalise_ring(j.get("ring")), 9),
                                          str(j.get("id"))))
    stuck = [brief(j) for j in ordered if is_stuck(j)]
    checklist_blocks = []
    for packet in packets:
        latest = ctx.db.latest_checklist(packet.get("id"))
        failed = [i for i in (latest or [])
                  if isinstance(i, dict) and not i.get("passed", True)]
        owner = next((j for j in jobs if str(j.get("id")) == str(
            first(packet, "job_id", "role_id"))), {})
        if failed and not is_discarded(owner) and packet_status(
                packet) not in ("superseded", "discarded",
                                "rejected"):
            checklist_blocks.append(
                {"packet_id": packet.get("id"),
                 "job_id": first(packet, "job_id", "role_id"),
                 "failed_items": [f.get("name") for f in failed]})
    referrals = []
    list_referrals = getattr(ctx.db.store, "list_referrals", None)
    if callable(list_referrals):
        try:
            referrals = [dict(r) for r in (list_referrals() or [])]
        except TypeError:
            referrals = []
    closed_jobs = [j for j in jobs if j.get("closed_at")]
    return {
        "closed_count": len(closed_jobs),
        "closed_job_ids": [j.get("id") for j in closed_jobs],
        "counts_by_status": dict(by_status),
        "counts_by_ring": dict(by_ring),
        "honest_counts": _honesty().honest_counts(jobs),
        "total_jobs": len(jobs),
        "awaiting_approval": [brief(j) for j in ordered
                              if job_status(j) == "awaiting_approval"
                              and not j.get("closed_at")],
        "awaiting_tailoring": [brief(j) for j in ordered
                               if job_status(j) == "approved" and not any(
                                   str(first(p, "job_id", "role_id"))
                                   == str(j.get("id")) for p in packets)],
        "packets_ready": _packets_ready(jobs, packets),
        "ready_to_submit": [brief(j) for j in ordered
                            if job_status(j) == "ready_to_submit"],
        "blocked": [brief(j) for j in ordered
                    if job_status(j) == "blocked" and not is_discarded(j)],
        "discarded": [brief(j) for j in ordered if is_discarded(j)],
        "discarded_count": sum(1 for j in jobs if is_discarded(j)),
        "sitting_totals": _pipeline_module(
            "handoff_discard").sitting_totals(
            [{**j, "workflow_stage": job_status(j)} for j in jobs]),
        "automatic_applications": ctx.automatic_applications().to_dict(),
        "stuck": stuck,
        "eligibility_counts": dict(Counter(
            str(j.get("eligibility") or "unclear") for j in jobs)),
        "referrals": referrals,
        "checklist_blocks": checklist_blocks,
        "submit_mode": ctx.submit_mode(),
        "master_file_status": ctx.master_file_status(),
        "pending_notifications": _pending_notifications_block(ctx),
    }


def tool_list_jobs(ctx, args):
    jobs = ctx.db.list_jobs(args.get("status"), args.get("ring"))
    closed = [j for j in jobs if j.get("closed_at")]
    if not args.get("include_closed"):
        jobs = [j for j in jobs if not j.get("closed_at")]
    packets = ctx.db.list_packets()
    by_job = {}
    for packet in packets:
        by_job.setdefault(str(first(packet, "job_id", "role_id")),
                          []).append(packet)
    rows = []
    claims = _ledger_claims(ctx)
    for job in jobs:
        row = public_job(job)
        row["signal"] = _honesty().signal_strip(
            job, threshold=ctx.fit_threshold())
        row["gate"] = _honesty().gate_explain(
            job, threshold=ctx.fit_threshold())
        row["fit_v2"] = _fit_v2_for(ctx, job, claims=claims)
        row["packets"] = by_job.get(str(job.get("id")), [])
        rows.append(row)
    return {"jobs": rows, "count": len(rows),
            "closed_count": len(closed),
            "closed_job_ids": [j.get("id") for j in closed],
            "profile": {k: v for k, v in ctx.profile().items()
                        if k != "master_resume"},
            "master_resume_present": bool(ctx.master_resume()),
            "master_file_status": ctx.master_file_status(),
            "recent_events": ctx.db.list_events(
                int(args.get("event_limit") or 20))}


def is_stuck(job) -> bool:
    if job_status(job) != "submitting":
        return False
    since = parse_dt(first(job, "submitting_since", "updated_at",
                           "submitted_at"))
    return bool(since and since <= now_utc() - timedelta(
        hours=STUCK_AFTER_HOURS))


# -- discovery tools ---------------------------------------------------------

def tool_save_discovered_jobs(ctx, args):
    return save_jobs_batch(ctx, args.get("jobs") or [], "discovery")


def tool_save_scan_results(ctx, args):
    return save_jobs_batch(ctx, args.get("jobs") or [], "email_scan")


def tool_save_job_description(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    job["description"] = str(args.get("description") or "")
    posted = args.get("posted_at") or args.get("posting_date")
    if posted:
        job["posted_at"] = str(posted)
        ring = ring_for(posted)
        if ring is None:
            job = set_status(ctx, job, "filtered",
                             fit_reason="Over 30 days old; dropped")
            return {"job_id": job.get("id"), "ring": None,
                    "status": "filtered",
                    "note": "posting over 30 days old"}
        job["ring"] = ring
        if job_status(job) == "manual_browse" and ring in ("ring1", "ring2") \
                and not job.get("blacklist_keyword"):
            job["status"] = "awaiting_approval"
            job["workflow_stage"] = "awaiting_approval"
    if not job.get("eligibility") or job.get("eligibility") == "unclear":
        job["eligibility"] = tag_eligibility(job["description"],
                                             ctx.home_country())
    black = match_keyword_list(job, ctx.blacklist(), kind="blacklist")
    white = match_keyword_list(job, ctx.whitelist(), kind="whitelist")
    job["blacklist_keyword"], job["whitelist_keyword"] = black, white
    if black and job_status(job) not in ("approved", "applied", "skipped"):
        job["status"] = "filtered"
        job["fit_reason"] = f"Blacklisted: {black}"
    job["updated_at"] = iso_now()
    ctx.db.update_job(job)
    ctx.log("job_description_saved",
            f"job {job.get('id')} ring {job.get('ring')}", job.get("id"))
    return {"job_id": job.get("id"), "ring": job.get("ring"),
            "status": job_status(job), "eligibility": job.get("eligibility")}


def tool_save_external_apply_link(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    url = str(args.get("external_apply_url") or args.get("url") or "")
    not_found = bool(args.get("not_found"))
    if url and is_linkedin(url):
        raise ToolError("external apply URL must not be a LinkedIn URL. "
                        "LinkedIn is hunt-only.")
    if not_found or not url:
        job["external_apply_url"] = ""
        job["external_apply_not_found"] = True
        job["apply_note"] = ("Only an internal LinkedIn apply was offered. "
                             "Recorded plainly; not applied.")
        ctx.db.update_job(job)
        ctx.log("external_apply_not_found",
                f"job {job.get('id')}: internal apply only", job.get("id"))
        return {"job_id": job.get("id"), "external_apply_url": None,
                "note": job["apply_note"]}
    job["external_apply_url"] = url
    job["apply_url"] = url
    job["external_apply_not_found"] = False
    ctx.db.update_job(job)
    ctx.log("external_apply_saved", f"job {job.get('id')}: {url}",
            job.get("id"))
    return {"job_id": job.get("id"), "external_apply_url": url}


def _refresh_stub(ctx, kind, instructions):
    ctx.db.set_setting(f"last_{kind}_requested_at", iso_now())
    add_scan_run = getattr(ctx.db.store, "add_scan_run", None)
    if callable(add_scan_run):
        try:
            add_scan_run({"source": kind, "status": "instructions_only",
                          "summary": "Agent-driven; no results invented "
                                     "by the server."})
        except Exception:
            pass
    ctx.log(f"{kind}_requested",
            f"{kind} requested. Discovery is agent-driven; no results "
            "were invented by the server.")
    return {"status": "instructions_only", "kind": kind,
            "results_invented": False, "instructions": instructions,
            "next_step": "Save real findings with save_discovered_jobs "
                         "(or save_scan_results for email alerts), with "
                         "real posting dates."}


def _discovery_modules():
    """Import the discovery package from the repository root."""
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from discovery import ats, health, scheduler, seeds
    return ats, health, scheduler, seeds


def _seeds_from_args(args, seeds_mod):
    text = args.get("text")
    if text:
        return seeds_mod.load_seeds_text(
            str(text), fmt=str(args.get("format") or "json"))
    entries = args.get("seeds")
    if entries is None and args.get("employers"):
        entries = args.get("employers")
    if not entries:
        raise ToolError(
            "provide seeds: a list of employer entries (company, ats, "
            "and that ATS's key, e.g. board_token), or text plus "
            "format json|csv.")
    return seeds_mod.parse_seeds(entries)


def _stored_seeds(ctx, seeds_mod):
    raw = ctx.db.get_setting("employer_seeds", []) or []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    try:
        return seeds_mod.parse_seeds(raw)
    except Exception:
        return []


def _ats_health_path(ctx):
    configured = ctx.db.get_setting("ats_health_path", "") or ""
    if configured:
        return configured
    base = ""
    for candidate in (getattr(ctx.db, "store", None), ctx.db):
        path = getattr(candidate, "path", None)
        if path:
            base = os.path.dirname(str(path))
            break
    if not base:
        db_path = os.environ.get("JAW_DB_PATH", "")
        base = os.path.dirname(db_path) if db_path else str(Path.home())
    return os.path.join(base, "discovery-health.jsonl")


def tool_set_employer_seeds(ctx, args):
    ats, health, scheduler, seeds_mod = _discovery_modules()
    try:
        seeds = _seeds_from_args(args, seeds_mod)
    except seeds_mod.SeedError as exc:
        raise ToolError(str(exc))
    ctx.db.set_setting("employer_seeds",
                       [seed.to_dict() for seed in seeds])
    instances = seeds_mod.expand_to_sources(seeds)
    ctx.log("employer_seeds_saved",
            f"{len(seeds)} seeds, {len(instances)} fetchable boards")
    return {
        "stored": len(seeds),
        "saved": len(seeds),
        "fetchable_boards": len(instances),
        "fetchable": len(instances),
        "companies": [seed.company for seed in seeds],
        "instance_ids": [i["instance_id"] for i in instances],
        "skipped_non_ats": [seed.company for seed in seeds
                            if not seed.fetchable],
        "note": ("Board tokens are stored exactly as given. A wrong "
                 "token fetches another company's board, so every seed "
                 "must be verified before saving. Run run_ats_sweep "
                 "next."),
    }


def tool_get_employer_seeds(ctx, args):
    ats, health, scheduler, seeds_mod = _discovery_modules()
    seeds = _stored_seeds(ctx, seeds_mod)
    instances = seeds_mod.expand_to_sources(seeds)
    last_runs = {}
    try:
        last_runs = json.loads(
            ctx.db.get_setting("ats_last_runs", "{}") or "{}")
    except ValueError:
        last_runs = {}
    health_log = health.HealthLog(_ats_health_path(ctx))
    boards = []
    for instance in instances:
        verdict = health_log.evaluate(
            instance["instance_id"],
            cadence_hours=float(instance["cadence_hours"]))
        boards.append({
            "instance_id": instance["instance_id"],
            "company": instance["company"],
            "source_id": instance["source_id"],
            "last_run_at": last_runs.get(instance["instance_id"]),
            "health": verdict["status"],
            "degraded": verdict["degraded"],
            "reason": verdict["reason"],
        })
    return {"seeds": [seed.to_dict() for seed in seeds],
            "boards": boards,
            "health_log": _ats_health_path(ctx),
            "note": "Empty means no seeds yet; set_employer_seeds first."}


def _ats_title_filter(ctx, args):
    """Predicate deciding whether a board row is worth saving.

    Default: a real product-management title (``is_product_role_title``),
    because a loose whitelist word match pulls in design, engineering,
    support and marketing vacancies that merely say "product". An
    explicit ``titles`` list uses the feed relevance rule instead, and
    ``filter_titles=false`` saves everything.
    """
    if args.get("filter_titles") is False:
        return lambda title: True
    requested = args.get("titles")
    if requested:
        from providers.adapters.free_feeds import title_matches
        wanted = [str(t) for t in requested if str(t).strip()]
        return lambda title: title_matches(title, wanted)
    from providers.adapters.free_feeds import is_product_role_title
    return is_product_role_title


def tool_run_ats_sweep(ctx, args):
    ats, health_mod, scheduler, seeds_mod = _discovery_modules()
    keep_title = _ats_title_filter(ctx, args)
    seeds = _stored_seeds(ctx, seeds_mod)
    if not seeds:
        raise ToolError(
            "no employer seeds stored; call set_employer_seeds first "
            "(verified tokens only, never guessed).")
    instances = seeds_mod.expand_to_sources(seeds)
    if os.environ.get("JAW_ATS_ALLOW_NETWORK") != "1":
        add_scan_run = getattr(ctx.db.store, "add_scan_run", None)
        if callable(add_scan_run):
            add_scan_run({"source": "ats_sweep", "status": "due_listed",
                          "summary": f"{len(instances)} seeded boards due."})
        ctx.log("ats_sweep", f"ATS sweep: {len(instances)} seeded boards.")
        return {"due_sources": instances,
                "network": ("JAW_ATS_ALLOW_NETWORK is not set: due list "
                            "only, no fetch, nothing invented. Set it "
                            "to 1 to enable board fetches."),
                "results_invented": False}
    now = datetime.now(timezone.utc)
    try:
        last_runs = json.loads(
            ctx.db.get_setting("ats_last_runs", "{}") or "{}")
    except ValueError:
        last_runs = {}
    health_log = health_mod.HealthLog(_ats_health_path(ctx))
    from discovery import safety as safety_mod
    from discovery import scan_history as scan_history_mod
    scan_path = os.path.join(
        os.path.dirname(_ats_health_path(ctx)) or ".",
        "discovery-scan-history.jsonl")
    scan_log = scan_history_mod.ScanHistory(scan_path)
    existing_jobs = []
    try:
        existing_jobs = ctx.db.list_jobs()
    except Exception:
        existing_jobs = []
    verdicts = {
        instance["instance_id"]: health_log.evaluate(
            instance["instance_id"],
            cadence_hours=float(instance["cadence_hours"]), now=now)
        for instance in instances
    }
    force = bool(args.get("force"))
    due = instances if force else scheduler.due_sources(
        instances, now=now, last_runs=last_runs,
        health_by_instance=verdicts)
    limit = int(args.get("limit") or 0) or len(due)
    per_board = int(args.get("per_board_limit") or 0)
    known_roles = set()
    try:
        for existing in ctx.db.list_jobs():
            known_roles.add((
                str(existing.get("company") or "").strip().casefold(),
                str(existing.get("title") or "").strip().casefold()))
    except Exception:
        known_roles = set()
    known_skipped = 0
    skipped_keys = set()
    saved_rows, errors, boards = [], {}, []
    for instance in due[:limit]:
        instance_id = instance["instance_id"]
        try:
            jobs = ats.fetch(instance["source_id"], instance["config"])
        except Exception as exc:  # one board down, sweep continues
            kind = health_mod.classify_error(exc)
            health_log.record(instance_id, ok=False, error_kind=kind,
                              error_detail=str(exc))
            scan_log.record(instance_id,
                            source_id=instance["source_id"], ok=False,
                            error_kind=kind, at=now)
            errors[instance_id] = {"error": kind,
                                   "detail": str(exc)[:200]}
            continue
        rows = []
        matched = 0
        collapsed = {}
        for job in jobs:
            title = job.get("title") or ""
            if not keep_title(title):
                continue
            company = str(job.get("company") or instance["company"])
            key = (company.strip().casefold(), title.strip().casefold())
            place = str(job.get("location") or "").strip()
            if key in collapsed:
                entry = collapsed[key]
                entry["also"] += 1
                if place and place not in entry["places"]:
                    entry["places"].append(place)
                    entry["job"]["location"] = "; ".join(entry["places"])
                continue
            if key in known_roles:
                if key not in skipped_keys:
                    skipped_keys.add(key)
                    known_skipped += 1
                continue
            job = dict(job)
            job["company"] = company
            collapsed[key] = {"job": job, "places": [place] if place else [],
                              "also": 0}
        for entry in collapsed.values():
            if per_board and matched >= per_board:
                break
            job = entry["job"]
            matched += 1
            rows.append({
                "company": job.get("company") or instance["company"],
                "title": job.get("title") or "",
                "location": job.get("location"),
                "url": job.get("apply_url") or job.get("job_url") or "",
                "apply_url": job.get("apply_url") or job.get("job_url"),
                "posted_at": job.get("date_posted")
                or job.get("posted_date_hint"),
                "description": str(job.get("description") or "")[:12000],
                "external_id": job.get("external_id"),
                "source": f"ats:{instance['source_id']}",
                "canonical_url": job.get("canonical_url"),
                "hunt_only": bool(job.get("hunt_only")),
                "cities": entry["places"],
            })
        result = save_jobs_batch(ctx, rows, "ats_sweep")
        # Closed-role detection for this board only, and only after
        # a successful fetch: a failed board never closes roles.
        fetched_keys = {
            (str(j.get("company") or instance["company"])
             .strip().casefold(),
             str(j.get("title") or "").strip().casefold())
            for j in jobs}
        board_source = f"ats:{instance['source_id']}"
        seen_ids = [
            j["id"] for j in ctx.db.list_jobs()
            if j.get("source") == board_source
            and (str(j.get("company") or "").strip().casefold(),
                 str(j.get("title") or "").strip().casefold())
            in fetched_keys]
        presence = tool_record_sweep_presence(ctx, {
            "seen_job_ids": seen_ids, "source": board_source,
            "sweep_id": f"{instance_id}@{now.isoformat()}"})
        health_log.record(instance_id, ok=True, jobs_found=len(rows))
        prechecks = [safety_mod.dedup_precheck(
            {**job, "company": job.get("company")
             or instance["company"],
             "source": f"ats:{instance['source_id']}"},
            existing_jobs) for job in jobs]
        scan_entry = scan_log.record(
            instance_id, source_id=instance["source_id"], ok=True,
            job_ids=[job.get("external_id") or job.get("canonical_url")
                     for job in jobs],
            duplicates=len(result["duplicates"]),
            saved=result["saved_count"], at=now)
        last_runs[instance_id] = now.isoformat()
        boards.append({
            "instance_id": instance_id,
            "company": instance["company"],
            "fetched": len(jobs),
            "matched": matched,
            "saved": result["saved_count"],
            "duplicates": len(result["duplicates"]),
            "dropped": len(result["dropped"]),
            "closed_now": presence["closed_now"],
            "new_since_last_scan": scan_entry["new_count"],
            "gone_since_last_scan": scan_entry["gone_count"],
            "dedup_duplicates": sum(
                1 for entry in prechecks
                if entry["verdict"] == "duplicate"),
            "dedup_possible": sum(
                1 for entry in prechecks
                if entry["verdict"] == "possible"),
            "repost_flagged": sum(
                1 for entry in prechecks
                if entry["repost"]["flagged"]),
        })
        saved_rows.extend(result["saved"])
    ctx.db.set_setting("ats_last_runs", json.dumps(last_runs))
    if due:
        ctx.db.set_setting("last_ats_sweep_at", now.isoformat())
    if not due:
        ctx.log("ats_sweep", "no board due yet")
        return {"status": "not_due", "boards_total": len(instances),
                "boards_due": 0,
                "note": "Every board is inside its cadence window; pass "
                        "force=true to sweep anyway."}
    ctx.log("ats_sweep",
            f"due {len(due[:limit])}, saved {len(saved_rows)}, "
            f"errors {len(errors)}")
    return {
        "status": "ok",
        "boards_total": len(instances),
        "boards_due": len(due),
        "boards_swept": len(boards),
        "saved_count": len(saved_rows),
        "already_on_board_skipped": known_skipped,
        "saved": saved_rows[:20],
        "errors": errors,
        "boards": boards,
        "health_log": _ats_health_path(ctx),
        "scan_history": scan_path,
        "note": ("Real ATS data only; posting dates come from the board's "
                 "first-published field. One row per company and title, "
                 "with every city a role is posted in listed in its "
                 "location. Titles are filtered to real product roles "
                 "unless an explicit titles list or filter_titles=false "
                 "is given. Roles are saved for approval, never approved "
                 "by this tool."),
    }



def tool_refresh_discovery(ctx, args):
    return _refresh_stub(ctx, "refresh_discovery",
        "Hunt in ring order: Tier A ATS board APIs for target companies, "
        "Tier B feeds and Google for Jobs, direct LinkedIn crawl "
        "(hunt-only, external apply page only), YC listings, verified "
        "recently funded startups. Follow links for real posting dates.")


def tool_refresh_digest(ctx, args):
    return _refresh_stub(ctx, "refresh_digest",
        "Scan email job alerts. Follow each link to capture the real "
        "posting date and external apply page. A fresh alert is never a "
        "fresh posting. Save findings with save_scan_results.")


# -- packet tools ------------------------------------------------------------

def store_packet(ctx, job, packet_fields):
    if is_discarded(job):
        raise ToolError(
            f"job {job.get('id')} was discarded (needs handoff: "
            f"{job.get('discard_reason') or 'reason on record'}). "
            "Discarded roles are never tailored or resubmitted.")
    packet = dict(packet_fields)
    # Mandatory writing pass on every packet, whoever drafted it:
    # humanizer plus unslop, U+2014 count zero before it is stored.
    master = ctx.master_resume()
    for field in ("tailored_resume", "resume", "resume_text",
                  "cover_letter", "cover", "reviewer_notes"):
        if packet.get(field):
            packet[field] = _writing_pass(
                str(packet[field]), kind="prose", master=master,
                voice_sample=ctx.voice_sample() or None)["text"]
    packet["writing_gate"] = {
        "humanizer_plus_unslop": "ran",
        "banned_dash_u2014_count": (
            packet_resume(packet) + packet_cover(packet)).count(
                chr(0x2014)),
        "banned_dash_u2013_count": (
            packet_resume(packet) + packet_cover(packet)).count(
                chr(0x2013)),
        "voice_sample_used": bool(ctx.voice_sample()),
    }
    # Cover template bank record plus rendered page count, stamped
    # at store time so the checklist gate has real values. An
    # agent-supplied valid selection wins; otherwise the
    # deterministic selection for this role is recorded.
    bank = _cover_bank()
    supplied_ids = as_list(first(packet, "cover_template_ids",
                                 "coverTemplateIds", default=[]))
    if not supplied_ids or bank.cover_template_problems(
            supplied_ids, first(packet, "cover_bank_version",
                                "coverBankVersion")):
        packet["cover_template_ids"] = [
            t["id"] for t in bank.select_cover_templates(job)]
        packet["cover_bank_version"] = bank.COVER_BANK_VERSION
    if packet_cover(packet):
        packet["cover_rendered_pages"] = bank.cover_rendered_pages(
            packet_cover(packet))
    packet["job_id"] = job.get("id")
    packet.setdefault("created_at", iso_now())
    packet["updated_at"] = iso_now()
    preset_packet = (ctx.automatic_applications().enabled
                     and job.get("decided_by") == "automation")
    if (ctx.submit_mode() == "auto" or preset_packet) \
            and packet.get("status") in (None, "ready"):
        packet["status"] = "approved"
        # Allowed only in Auto mode or under the user's preset.
        packet["decided_by"] = "automation"
        packet["auto_approved"] = True
    else:
        packet.setdefault("status", "ready")
    packet_id = ctx.db.save_packet(packet)
    packet["id"] = packet_id
    # The packet carries the exact CV file to upload, built from
    # the master file. Upload that file; never re-render from text.
    packet["packet_file"] = build_and_store_packet_file(
        ctx, job, packet, packet)
    if packet_status(packet) == "approved":
        set_status(ctx, job, "ready_to_submit")
    ctx.log("packet_saved",
            f"packet {packet_id} for job {job.get('id')} "
            f"status {packet_status(packet)}", job.get("id"))
    return packet


def tool_prepare_packet(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    if job_status(job) != "approved":
        ctx.log("tailoring_refused",
                f"job {job.get('id')} not approved "
                f"(status {job_status(job)})", job.get("id"))
        raise ToolError(
            f"prepare_packet refused: job {job.get('id')} is not approved "
            f"by the user (status: {job_status(job) or 'unknown'}). "
            "Tailoring never runs before role approval.")
    if job.get("eligibility") == "country_restricted" \
            and not job.get("eligibility_overruled"):
        ctx.log("tailoring_refused",
                f"job {job.get('id')} is country-restricted", job.get("id"))
        raise ToolError(
            f"prepare_packet refused: job {job.get('id')} is "
            "country-restricted. The user can overrule the tag; "
            "automation cannot.")
    if job.get("blacklist_keyword"):
        raise ToolError(
            f"prepare_packet refused: job {job.get('id')} is blacklisted "
            f"({job['blacklist_keyword']}).")
    refusal = employer_limit_refusal(ctx, job, "prepare_packet")
    if refusal:
        ctx.log("tailoring_refused", refusal, job.get("id"))
        raise ToolError(refusal)
    master = ctx.master_resume()
    if not master:
        raise ToolError("no master resume saved. Set one with "
                        "update_profile or import_resume_file first.")
    fields = tailor_packet(job, ctx.profile(), master)
    if args.get("accepted_cv_formats"):
        fields["accepted_cv_formats"] = args["accepted_cv_formats"]
    packet = store_packet(ctx, job, fields)
    return {"packet_id": packet.get("id"), "job_id": job.get("id"),
            "status": packet_status(packet),
            "diff_proof": fields["diff_proof"],
            "added_keywords": fields["added_keywords"],
            "missing_keywords": fields["missing_keywords"],
            "keyword_coverage_percent": fields["keyword_coverage_percent"],
            "requirement_evidence_map": fields["requirement_evidence_map"],
            "banned_phrases_found": fields["banned_phrases_found"],
            "tailoring_method": fields["tailoring_method"],
            "packet_file": packet.get("packet_file"),
            "note": "Deterministic stub, no LLM call. Agents may supply "
                    "a better packet through save_packet. Upload the "
                    "exact packet CV file; never re-render it."}


def tool_save_packet(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    if is_discarded(job):
        raise ToolError(
            f"save_packet refused: job {job.get('id')} was discarded "
            "(needs handoff). Discarded roles are never tailored or "
            "resubmitted.")
    refusal = employer_limit_refusal(ctx, job, "save_packet")
    if refusal:
        raise ToolError(refusal)
    resume = str(args.get("tailored_resume") or "")
    cover = str(args.get("cover_letter") or "")
    if not resume or not cover:
        raise ToolError("save_packet needs tailored_resume and cover_letter")
    master = ctx.master_resume()
    removed = diff_removed(master, resume) if master else []
    diff = as_dict(args.get("diff_proof")) or {
        "additions": [], "rewordings": [], "removed": removed,
        "removed_from_master": "nothing" if not removed else removed}
    if removed and not as_list(diff.get("removed")):
        diff["removed"] = removed
        diff["removed_from_master"] = removed
    for key in ("rendered_pdf_pages", "pdf_pages", "rendered_pages",
                "master_pages", "rendered_bytes", "pdf_bytes",
                "master_bytes"):
        if args.get(key) not in (None, ""):
            diff[key] = args[key]
    fields = {
        "tailored_resume": resume,
        "cover_letter": cover,
        "diff_proof": diff,
        "scores": as_dict(args.get("scores")),
        "reviewer_notes": str(args.get("reviewer_notes")
                              or args.get("notes") or ""),
        "requirement_evidence_map": as_list(
            args.get("requirement_evidence_map")),
        "added_keywords": as_list(args.get("added_keywords")),
        "missing_keywords": as_list(args.get("missing_keywords")),
        "keyword_coverage_percent": args.get("keyword_coverage_percent"),
        "specifics": as_list(args.get("specifics"))
        or master_specifics(resume, 3),
        "banned_phrases_found": banned_phrases_in(resume + "\n" + cover),
        "tailoring_method": "agent_supplied",
        "status": "ready",
        "cv_file": args.get("cv_file"),
        "accepted_cv_formats": args.get("accepted_cv_formats"),
    }
    if fields["keyword_coverage_percent"] is None:
        fields["keyword_coverage_percent"] = fields["scores"].get(
            "keyword_coverage_percent")
    packet = store_packet(ctx, job, fields)
    return {"packet_id": packet.get("id"), "job_id": job.get("id"),
            "status": packet_status(packet), "diff_proof": diff,
            "banned_phrases_found": fields["banned_phrases_found"],
            "packet_file": packet.get("packet_file"),
            "note": "Packet still needs materials approval unless Auto "
                    "mode is on. Upload the exact packet CV file; "
                    "never re-render it from text."}


# -- submission tools --------------------------------------------------------

def load_runner():
    """Runner hook: sibling ../runner/. Returns (kind, callable) or None.

    Kinds:
    - "submit_module": ../runner/submit.py submit_application(job,
      packet_files, profile, checklist, ...), the shipped runner.
    - "simple": jaw_runner.submit(job, packet) or runner.submit(job,
      packet), a minimal custom hook (JAW_RUNNER_PATH can point at a
      folder containing jaw_runner.py).
    JAW_RUNNER=off disables the runner entirely (recorded plainly as
    runner_not_installed). Import failure also means not installed.
    """
    if os.environ.get("JAW_RUNNER", "").lower() in ("off", "none", "0"):
        return None
    here = Path(__file__).resolve().parent
    candidates = []
    if os.environ.get("JAW_RUNNER_PATH"):
        candidates.append(Path(os.path.expandvars(os.environ["JAW_RUNNER_PATH"])).expanduser())
    candidates += [here.parent / "runner", here / "runner"]
    for cand in candidates:
        if cand.exists() and str(cand) not in sys.path:
            sys.path.insert(0, str(cand))
    try:
        import jaw_runner  # type: ignore
        fn = getattr(jaw_runner, "submit", None) or getattr(
            jaw_runner, "submit_application", None)
        if callable(fn):
            return ("simple", fn)
    except Exception:
        pass
    try:
        import submit as runner_submit  # type: ignore
        fn = getattr(runner_submit, "submit_application", None)
        if callable(fn):
            return ("submit_module", fn)
    except Exception:
        pass
    return None


def write_packet_files(ctx, job, packet):
    """Write the exact packet CV file for the runner to upload.

    The CV is the stored packet file bytes under its clean
    First-Last-Role-Resume name, never a text re-render. Only a
    labelled text fallback (no master file, user consent true)
    writes resume text, and it says so in the returned metadata."""
    base = Path(os.environ.get("JAW_PACKET_DIR")
                or Path(__file__).resolve().parent / "packet-files")
    folder = base / f"job-{job.get('id')}-packet-{packet.get('id')}"
    folder.mkdir(parents=True, exist_ok=True)
    cover_path = folder / "cover-letter.txt"
    cover_path.write_text(packet_cover(packet), encoding="utf-8")
    get_file = getattr(ctx.db.store, "get_packet_file", None)
    stored = get_file(packet["id"], include_content=True) \
        if callable(get_file) and packet.get("id") else None
    if stored and stored.get("data"):
        filename = stored.get("filename") or (
            "Resume." + str(stored.get("format") or "pdf"))
        resume_path = folder / Path(filename).name
        resume_path.write_bytes(stored["data"])
        return {"cv": str(resume_path),
                "cover_letter": str(cover_path),
                "cv_file": _packet_file_public(stored)}
    resume_path = folder / "resume.txt"
    resume_path.write_text(packet_resume(packet), encoding="utf-8")
    return {"cv": str(resume_path), "cover_letter": str(cover_path),
            "cv_file": _packet_file_public(stored) or {
                "source": "text_fallback_labelled",
                "format": "txt", "filename": "resume.txt"}}


def call_runner(ctx, job, packet, checklist_items):
    """Call the runner hook. Return outcome, confirmation, reason, evidence."""
    loaded = load_runner()
    if loaded is None:
        return None
    kind, fn = loaded
    if kind == "simple":
        result = fn(dict(job), dict(packet))
    else:
        profile = ctx.profile()
        if ctx.voice_sample():
            profile.setdefault("voice_sample", ctx.voice_sample())
        answer_bank = as_dict(profile.get("answer_bank"))
        salary = job.get("salary_answer")
        salary_answer = None
        if isinstance(salary, (int, float)) and salary:
            salary_answer = (f"{job.get('salary_answer_currency') or ''} "
                             f"{salary:g}").strip()
        result = fn(
            {**job, "packet_id": packet.get("id"),
             "apply_url": str(first(job, "apply_url", "job_url",
                                    default="") or "")},
            write_packet_files(ctx, job, packet),
            profile,
            {"all_passed": all(i["passed"] for i in checklist_items),
             "items": checklist_items},
            answer_bank=answer_bank,
            salary_answer=salary_answer,
        )
    result = result if isinstance(result, dict) else {}
    outcome = str(result.get("outcome") or result.get("status") or "blocked")
    confirmation = str(result.get("confirmation")
                       or result.get("confirmation_text") or "")
    reason = str(result.get("reason") or result.get("blocked_reason")
                 or "")
    evidence = result.get("evidence") if isinstance(
        result.get("evidence"), dict) else None
    if outcome == "submitted" and confirmation:
        return ("submitted", confirmation, reason, evidence)
    if outcome in ("submitted", "submitted_unconfirmed"):
        return ("blocked", "",
                reason or "runner reported a send with no confirmation "
                          "wording; not counted as submitted", evidence)
    if outcome == "failed":
        return ("failed", "", reason or "runner failed", evidence)
    if outcome == "needs_email_code":
        instruction = _pipeline_module(
            "email_code").submission_agent_instruction(
                site=domain_of(job_url(job)),
                account_email=ctx.profile().get("email"))
        return ("needs_email_code", "",
                (reason or "site asked for an emailed verification "
                           "code") + ". " + instruction, evidence)
    discard = _pipeline_module("handoff_discard")
    if discard.is_handoff_outcome(outcome):
        # CAPTCHA, login wall, needs_user: a human would have to
        # submit by hand, so the role discards with its reason.
        return ("needs_handoff", "", reason or outcome, evidence)
    # blocked_linkedin (hunt-only route), refused_checklist and the
    # rest: blocked, recorded with the exact reason, never bypassed.
    return ("blocked", "", reason or outcome, evidence)


# -- submission evidence and per-application dispatch ---------------------

def _store(ctx):
    return ctx.db.store


def _redact_submission(value):
    """Server side code redaction for anything stored or logged.

    Reasons, evidence payloads and dispatch attempts pass through
    here, so a verification code an agent pasted into a report is
    scrubbed before storage, whatever outcome it arrived with.
    """
    return _pipeline_module("email_code").redact_mapping(value)


def build_evidence(ctx, job, packet=None, confirmation="",
                   supplied=None, attempt_chain=None):
    """Evidence from what is held. Missing stays missing, labelled."""
    supplied = _redact_submission(dict(supplied or {}))
    if packet is None:
        packet = latest_packet_for(ctx, job.get("id"),
                                   ("approved", "ready", "submitted"))
    answers = []
    list_answers = getattr(_store(ctx), "list_screening_answers", None)
    if callable(list_answers):
        answers = [{"question": a.get("question"),
                    "answer": a.get("answer"),
                    "category": a.get("category")}
                   for a in list_answers(job_id=job.get("id"))]
    dispatch = None
    get_dispatch = getattr(_store(ctx), "get_dispatch", None)
    if callable(get_dispatch):
        dispatch = get_dispatch(job.get("id"))
    evidence = {
        "packet_id": (packet or {}).get("id"),
        "dispatch_id": (dispatch or {}).get("id"),
        "cv_as_sent": packet_resume(packet) if packet else None,
        "cover_letter_as_sent": packet_cover(packet) if packet else None,
        "cover_letter_mode": job.get("cover_letter_mode"),
        "screening_qa": answers,
        "salary_answer": (
            {"value": job.get("salary_answer"),
             "currency": job.get("salary_answer_currency"),
             "source": job.get("salary_answer_source")}
            if job.get("salary_answer") is not None else {}),
        "apply_route": job.get("application_method") or "external_ats",
        "apply_url": job_url(job),
        "submitted_at": iso_now(),
        "confirmation_receipt": confirmation,
        "attempt_chain": attempt_chain or (
            (dispatch or {}).get("attempts") or []),
        "source": "live",
    }
    get_file = getattr(_store(ctx), "get_packet_file", None)
    packet_file = get_file(packet["id"]) if callable(get_file) \
        and packet and packet.get("id") else None
    if packet_file:
        evidence.update({
            "cv_file_sha256": packet_file.get("sha256"),
            "cv_file_size_bytes": packet_file.get("size_bytes"),
            "cv_file_page_count": packet_file.get("page_count"),
            "cv_file_format": packet_file.get("format"),
            "cv_filename": packet_file.get("filename"),
            "cv_master_sha256": packet_file.get("master_sha256"),
            "cv_design_proof": {
                "source": packet_file.get("source"),
                "master_format": packet_file.get("master_format"),
                "flags": packet_file.get("flags") or [],
                **(packet_file.get("proof") or {})},
        })
    for key, value in supplied.items():
        if value not in (None, "", []):
            evidence[key] = value
    return evidence


def record_evidence(ctx, job, packet=None, confirmation="",
                    supplied=None, attempt_chain=None):
    """Record immutable evidence, labelled incomplete if gaps remain.

    The send already happened when this runs, so a gap must not erase
    the record: it is stored incomplete with missing fields named.
    Recording with no evidence at all is refused by the store unless
    this labelled path is used, and the label travels with the row.
    """
    store = _store(ctx)
    existing = store.get_submission_evidence(job.get("id"))
    if existing is not None:
        return existing
    evidence = build_evidence(ctx, job, packet, confirmation,
                              supplied, attempt_chain)
    return store.record_submission_evidence(
        job.get("id"), evidence, allow_incomplete=True)


def ensure_dispatch(ctx, job, packet=None):
    store = _store(ctx)
    return store.create_dispatch(
        job.get("id"),
        packet_id=(packet or {}).get("id") if packet else None)


def site_starts(ctx):
    """Submission starts inside the rolling hour, by site."""
    starts = {}
    store = _store(ctx)
    for task in store.list_dispatch():
        stamp = task.get("started_at") or task.get("dispatched_at")
        if stamp and task.get("status") in (
                "running", "completed", "blocked", "failed"):
            starts.setdefault(task.get("site") or "unknown site",
                              []).append(stamp)
    return starts


def _notification_summary(note):
    if not note:
        return None
    payload = note.get("payload") or {}
    return {"id": note["id"], "evidence_id": note.get("evidence_id"),
            "job_id": note.get("job_id"), "status": note["status"],
            "channel": note["channel"],
            "tracker_url": payload.get("tracker_url"),
            "message": payload.get("message"),
            "suppressed_reason": note.get("suppressed_reason"),
            "deferred_until": note.get("deferred_until"),
            "attempts": note.get("attempts"),
            "last_error": note.get("last_error")}


def _pending_notifications_block(ctx):
    """Alert outbox honestly: due, deferred, failed, sent apart."""
    empty = {"pending_due": 0, "pending_deferred": 0,
             "pending_total": 0, "failed": 0, "sent": 0,
             "suppressed": 0, "notifications": [],
             "instruction": "No submission alerts are waiting."}
    try:
        store = _store(ctx)
        pending = store.list_pending_notifications()
        deferred = store.list_pending_notifications(
            include_deferred=True)
        report = {}
        if callable(getattr(store, "notification_report", None)):
            report = store.notification_report() or {}
    except Exception:
        return empty
    counts = report.get("counts") or report
    deferred_only = max(0, len(deferred) - len(pending))
    return {
        "pending_due": len(pending),
        "pending_deferred": int(counts.get(
            "pending_deferred", deferred_only) or 0),
        "pending_total": int(counts.get(
            "pending_total", len(deferred)) or 0),
        "failed": int(counts.get("failed", 0) or 0),
        "sent": int(counts.get("sent", 0) or 0),
        "suppressed": int(counts.get("suppressed", 0) or 0),
        "notifications": [_notification_summary(n) for n in pending],
        "instruction": (
            "Send each pending alert to the user now, one message "
            "per submission with its tracker link, then call "
            "mark_notification_sent for each. Never batch alerts "
            "into one digest message.") if pending else
            "No submission alerts are waiting."}


def record_submission_result(ctx, job, outcome, confirmation="",
                             reason="", evidence=None, packet=None,
                             attempt_chain=None):
    outcome = str(outcome or "").lower()
    reason = _redact_submission(str(reason or ""))
    evidence = _redact_submission(evidence) if evidence else evidence
    if outcome in ("submitted", "applied", "confirmed", "success"):
        if not confirmation:
            raise ToolError("a submitted outcome needs the exact "
                            "confirmation wording as proof")
        record = record_evidence(ctx, job, packet, confirmation,
                                 evidence, attempt_chain)
        job = set_status(ctx, job, "applied",
                         confirmation=confirmation, applied_at=iso_now(),
                         submission_outcome="submitted")
        job["submission_evidence"] = {
            "id": record.get("id"),
            "completeness": record["completeness"],
            "missing_fields": record["missing_fields"],
            "content_hash": record["content_hash"]}
        get_note = getattr(_store(ctx),
                           "get_notification_for_evidence", None)
        note = get_note(record.get("id")) \
            if callable(get_note) and record.get("id") else None
        if note is not None:
            job["notification"] = _notification_summary(note)
        ctx.log("submission_confirmed",
                f"job {job.get('id')}: {confirmation} "
                f"(evidence {record['completeness']}"
                + (f", missing {', '.join(record['missing_fields'])}"
                   if record["missing_fields"] else "") + ")",
                job.get("id"))
    elif _pipeline_module("handoff_discard").is_handoff_outcome(outcome):
        discarded = ctx.db.discard_job(
            job.get("id"), reason or outcome, source="handoff")
        return discarded
    elif outcome == "needs_email_code":
        # Not a discard and not a failure: the agent checks the
        # mailbox, enters the fresh code, and retries this role.
        safe_reason = _pipeline_module("email_code").redact_codes(
            reason or outcome)
        job = set_status(ctx, job, "ready_to_submit",
                         submission_outcome=outcome,
                         submission_reason=safe_reason)
        ctx.log("submission_needs_email_code",
                f"job {job.get('id')}: {safe_reason}"[:500],
                job.get("id"))
    elif outcome in ("blocked", "failed", "runner_not_installed"):
        status = "blocked" if outcome == "blocked" else job_status(job)
        if outcome == "failed":
            status = "failed"
        # runner_not_installed keeps the role ready; nothing was sent.
        job = set_status(ctx, job, status or "ready_to_submit",
                         submission_outcome=outcome,
                         submission_reason=reason or outcome)
        ctx.log("submission_blocked" if outcome == "blocked"
                else "submission_outcome",
                f"job {job.get('id')}: {outcome} {reason}".strip(),
                job.get("id"))
    else:
        raise ToolError(f"unknown submission outcome: {outcome!r}. Use "
                        "submitted, blocked, failed, "
                        "needs_email_code, or needs_handoff "
                        "(discards the role with its reason).")
    return job


def attempt_submission(ctx, job):
    """Checklist gate, then runner hook. Never fakes a send."""
    if is_discarded(job):
        return {"job_id": job.get("id"), "outcome": "discarded",
                "reason": "discarded needs-handoff role; never "
                          "resubmitted"}
    guard = employer_limit_decision(ctx, job, persist_label=True)
    if not guard.allowed:
        existing = _store(ctx).get_dispatch(job.get("id"))
        if existing and existing["status"] not in (
                "completed", "discarded"):
            _store(ctx).update_dispatch(
                job.get("id"), "queued", wait_reason=guard.label)
        return {"job_id": job.get("id"),
                "outcome": "queued_employer_limit",
                "reason": guard.label, "label": guard.label,
                "open_count": guard.open_count,
                "opens_on": guard.opens_on,
                "employer_limit": guard.to_dict()}
    packet = latest_packet_for(ctx, job.get("id"), ("approved", "ready"))
    if not packet:
        return {"job_id": job.get("id"), "outcome": "no_packet",
                "reason": "no packet found for this role"}
    checks = _pipeline_module("checklist_checks")
    cleaned = checks.clean_legacy_packet(packet)
    if cleaned["banned_dash_removed"]:
        packet = cleaned["packet"]
        try:
            ctx.db.update_packet(packet)
        except Exception:
            pass  # cleaned copy still gets checked below
        ctx.log("legacy_packet_cleaned",
                f"job {job.get('id')} packet {packet.get('id')}: "
                f"{cleaned['banned_dash_removed']} banned dash "
                "rewritten, checklist rerun", job.get("id"))
    items = run_checklist(ctx, job, packet)
    ctx.db.save_checklist(packet.get("id"), items)
    failed = [i for i in items if not i["passed"]]
    if failed:
        names = [f["name"] for f in failed]
        ctx.log("checklist_blocked",
                f"job {job.get('id')} packet {packet.get('id')} failed: "
                + ", ".join(names), job.get("id"))
        return {"job_id": job.get("id"), "packet_id": packet.get("id"),
                "outcome": "checklist_blocked", "failed_items": failed,
                "self_heal_plan": checks.self_heal_plan(items),
                "checklist": items}
    if load_runner() is None:
        record_submission_result(
            ctx, job, "runner_not_installed",
            reason="runner not installed or disabled (JAW_RUNNER=off); "
                   "checklist passed, nothing was sent, role stays ready")
        return {"job_id": job.get("id"), "packet_id": packet.get("id"),
                "outcome": "runner_not_installed", "checklist": items,
                "note": "Checklist passed. No runner is available, so "
                        "nothing was sent. The role stays ready."}
    dispatch = ensure_dispatch(ctx, job, packet)
    _store(ctx).update_dispatch(
        job.get("id"), "running",
        wait_reason="running: one agent for this application",
        attempt={"at": iso_now(), "event": "attempt_started",
                 "site": dispatch.get("site")})
    job = set_status(ctx, job, "submitting", submitting_since=iso_now())
    ctx.log("submission_started",
            f"job {job.get('id')} via {domain_of(job_url(job))}",
            job.get("id"))
    try:
        outcome, confirmation, reason, runner_evidence = call_runner(
            ctx, job, packet, items)
    except Exception as exc:  # runner failure is recorded, never hidden
        _store(ctx).update_dispatch(
            job.get("id"), "failed", wait_reason=f"runner error: {exc}",
            attempt={"at": iso_now(), "event": "failed",
                     "reason": str(exc)})
        record_submission_result(ctx, job, "failed",
                                 reason=f"runner error: {exc}")
        return {"job_id": job.get("id"), "outcome": "failed",
                "reason": f"runner error: {exc}", "checklist": items}
    dispatch_status = {"submitted": "completed",
                       "needs_handoff": "discarded",
                       "needs_email_code": "queued",
                       "blocked": "blocked",
                       "failed": "failed"}.get(outcome, "blocked")
    task = _store(ctx).update_dispatch(
        job.get("id"), dispatch_status,
        wait_reason=_redact_submission(reason or outcome),
        result={"outcome": outcome, "confirmation": confirmation},
        attempt=_redact_submission(
            {"at": iso_now(), "event": outcome,
             "confirmation": confirmation, "reason": reason}))
    updated = record_submission_result(
        ctx, job, outcome, confirmation, reason, packet=packet,
        evidence=runner_evidence,
        attempt_chain=task.get("attempts"))
    return {"job_id": job.get("id"), "packet_id": packet.get("id"),
            "dispatch_id": task.get("id"),
            "agent_instruction": _pipeline_module(
                "email_code").submission_agent_instruction(
                    site=domain_of(job_url(job)),
                    account_email=ctx.profile().get("email")),
            "outcome": outcome, "confirmation": confirmation,
            "reason": reason, "checklist": items,
            "submission_evidence": updated.get("submission_evidence"),
            "notification": updated.get("notification"),
            "pending_notifications": _pending_notifications_block(ctx)}


def tool_submit_all_ready(ctx, args):
    """One agent per submittable application, dispatched under caps.

    The checklist runs before any dispatch record exists. Passing
    roles, and roles blocked only by the site cap, get a dispatch
    record and an agent under the CPU and load concurrency cap and
    the per-site cap of 5 starts per hour. Unhealable blocks (user
    knockout review, duplicate, eligibility) are marked waiting:
    no new dispatch record, no agent, never requeued pass after
    pass. Healable blocks go to self-heal with their plan, also
    without an agent. No batch is claimed.
    """
    watchdog = tool_check_stuck_submissions(ctx, {})
    ready = [j for j in ctx.db.list_jobs()
             if job_status(j) == "ready_to_submit"
             and not is_discarded(j)]
    if ctx.submit_mode() == "auto" or \
            ctx.automatic_applications().enabled:
        for job in ctx.db.list_jobs():
            if job_status(job) == "approved" and not is_discarded(job) \
                    and job not in ready and latest_packet_for(
                        ctx, job.get("id"), ("ready", "approved")):
                ready.append(job)
    ready.sort(key=lambda j: (RING_ORDER.get(
        normalise_ring(j.get("ring")), 9), str(j.get("id"))))
    checks = _pipeline_module("checklist_checks")
    records = []
    by_id = {}
    waiting = []
    blocked_healable = []
    employer_limit_queued = []
    history = employer_limit_history(ctx)
    for job in ready:
        guard = employer_limit_decision(
            ctx, job, persist_label=True, history=history)
        if not guard.allowed:
            employer_limit_queued.append({
                "job_id": job.get("id"), "company": job_company(job),
                "title": job_title(job), "label": guard.label,
                "open_count": guard.open_count,
                "opens_on": guard.opens_on})
            existing = _store(ctx).get_dispatch(job.get("id"))
            if existing and existing["status"] not in (
                    "completed", "discarded"):
                _store(ctx).update_dispatch(
                    job.get("id"), "queued", wait_reason=guard.label)
            continue
        packet = latest_packet_for(ctx, job.get("id"),
                                   ("approved", "ready"))
        if not packet:
            waiting.append({"job_id": job.get("id"),
                            "reason": "waiting: no packet",
                            "failed_items": []})
            continue
        items = run_checklist(ctx, job, packet)
        ctx.db.save_checklist(packet.get("id"), items)
        failed = [i for i in items if not i["passed"]]
        failed_names = [i["name"] for i in failed]
        caps_only = failed_names == ["rate_caps_respected"]
        if failed and not caps_only:
            plan = checks.self_heal_plan(items)
            unhealable = all(entry["waiting"] for entry in plan)
            reason = ("waiting: " if unhealable else
                      "self-heal: ") + ", ".join(failed_names)
            entry = {"job_id": job.get("id"), "reason": reason,
                     "failed_items": failed_names,
                     "self_heal_plan": plan}
            (waiting if unhealable else blocked_healable).append(entry)
            existing = _store(ctx).get_dispatch(job.get("id"))
            if existing and existing["status"] not in (
                    "completed", "discarded"):
                _store(ctx).update_dispatch(
                    job.get("id"), "waiting", wait_reason=reason)
            continue
        task = ensure_dispatch(ctx, job, packet)
        if task["status"] in ("completed", "discarded"):
            continue
        if task["status"] != "queued":
            task = _store(ctx).update_dispatch(
                job.get("id"), "queued",
                wait_reason="queued for dispatch")
        records.append(task)
        by_id[job.get("id")] = job
    dispatch_module = _pipeline_module("dispatch")
    results = []
    queued_assignments = []
    pending = list(records)
    while pending:
        for _r in pending:
            _r["form_filling_guide"] = _store(ctx).get_form_filling_guide()
        plan = dispatch_module.plan_dispatch(
            pending, site_starts(ctx))
        dispatched = [a for a in plan["assignments"]
                      if a["status"] == "dispatched"]
        queued_assignments = [a for a in plan["assignments"]
                              if a["status"] == "queued"]
        if not dispatched:
            break
        for assignment in dispatched:
            job = by_id[assignment["job_id"]]
            _store(ctx).update_dispatch(
                job.get("id"), "dispatched",
                wait_reason=assignment["wait_reason"])
            try:
                results.append(attempt_submission(ctx, job))
            except Exception as exc:  # one agent fails, others continue
                results.append({"job_id": job.get("id"),
                                "outcome": "failed",
                                "reason": str(exc)})
        done_ids = {r["job_id"] for r in results}
        pending = [r for r in pending
                   if r["job_id"] not in done_ids]
        # Refresh queued records so the next plan sees live state.
        pending = [_store(ctx).get_dispatch(r["job_id"])
                   for r in pending]
        pending = [r for r in pending if r and r["status"] == "queued"]
    for assignment in queued_assignments:
        if assignment["job_id"] in {r["job_id"] for r in results}:
            continue
        _store(ctx).update_dispatch(
            assignment["job_id"], "queued",
            wait_reason=assignment["wait_reason"],
            eta_at=assignment.get("eta_at"))
    report = _store(ctx).dispatch_report()
    summary = (f"dispatch records {len(records)}, "
               f"sends attempted {len(results)}, confirmed "
               f"{sum(1 for r in results if r['outcome'] == 'submitted')}, "
               f"blocked {sum(1 for r in results if 'blocked' in r['outcome'])}, "
               f"waiting {len(waiting)}, "
               f"self-heal {len(blocked_healable)}, "
               f"dispatched {report['dispatched']}, "
               f"running {report['running']}, "
               f"queued {report['queued']}")
    summary = _writing_pass(summary, kind="ui")["text"]
    ctx.log("submit_dispatch", summary)
    return {"results": results, "watchdog": watchdog,
            "summary": summary,
            "dispatch": {k: report.get(k, 0) for k in
                         ("total", "counts", "dispatched", "running",
                          "queued", "waiting", "wait_reasons")},
            "queued": queued_assignments,
            "employer_limit_queued": employer_limit_queued,
            "waiting": waiting,
            "blocked_healable": blocked_healable,
            "pending_notifications": _pending_notifications_block(ctx)}


def tool_request_submission(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    if is_discarded(job):
        raise ToolError(
            f"request_submission refused: job {job.get('id')} was "
            "discarded (needs handoff). Discarded roles are never "
            "resubmitted.")
    if job_status(job) not in ("ready_to_submit", "approved"):
        raise ToolError(
            f"request_submission refused: job {job.get('id')} status is "
            f"{job_status(job) or 'unknown'}, not ready to submit. The "
            "packet must be approved first (or Auto mode on).")
    result = attempt_submission(ctx, job)
    if result["outcome"] == "checklist_blocked":
        raise ToolError(
            "checklist hard fail for job "
            f"{job.get('id')}: "
            + ", ".join(f["name"] for f in result["failed_items"])
            + ". No send started. Details: "
            + "; ".join(f"{f['name']}: {f['detail']}"
                        for f in result["failed_items"]))
    return result


def tool_save_submission_result(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    supplied = args.get("evidence") if isinstance(
        args.get("evidence"), dict) else {
        k: args.get(k) for k in (
            "cv_as_sent", "cover_letter_as_sent", "screening_qa",
            "salary_answer", "apply_route", "apply_url",
            "submitted_at", "attempt_chain") if args.get(k)}
    job = record_submission_result(
        ctx, job, args.get("outcome"),
        confirmation=str(args.get("confirmation") or ""),
        reason=str(args.get("reason") or ""), evidence=supplied)
    return {"job_id": job.get("id"), "status": job_status(job),
            "submission_evidence": job.get("submission_evidence"),
            "outcome": job.get("submission_outcome"),
            "discarded": is_discarded(job),
            "discard_reason": job.get("discard_reason"),
            "notification": job.get("notification"),
            "pending_notifications": _pending_notifications_block(ctx)}


def tool_check_stuck_submissions(ctx, args):
    stuck = [j for j in ctx.db.list_jobs() if is_stuck(j)]
    results = []
    for job in stuck:
        # No email lane is wired into this server, so no confirmation can
        # be found here. Say so plainly; queue one retry only.
        retries = int(job.get("retry_count") or 0)
        if retries < 1:
            job = set_status(
                ctx, job, "ready_to_submit", retry_count=retries + 1,
                submission_outcome="failed",
                submission_reason="submission agent gave no result; "
                                  "email confirmation check not configured "
                                  "in this server; one retry queued")
            results.append({"job_id": job.get("id"),
                            "outcome": "failed_retry_queued"})
        else:
            job = set_status(
                ctx, job, "failed",
                submission_outcome="failed",
                submission_reason="submission agent gave no result; "
                                  "retry already used")
            results.append({"job_id": job.get("id"), "outcome": "failed"})
        ctx.log("watchdog", f"job {job.get('id')} stuck over "
                f"{STUCK_AFTER_HOURS}h: {results[-1]['outcome']}",
                job.get("id"))
    return {"stuck_count": len(stuck), "results": results,
            "email_check": "not_configured_in_this_server"}


def tool_refresh_application_status(ctx, args):
    email_lane = ctx.db.get_setting("email_lane", None) or \
        ctx.profile().get("email_lane")
    if not email_lane:
        ctx.log("application_status_check",
                "not configured: no email lane set")
        return {"status": "not_configured",
                "note": "No email lane is configured, so inbox checks "
                        "cannot run. Nothing was invented. Set an email "
                        "lane in profile settings or check the inbox "
                        "through your agent and record outcomes with "
                        "save_submission_result."}
    return {"status": "email_lane_named_but_not_wired",
            "email_lane": str(email_lane),
            "note": "This server does not read email itself. The agent "
                    "reads the inbox and records what it finds with "
                    "save_submission_result."}


def tool_send_heartbeat(ctx, args):
    state = tool_get_workflow_state(ctx, {})
    discard_module = _pipeline_module("handoff_discard")
    discarded_jobs = [j for j in ctx.db.list_jobs() if is_discarded(j)]
    auto_today = _automatic_approvals_today(ctx)
    lines = [
        f"Heartbeat {iso_now()}",
        f"Waiting for approval: {len(state['awaiting_approval'])}",
        f"Packets waiting: {len(state['packets_ready'])}",
        f"Ready to submit: {len(state['ready_to_submit'])}",
        f"Blocked: {len(state['blocked'])}; stuck: {len(state['stuck'])}",
        f"Active sitting total: "
        f"{state['sitting_totals']['active_total']} "
        f"(discarded needs-handoff roles never count)",
        f"Automatic applications: "
        f"{'ON' if state['automatic_applications']['enabled'] else 'OFF'}"
        f"; auto-approved today: {auto_today}",
        f"Counts by status: {state['counts_by_status']}",
    ]
    lines += discard_module.digest_lines(discarded_jobs)
    digest = _writing_pass("\n".join(lines), kind="digest")["text"]
    ctx.log("heartbeat", digest.replace("\n", " | "))
    return {"digest": digest, "sent_externally": False,
            "note": "Digest built and logged. This server sends no "
                    "external message; the agent delivers it."}



# -- automatic applications and handoff discard ------------------------------
#
# The toggle ships OFF. set_automatic_applications is user-only: an
# agent can read the preset and evaluate a role against it, and can
# never turn it on. When ON, drive_workflow auto-approves fitting
# roles with parameter-match proof in the audit log, then the normal
# tailor and send passes run under the per-site hourly pace and
# checklist. There is no daily application cap or ceiling.

def _automatic_approvals_today(ctx) -> int:
    today = now_utc().date().isoformat()
    count = 0
    for event in ctx.db.list_events(500):
        if str(first(event, "type", "event_type", default="")) != \
                "automatic_application_approved":
            continue
        when = parse_dt(first(event, "created_at", "at", "timestamp"))
        if when and when.date().isoformat() == today:
            count += 1
    return count


def _host_starts_last_hour(ctx, job) -> int:
    site = domain_of(job_url(job))
    recent = 0
    for event in ctx.db.list_events(500):
        if str(first(event, "type", "event_type", default="")) != \
                "submission_started":
            continue
        when = parse_dt(first(event, "created_at", "at", "timestamp"))
        msg = str(first(event, "message", default="") or "")
        if when and when >= now_utc() - timedelta(hours=1) and \
                (not site or site in msg):
            recent += 1
    return recent


def _is_duplicate(ctx, job) -> bool:
    """Duplicate guard: company+title+location, and URL."""
    for other in ctx.db.list_jobs():
        if str(other.get("id")) == str(job.get("id")):
            continue
        if job_status(other) not in ("applied", "submitting"):
            continue
        if _yc_module().is_duplicate_of(job, other):
            return True
    return False



# -- per-employer application limits -------------------------------------
#
# The user may record an employer's own cap in config: at most
# max_open open (receipted, not rejected, not withdrawn)
# applications inside a rolling window_days window, plus a
# rejection_pause_days pause after any rejection. The guard in
# pipeline.employer_limits is generic; the stored setting is
# employer_application_limits. A blocked role stays queued with a
# label naming the employer, the open count, and the opening date.
# It blocks auto approve, tailoring, and sending alike. No config
# means no change.

def employer_limit_config(ctx):
    """Stored employer limit config, or None when never set."""
    stored = ctx.db.get_setting("employer_application_limits", None)
    if stored is None:
        stored = ctx.profile().get("employer_application_limits")
    return stored


def employer_limit_history(ctx):
    """Application records for the guard, evidence attached.

    Jobs carry company, status, applied date, confirmation text,
    and the latest word. Submission evidence adds the receipt and
    its date for roles sent through this server.
    """
    jobs = [dict(job) for job in ctx.db.list_jobs()]
    evidence_by_job = {}
    store = getattr(ctx.db, "store", None)
    list_evidence = getattr(store, "list_submission_evidence", None)
    if callable(list_evidence):
        try:
            for row in list_evidence():
                evidence_by_job[str(row.get("job_id"))] = row
        except Exception:
            evidence_by_job = {}
    for job in jobs:
        evidence = evidence_by_job.get(str(job.get("id")))
        if evidence:
            job["submission_evidence"] = evidence
    return jobs


def employer_limit_decision(ctx, job, *, persist_label=False,
                            history=None):
    """Guard decision for one role under the stored config.

    Invalid stored config fails closed with a queued label naming
    the problem, so a hand-edited rule never silently stops
    applying. With ``persist_label``, a block writes its label to
    the role's blocked reason and an allowed role clears a stale
    employer-limit label it no longer earns.
    """
    module = _pipeline_module("employer_limits")
    config = employer_limit_config(ctx)
    try:
        decision = module.evaluate(
            config, job,
            history if history is not None
            else employer_limit_history(ctx))
    except ValueError as exc:
        decision = module.EmployerLimitDecision(
            allowed=False, queued=True,
            employer=str(job_company(job) or ""),
            reasons=["employer_limit_config_invalid"],
            label=("Queued: employer limit config is invalid ("
                   f"{exc}); fix employer_application_limits "
                   "before this role can move"))
    if persist_label and job.get("id") is not None:
        current = ctx.db.get_job(job.get("id")) or dict(job)
        label = decision.label if not decision.allowed else ""
        stale = str(current.get("blocked_reason") or "").startswith(
            "Queued: employer")
        changed = (label and current.get("blocked_reason") != label) \
            or (not label and stale)
        if changed:
            current["blocked_reason"] = label
            try:
                ctx.db.update_job(current)
            except Exception:
                pass  # the decision still blocks; the label is display
            if not decision.allowed:
                ctx.log("employer_limit_queued", decision.label,
                        job.get("id"),
                        metadata={"employer_limit":
                                  decision.to_dict()})
    return decision


def employer_limit_refusal(ctx, job, action):
    """ToolError text when the guard queues ``job``, else None."""
    decision = employer_limit_decision(ctx, job, persist_label=True)
    if decision.allowed:
        return None
    return f"{action} refused: {decision.label}."

def evaluate_preset(ctx, job, submissions_today=None, history=None):
    # submissions_today is accepted for older callers and ignored:
    # there is no daily application cap or ceiling.
    module = _pipeline_module("auto_apply")
    preset = ctx.automatic_applications()
    evidence = yc_exception_evidence(ctx, job)
    if evidence and not job.get("yc_no_date_exception"):
        job = {**job, "yc_no_date_exception": evidence}
    return module.evaluate_automatic_application(
        preset, job,
        host_starts_last_hour=_host_starts_last_hour(ctx, job),
        duplicate=_is_duplicate(ctx, job),
        employer_limits=employer_limit_config(ctx),
        application_history=history if history is not None
        else employer_limit_history(ctx))


def tool_get_automatic_applications(ctx, args):
    preset = ctx.automatic_applications()
    return {"automatic_applications": preset.to_dict(),
            "employer_application_limits":
                employer_limit_config(ctx) or [],
            "auto_approved_today": _automatic_approvals_today(ctx),
            "note": "OFF unless the user turned it on in Settings "
                    "or through set_automatic_applications. Nobody "
                    "enables it for the user."}


def tool_set_automatic_applications(ctx, args):
    ctx.require_user("set_automatic_applications", args)
    module = _pipeline_module("auto_apply")
    current = ctx.automatic_applications().to_dict()
    supplied = args.get("settings") if isinstance(
        args.get("settings"), dict) else {
        k: v for k, v in args.items()
        if k not in ("user_token", "user_initiated", "settings")}
    merged = {**current, **supplied}
    # Keyword lists live in Settings; do not freeze a copy into the
    # preset unless the user supplied preset-specific lists.
    if "whitelist" not in supplied:
        merged["whitelist"] = []
    if "blacklist" not in supplied:
        merged["blacklist"] = []
    try:
        preset = module.AutomaticApplications.from_dict(merged)
    except ValueError as exc:
        raise ToolError(f"automatic applications settings refused: {exc}")
    if preset.enabled and not current["enabled"]:
        preset = preset.turned_on(at=iso_now())
    if not preset.enabled:
        preset = preset.turned_off()
    stored = preset.to_dict()
    ctx.db.set_setting("automatic_applications", stored)
    ctx.log("automatic_applications_setting",
            "automatic applications turned "
            + ("ON by the user with preset parameters" if preset.enabled
               else "OFF by the user")
            + f": fit >= {preset.fit_threshold:g}, rings "
            + ", ".join(preset.rings)
            + ", no daily application cap",
            metadata={"automatic_applications": stored})
    return {"automatic_applications": stored,
            "note": "Preset saved. No daily application cap; the "
                    "per-site hourly pace, the 16-item checklist, "
                    "LinkedIn hunt-only, no duplicates and the "
                    "CAPTCHA stop still apply to every send."}


def tool_evaluate_automatic_application(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    decision = evaluate_preset(ctx, job)
    return {"job_id": job.get("id"), **decision.to_dict(),
            "note": "Read-only evaluation. Nothing was approved; "
                    "drive_workflow applies the preset when it is ON."}


def tool_discard_handoff_role(ctx, args):
    """Discard one needs-handoff role with its reason.

    Not user-only: recording a handoff outcome is pipeline work,
    and discarding can only remove work, never approve or send it.
    """
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    reason = str(args.get("reason") or "needs handoff")
    discarded = ctx.db.discard_job(job.get("id"), reason,
                                   source="handoff")
    module = _pipeline_module("handoff_discard")
    return {"job_id": discarded.get("id"), "status": "discarded",
            "discard_reason": discarded.get("discard_reason"),
            "digest_line": module.digest_line(discarded),
            "note": "Out of every active queue, record kept, never "
                    "resubmitted, named in the digest."}


def release_yc_no_date_exceptions(ctx):
    """Release held YC no-date roles into the pipeline.

    A pending role parked in manual browse only for its missing
    posting date moves to awaiting approval when the YC no-date
    exception applies, with the labelled evidence stamped on the
    role. Blacklisted, country-restricted, closed and discarded
    roles stay where they are. Approval itself is unchanged: the
    user, or the automatic preset, still decides.
    """
    released = []
    for job in ctx.db.list_jobs():
        if is_discarded(job) or job.get("closed_at"):
            continue
        if job_status(job) != "manual_browse":
            continue
        if job.get("blacklist_keyword") or str(
                job.get("eligibility") or "") == "country_restricted":
            continue
        evidence = yc_exception_evidence(ctx, job)
        if not evidence:
            continue
        job = dict(job)
        job["yc_no_date_exception"] = evidence
        job["status"] = "pending"
        job["workflow_stage"] = "awaiting_approval"
        label = evidence["label"]
        if label not in str(job.get("fit_reason") or ""):
            job["fit_reason"] = (
                f"{job['fit_reason']}; {label}"
                if job.get("fit_reason") else label)
        job["updated_at"] = iso_now()
        ctx.db.update_job(job)
        ctx.log("yc_no_date_exception_released",
                evidence["detail"], job.get("id"))
        released.append(job.get("id"))
    return released


def auto_approve_pass(ctx):
    """Auto-approve preset-fitting roles. OFF means a plain no-op."""
    released = release_yc_no_date_exceptions(ctx)
    preset = ctx.automatic_applications()
    if not preset.enabled:
        return {"enabled": False, "auto_approved_job_ids": [],
                "employer_limit_queued": [],
                "evaluated": 0,
                "yc_no_date_released_job_ids": released,
                "note": "Automatic applications OFF. Manual "
                        "approval guard unchanged."}
    module = _pipeline_module("auto_apply")
    approved, evaluated = [], 0
    skipped_duplicates = []
    employer_limit_queued = []
    # Same company and title auto-approves once. A twin already
    # approved, ready, submitting or applied blocks the copy, and
    # so does a twin approved earlier in this same pass.
    seen_keys = set()
    for other in ctx.db.list_jobs():
        if job_status(other) in ("approved", "ready_to_submit",
                                 "submitting", "applied") and \
                not is_discarded(other):
            seen_keys |= _yc_module().duplicate_keys(other)
    today_count = _automatic_approvals_today(ctx)
    candidates = [j for j in ctx.db.list_jobs()
                  if job_status(j) in ("awaiting_approval",
                                       "manual_browse")
                  and not is_discarded(j)]
    candidates.sort(key=lambda j: (RING_ORDER.get(
        normalise_ring(j.get("ring")), 9), str(j.get("id"))))
    history = employer_limit_history(ctx)
    for job in candidates:
        evaluated += 1
        decision = evaluate_preset(ctx, job, history=history)
        if not decision.auto_approved:
            if any(reason.startswith("employer_limit")
                   for reason in decision.reasons):
                guard = employer_limit_decision(
                    ctx, job, persist_label=True, history=history)
                employer_limit_queued.append({
                    "job_id": job.get("id"),
                    "company": job_company(job),
                    "title": job_title(job),
                    "label": guard.label,
                    "open_count": guard.open_count,
                    "opens_on": guard.opens_on})
            continue
        keys = _yc_module().duplicate_keys(job)
        if keys & seen_keys and job_company(job) and job_title(job):
            skipped_duplicates.append({
                "job_id": job.get("id"), "company": job_company(job),
                "title": job_title(job),
                "reason": "duplicate_url_or_company_title_location_"
                          "auto_approve_once"})
            continue
        seen_keys |= keys
        audit = module.build_audit_record(decision, job, preset,
                                          at=iso_now())
        ctx.db.approve_job_automatic(job.get("id"), audit)
        approved.append(job.get("id"))
        today_count += 1
    return {"enabled": True, "auto_approved_job_ids": approved,
            "yc_no_date_released_job_ids": released,
            "skipped_duplicates": skipped_duplicates,
            "employer_limit_queued": employer_limit_queued,
            "evaluated": evaluated,
            "auto_approved_today": today_count,
            "note": "Each auto-approval carries parameter-match "
                    "proof in the audit log. No daily application "
                    "cap; tailoring and sending still run the "
                    "per-site hourly pace and the 16-item checklist."}


# -- per-application dispatch drivers -------------------------------------

def tailor_batch(ctx):
    """One dispatch record per approved application, then tailor.

    The name stays for callers. The model does not: no batch is
    claimed, each approved role creates its own dispatch task and
    agent record, and tailoring runs one application at a time
    inside the governed concurrency cap. The same dispatch record
    carries the application through submission and evidence.
    """
    approved = [j for j in ctx.db.list_jobs()
                if job_status(j) == "approved" and not is_discarded(j)
                and not latest_packet_for(ctx, j.get("id"),
                                          ("ready", "approved"))]
    approved.sort(key=lambda j: (RING_ORDER.get(
        normalise_ring(j.get("ring")), 9), str(j.get("id"))))
    queued_results = []
    movable = []
    history = employer_limit_history(ctx)
    for job in approved:
        guard = employer_limit_decision(
            ctx, job, persist_label=True, history=history)
        if guard.allowed:
            movable.append(job)
        else:
            ensure_dispatch(ctx, job)
            _store(ctx).update_dispatch(
                job.get("id"), "queued", wait_reason=guard.label)
            queued_results.append({
                "job_id": job.get("id"),
                "outcome": "queued_employer_limit",
                "label": guard.label, "open_count": guard.open_count,
                "opens_on": guard.opens_on})
    approved = movable
    records = [ensure_dispatch(ctx, job) for job in approved]
    dispatch_module = _pipeline_module("dispatch")
    plan = dispatch_module.plan_dispatch(records, {})
    results = []
    for job in approved:
        _store(ctx).update_dispatch(
            job.get("id"), "running",
            wait_reason="tailoring: one agent for this application",
            attempt={"at": iso_now(), "event": "tailoring_started"})
        try:
            result = tool_prepare_packet(ctx, {"job_id": job.get("id")})
        except ToolError as exc:
            result = {"job_id": job.get("id"), "error": str(exc)}
        results.append(result)
        if "packet_id" in result:
            _store(ctx).update_dispatch(
                job.get("id"), "queued",
                wait_reason="packet ready, queued for submission "
                            "dispatch",
                attempt={"at": iso_now(), "event": "packet_ready",
                         "packet_id": result["packet_id"]})
        else:
            _store(ctx).update_dispatch(
                job.get("id"), "blocked",
                wait_reason=result.get("error", "tailoring blocked"),
                attempt={"at": iso_now(), "event": "tailoring_blocked",
                         "reason": result.get("error", "")})
    results = queued_results + results
    queued = sum(1 for r in results if "packet_id" not in r)
    return results, queued


def tool_drive_workflow(ctx, args):
    watchdog = tool_check_stuck_submissions(ctx, {})
    automatic = auto_approve_pass(ctx)
    tailored, still_queued = tailor_batch(ctx)
    sends = tool_submit_all_ready(ctx, {})
    summary = (f"auto-approved {len(automatic['auto_approved_job_ids'])} "
               f"under the preset, "
               f"tailored {len([t for t in tailored if 'packet_id' in t])}, "
               f"packets made {len([t for t in tailored if 'packet_id' in t])}, "
               f"{sends['summary']}, tailoring blocked {still_queued}, "
               f"dispatch {sends.get('dispatch')}")
    summary = _writing_pass(summary, kind="ui")["text"]
    ctx.log("drive_workflow", summary)
    return {"automatic_applications": automatic,
            "tailored": tailored, "sends": sends["results"],
            "watchdog": watchdog, "summary": summary}


def tool_run_automation_cycle(ctx, args):
    drive = tool_drive_workflow(ctx, {})
    discovery = tool_refresh_discovery(ctx, {})
    digest = tool_refresh_digest(ctx, {})
    summary = (f"automation cycle: {drive['summary']}; discovery and "
               "email scan are agent-driven (instructions returned, "
               "nothing invented)")
    summary = _writing_pass(summary, kind="ui")["text"]
    ctx.log("automation_cycle", summary)
    return {"summary": summary, "drive_workflow": drive,
            "discovery": discovery, "digest_scan": digest}


# -- profile and tracker -----------------------------------------------------

def recheck_keyword_lists(ctx):
    moved = []
    for job in ctx.db.list_jobs():
        if job_status(job) in ("skipped", "applied", "submitting",
                               "approved", "ready_to_submit",
                               "discarded") or is_discarded(job):
            continue  # skipped stays skipped; discarded stays out
        black = match_keyword_list(job, ctx.blacklist(),
                                   kind="blacklist")
        white = match_keyword_list(job, ctx.whitelist(),
                                   kind="whitelist")
        old = job_status(job)
        job["blacklist_keyword"], job["whitelist_keyword"] = black, white
        restricted = str(job.get("eligibility") or "") == "country_restricted"
        intended = None
        if black:
            intended = "filtered"
            job["fit_reason"] = f"Blacklisted: {black}"
        elif restricted and not job.get("promoted_from_manual"):
            # Eligibility outranks keywords: a recheck never reopens a
            # role the posting limits to another country.
            intended = "filtered"
            job["fit_reason"] = job.get("fit_reason") or (
                "Country restricted: the posting limits applicants to "
                "another country")
        elif old == "manual_browse" and yc_exception_evidence(ctx, job):
            evidence = yc_exception_evidence(ctx, job)
            job["yc_no_date_exception"] = evidence
            intended = "awaiting_approval"
            job["fit_reason"] = evidence["label"]
        elif white and normalise_ring(job.get("ring")) in ("ring1", "ring2"):
            intended = "awaiting_approval"
            job["fit_reason"] = f"Whitelisted: {white}"
        elif old == "filtered" and not black:
            fit = job.get("fit_score")
            if normalise_ring(job.get("ring")) in ("ring3", "unknown"):
                intended = "manual_browse"
            elif fit is None or float(fit) >= ctx.fit_threshold() \
                    or _filters_module().is_product_title(
                        job_title(job)):
                intended = "awaiting_approval"
                job["fit_reason"] = ""
        if intended is not None:
            # Store status and logical stage move together, so
            # job_status reads the new stage straight after this write.
            job["status"] = LOGICAL_TO_STORE[intended][0]
            job["workflow_stage"] = intended
        if job_status(job) != old:
            moved.append({"job_id": job.get("id"), "from": old,
                          "to": job_status(job)})
            ctx.log("keyword_recheck",
                    f"job {job.get('id')} {old} -> {job_status(job)}",
                    job.get("id"))
        ctx.db.update_job(job)
    return moved


def tool_update_profile(ctx, args):
    profile = ctx.profile()
    fields = args.get("profile") if isinstance(args.get("profile"), dict) \
        else {k: v for k, v in args.items()
              if k not in ("user_token", "user_initiated")}
    if "allow_text_fallback" in fields:
        raise ToolError(
            "allow_text_fallback is user consent for a labelled "
            "text fallback. It is set only through the user-only "
            "set_allow_text_fallback tool or Settings, never by "
            "the agent for the user.")
    if "automatic_applications" in fields:
        raise ToolError(
            "automatic applications are set only through the "
            "user-only set_automatic_applications tool or Settings. "
            "Nobody enables the toggle for the user.")
    if "employer_application_limits" in fields:
        module = _pipeline_module("employer_limits")
        try:
            rules = module.parse_limits(
                fields["employer_application_limits"])
        except ValueError as exc:
            raise ToolError(
                f"employer_application_limits refused: {exc}")
        fields["employer_application_limits"] = [
            rule.to_dict() for rule in rules]
        ctx.db.set_setting("employer_application_limits",
                           fields["employer_application_limits"])
    setting_keys = {"whitelist": "keyword_whitelist",
                    "blacklist": "keyword_blacklist"}
    for key, value in fields.items():
        if key in ("whitelist", "blacklist", "submit_mode", "home_country",
                   "master_resume", "fit_threshold", "email_lane",
                   "voice_sample", "preferred_title", "preferred_titles",
                   "target_titles", "target_title"):
            ctx.db.set_setting(setting_keys.get(key, key), value)
        profile[key] = value
    ctx.db.set_setting("profile", profile)
    moved = []
    if {"whitelist", "blacklist", "preferred_title",
            "preferred_titles", "target_titles",
            "target_title"} & set(fields):
        moved = recheck_keyword_lists(ctx)
    ctx.log("profile_updated",
            f"fields: {', '.join(sorted(fields)) or 'none'}")
    return {"profile": {k: v for k, v in profile.items()
                        if k != "master_resume"},
            "master_resume_present": bool(ctx.master_resume()),
            "master_file_status": ctx.master_file_status(),
            "submit_mode": ctx.submit_mode(),
            "employer_application_limits":
                employer_limit_config(ctx) or [],
            "board_moves_from_keyword_recheck": moved}


def extract_docx_text(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8", "replace")
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<[^>]+>", "", xml)
    return re.sub(r"\n{3,}", "\n\n", xml).strip()


def _store_master_upload(ctx, filename, data):
    """Inspect and store one master CV file twin. Returns metadata."""
    module = _master_file_module()
    if module is None:
        raise ToolError(
            "master file module unavailable; the file was not "
            "stored and nothing was re-rendered from text")
    try:
        meta = module.inspect_master_file(data, filename)
    except ValueError as exc:
        raise ToolError(str(exc))
    stored = ctx.db.store.set_master_file(meta, data)
    return meta, stored


def _apply_master_text(ctx, filename, text):
    """Update master text and parsed profile fields from extracted
    text. Nothing invented; missing fields stay empty."""
    email_match = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    phone_match = re.search(r"(\+?\d[\d\s()-]{7,}\d)", text)
    first_line = next((ln.strip() for ln in text.splitlines()
                       if ln.strip()), "")
    profile = ctx.profile()
    found = {}
    if email_match:
        profile["email"] = email_match.group(0)
        found["email"] = profile["email"]
    if phone_match:
        profile["phone"] = phone_match.group(1).strip()
        found["phone"] = profile["phone"]
    if first_line and "@" not in first_line and len(first_line) <= 60 \
            and not profile.get("name"):
        profile["name"] = first_line
        found["name"] = first_line
    ctx.db.set_setting("master_resume", text)
    profile["master_resume"] = text
    ctx.db.set_setting("profile", profile)
    return found


def tool_import_resume_file(ctx, args):
    """Import the master CV. PDF/DOCX bytes are stored as the master
    file (the design), twins apart; extracted text feeds tailoring
    analysis. A PDF is never refused and never re-rendered: with a
    thin text layer the file still stores, and the reply asks for
    pasted text or a DOCX twin for analysis while the PDF itself
    uploads unchanged."""
    filename = str(args.get("filename") or "resume.txt")
    text = str(args.get("text") or "")
    master_file = None
    if args.get("content_base64"):
        try:
            data = base64.b64decode(args["content_base64"])
        except Exception as exc:
            raise ToolError(f"content_base64 is not valid base64: {exc}")
        module = _master_file_module()
        fmt = module.detect_format(data, filename) if module else ""
        if fmt in ("pdf", "docx"):
            meta, stored = _store_master_upload(ctx, filename, data)
            master_file = stored
            if not text:
                text = meta["text"]
            ctx.log("master_file_stored",
                    f"{filename}: {fmt} master stored, "
                    f"{meta['size_bytes']} bytes, sha256 "
                    f"{meta['sha256'][:12]}, pages "
                    f"{meta['page_count']}")
            if meta["text_extraction"] == "thin" and not text.strip():
                return {
                    "filename": filename, "chars": 0,
                    "master_file": master_file,
                    "master_file_status": ctx.master_file_status(),
                    "parsed_fields": {},
                    "note": "Master PDF stored as uploaded; it will "
                            "upload unchanged. Its text layer is "
                            "thin, so paste the resume text or "
                            "upload the DOCX twin for tailoring "
                            "analysis. Nothing was re-rendered."}
        elif fmt == "text" or filename.lower().endswith(
                (".txt", ".md", ".text")):
            if not text:
                text = data.decode("utf-8", "replace")
        else:
            raise ToolError(
                "could not recognise the file as PDF, DOCX or text. "
                "Nothing was saved.")
    if not text.strip():
        raise ToolError("no resume text supplied. Pass text, or "
                        "content_base64 with a filename.")
    found = _apply_master_text(ctx, filename, text)
    ledger_report = None
    try:
        ledger_report = _proof().ingest_source(
            _store(ctx), kind="file", label=filename,
            filename=filename, text=text, reviewed=False)
    except Exception as exc:  # ledger never breaks master import
        ledger_report = {"error": str(exc),
                         "note": "master import kept; ledger "
                                 "ingest failed plainly"}
    ctx.log("resume_imported",
            f"{filename}: {len(text)} chars; found {sorted(found)}")
    return {"filename": filename, "chars": len(text),
            "parsed_fields": found,
            "ledger": ledger_report,
            "master_file": master_file,
            "master_file_status": ctx.master_file_status(),
            "note": "Nothing invented; missing fields stay empty. "
                    + ("The master file bytes are stored and packets "
                       "upload the exact file built from them."
                       if master_file else
                       "Text-only master: upload the PDF or DOCX "
                       "master file so packets keep your design, "
                       "or the user turns on allow_text_fallback.")}


def tool_set_master_file(ctx, args):
    filename = str(args.get("filename") or "")
    if not args.get("content_base64"):
        raise ToolError("set_master_file needs filename and "
                        "content_base64 with the PDF or DOCX bytes")
    try:
        data = base64.b64decode(args["content_base64"])
    except Exception as exc:
        raise ToolError(f"content_base64 is not valid base64: {exc}")
    meta, stored = _store_master_upload(ctx, filename, data)
    found = {}
    if meta["text"].strip() and meta["text_extraction"] != "thin":
        found = _apply_master_text(ctx, filename, meta["text"])
    ctx.log("master_file_stored",
            f"{filename}: {meta['format']} master stored, "
            f"{meta['size_bytes']} bytes, sha256 "
            f"{meta['sha256'][:12]}")
    return {"master_file": stored,
            "master_file_status": ctx.master_file_status(),
            "parsed_fields": found,
            "text_extraction": meta["text_extraction"],
            "note": "Master file stored as uploaded. Packets upload "
                    "the exact file built from it; never a plain "
                    "re-render."}


def tool_get_master_file_status(ctx, args):
    return {"master_file_status": ctx.master_file_status()}


def tool_download_master_file(ctx, args):
    fmt = str(args.get("format") or "").lower().lstrip(".")
    if fmt not in ("pdf", "docx"):
        raise ToolError("format must be pdf or docx")
    stored = ctx.db.store.get_master_file(fmt, include_content=True)
    if not stored:
        raise ToolError(f"no {fmt} master file held")
    data = stored.pop("data")
    return {"master_file": stored,
            "content_base64": base64.b64encode(data).decode()}


def tool_get_packet_file(ctx, args):
    packet_id = args.get("packet_id")
    if packet_id is None and args.get("job_id") is not None:
        packet = latest_packet_for(ctx, args["job_id"])
        packet_id = packet.get("id") if packet else None
    if packet_id is None:
        raise ToolError("get_packet_file needs packet_id or job_id")
    stored = ctx.db.store.get_packet_file(
        packet_id, include_content=True)
    if not stored:
        raise ToolError(f"no packet CV file stored for packet "
                        f"{packet_id}; prepare the packet again")
    data = stored.pop("data", None)
    return {"packet_id": packet_id,
            "packet_file": stored,
            "content_base64": base64.b64encode(data).decode()
                if data else None,
            "upload_instruction": (
                "Upload this exact file. Never re-render the CV "
                "from text, never substitute a plain regenerated "
                "copy.")}


def tool_set_allow_text_fallback(ctx, args):
    ctx.require_user("set_allow_text_fallback", args)
    allowed = args.get("allowed")
    if not isinstance(allowed, bool):
        raise ToolError("allowed must be true or false")
    ctx.db.store.set_allow_text_fallback(allowed)
    ctx.log("allow_text_fallback_setting",
            "labelled text fallback consent turned "
            + ("ON by the user" if allowed else "OFF by the user"))
    return {"allow_text_fallback": allowed,
            "master_file_status": ctx.master_file_status(),
            "note": "Consent covers only the no-master-file case. "
                    "With a master file held, packets always upload "
                    "the file built from it."}

def tool_set_application_details(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    method = str(args.get("method") or "")
    proof = str(args.get("proof_link") or args.get("proof") or "")
    confirmation = str(args.get("confirmation") or "")
    job["application_method"] = method
    job["proof_link"] = proof
    if confirmation or (proof and args.get("mark_applied")):
        job["application_method"] = method or job.get(
            "application_method")
        record = record_evidence(
            ctx, job, confirmation=confirmation or proof,
            supplied=args.get("evidence") if isinstance(
                args.get("evidence"), dict) else None)
        job = set_status(ctx, job, "applied",
                         confirmation=confirmation or proof,
                         applied_at=iso_now())
        job["submission_evidence"] = {
            "id": record.get("id"),
            "completeness": record["completeness"],
            "missing_fields": record["missing_fields"],
            "content_hash": record["content_hash"]}
        get_note = getattr(_store(ctx),
                           "get_notification_for_evidence", None)
        note = get_note(record.get("id")) \
            if callable(get_note) and record.get("id") else None
        job["notification"] = _notification_summary(note)
    else:
        ctx.db.update_job(job)
    ctx.log("application_details",
            f"job {job.get('id')} method {method or 'unspecified'}",
            job.get("id"))
    return {"job_id": job.get("id"), "status": job_status(job),
            "method": method, "proof_link": proof,
            "submission_evidence": job.get("submission_evidence"),
            "notification": job.get("notification"),
            "pending_notifications": _pending_notifications_block(ctx)}


def tool_update_tracker_row(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    fields = args.get("fields") if isinstance(args.get("fields"), dict) \
        else {k: v for k, v in args.items()
              if k not in ("job_id", "user_token", "user_initiated")}
    # Tracker human-detail fields included: connections, cover
    # letter mode, resume variant, upload and form, latest word and
    # date, contact 1, SHADE, priority, flag. A contact email is
    # stored only as given here (verified or user-entered); callers
    # must never pass a guessed address.
    allowed = {"notes", "follow_up_date", "salary", "industry",
               "role_family", "work_mode", "location", "salary_answer",
               "knockout_questions", "knockout_answers", "salary_asked",
               "eligibility_overruled", "connections",
               "cover_letter_mode", "cover_letter", "resume_variant",
               "resume_upload", "resume_form_filled", "latest_word",
               "latest_word_date", "contact_name", "contact_email",
               "shade", "priority", "flag", "date_posted"}
    applied = {}
    for key, value in fields.items():
        if key not in allowed:
            continue
        applied[key] = value
        if key == "salary_answer" and isinstance(value, dict):
            job["salary_answer"] = value.get("amount")
            job["salary_answer_currency"] = value.get("currency")
            job["salary_answer_source"] = value.get("source")
        elif key in ("knockout_questions", "knockout_answers"):
            save_answer = getattr(ctx.db.store,
                                  "save_screening_answer", None)
            answers = {str(k): _writing_pass(
                str(v), voice_sample=ctx.voice_sample() or None)["text"]
                       for k, v in (fields.get("knockout_answers")
                                    or {}).items()}
            # Absence statements are not questions. They are
            # dropped at extraction so they can never hard-stop a
            # packet later; real explicit wording is kept.
            checks = _pipeline_module("checklist_checks")
            real_questions = [
                q for q in as_list(fields.get("knockout_questions"))
                if checks.classify_knockout_entry(q) != "absence"]
            if key == "knockout_questions":
                value = real_questions
            value = answers if key == "knockout_answers" else value
            applied[key] = value
            if callable(save_answer):
                for question in real_questions:
                    save_answer({"job_id": job.get("id"),
                                 "question": str(question),
                                 "answer": str(answers.get(str(question),
                                                           "") or ""),
                                 "is_knockout": True})
            job[key] = value
        elif key == "cover_letter":
            job["cover_letter_mode"] = value
        elif key in ("notes", "shade", "latest_word") and \
                isinstance(value, str) and value:
            # Tracker prose passes the same mandatory gate.
            job[key] = _writing_pass(
                value, kind="prose",
                voice_sample=ctx.voice_sample() or None)["text"]
            applied[key] = job[key]
        else:
            job[key] = value
    try:
        ctx.db.update_job(job)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc
    return {"job_id": job.get("id"), "updated": applied}



# -- read-only extra tools (jaw_platform.mcp_extras) --------------------------
#
# These six tools are pure reads over the current board. They never
# approve, send, or mutate state, so none is user-only. The handlers
# live in ../jaw_platform/mcp_extras.py; if that package is absent the
# tool returns an honest "unavailable" result instead of failing the
# whole server or inventing output.

_MCP_EXTRAS = None
_MCP_EXTRAS_TRIED = False


def load_mcp_extras():
    """Import jaw_platform.mcp_extras, or return None if unavailable.

    The package root is appended (never prepended) to sys.path so
    stdlib modules always win over same-named package folders.
    JAW_PLATFORM_PATH may point at the folder containing jaw_platform/.
    """
    global _MCP_EXTRAS, _MCP_EXTRAS_TRIED
    if _MCP_EXTRAS_TRIED:
        return _MCP_EXTRAS
    _MCP_EXTRAS_TRIED = True
    here = Path(__file__).resolve().parent
    candidates = []
    if os.environ.get("JAW_PLATFORM_PATH"):
        candidates.append(Path(os.path.expandvars(os.environ["JAW_PLATFORM_PATH"])).expanduser())
    candidates += [here.parent, here]
    for cand in candidates:
        if (cand / "jaw_platform" / "mcp_extras.py").exists():
            if str(cand) not in sys.path:
                sys.path.append(str(cand))
            break
    try:
        from jaw_platform import mcp_extras  # type: ignore
        _MCP_EXTRAS = mcp_extras
    except Exception:
        _MCP_EXTRAS = None
    return _MCP_EXTRAS


def _extras_job(job):
    """Normalise a stored job dict to the fields mcp_extras reads."""
    row = dict(job)
    row.setdefault("description",
                   first(job, "job_description", "description", "jd",
                         default="") or "")
    row.setdefault("url", job_url(job))
    row.setdefault("posted_at",
                   first(job, "date_posted", "posted_at", default=None))
    row["workflow_stage"] = job_status(job)
    return row


def _extras_packet(packet):
    row = dict(packet)
    # A packet at "ready" is awaiting the user's materials review.
    if packet_status(packet) == "ready":
        row["status"] = "awaiting_review"
    return row


def _extras_context(ctx):
    profile = dict(ctx.profile())
    profile.setdefault("whitelist", ctx.whitelist())
    profile.setdefault("blacklist", ctx.blacklist())
    profile.setdefault("home_country", ctx.home_country())
    profile.setdefault("master_resume", ctx.master_resume())
    profile.setdefault("min_fit", ctx.fit_threshold())
    return {
        "jobs": [_extras_job(j) for j in ctx.db.list_jobs()],
        "packets": [_extras_packet(p) for p in ctx.db.list_packets()],
        "profile": profile,
        # Network fetch for ats_fetch is opt-in by the user who runs
        # the server; the default is an honest "unavailable".
        "allow_network": os.environ.get(
            "JAW_ATS_ALLOW_NETWORK", "").strip().lower()
            in ("1", "true", "yes"),
    }


def _extra_tool(name):
    def handler(ctx, args):
        extras = load_mcp_extras()
        if extras is None:
            return {"status": "unavailable", "tool": name,
                    "reason": "jaw_platform/mcp_extras.py not found "
                              "next to this server; the extra read "
                              "tools are unavailable, nothing was "
                              "computed"}
        try:
            return extras.dispatch(name, args or {},
                                   _extras_context(ctx))
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
    handler.__name__ = f"tool_{name}"
    return handler


tool_score_job_fit = _extra_tool("score_job_fit")
tool_evaluate_lead_quality = _extra_tool("evaluate_lead_quality")
tool_extract_lead_intel = _extra_tool("extract_lead_intel")
tool_get_pending_approvals = _extra_tool("get_pending_approvals")
tool_get_tracker_summary = _extra_tool("get_tracker_summary")
tool_ats_fetch = _extra_tool("ats_fetch")


# -- provider read tools (providers/service.py) ------------------------------
# Read-only: they never approve, send, or mutate state. Stored/supplied
# data is the default lane; provider tiers fill gaps cheapest first and
# any paid/quota-exhausted/unconnected tier pivots to the next
# free/default adapter instead of stalling the hunt.

_PROVIDER_SERVICE = None
_PROVIDER_SERVICE_TRIED = False


def load_provider_service():
    """Import providers.service, or return None if unavailable."""
    global _PROVIDER_SERVICE, _PROVIDER_SERVICE_TRIED
    if _PROVIDER_SERVICE_TRIED:
        return _PROVIDER_SERVICE
    _PROVIDER_SERVICE_TRIED = True
    here = Path(__file__).resolve().parent
    candidates = []
    if os.environ.get("JAW_PROVIDERS_PATH"):
        candidates.append(Path(os.path.expandvars(os.environ["JAW_PROVIDERS_PATH"])).expanduser())
    candidates += [here.parent, here]
    for cand in candidates:
        if (cand / "providers" / "service.py").exists():
            if str(cand) not in sys.path:
                sys.path.append(str(cand))
            break
    try:
        from providers import service  # type: ignore
        _PROVIDER_SERVICE = service
    except Exception:
        _PROVIDER_SERVICE = None
    return _PROVIDER_SERVICE


def _provider_context(ctx):
    profile = dict(ctx.profile())
    profile.setdefault("master_resume", ctx.master_resume())
    profile.setdefault("home_country", ctx.home_country())
    return {
        "jobs": [public_job(j) for j in ctx.db.list_jobs()],
        "profile": profile,
        "settings": {
            "keyword_whitelist": ctx.whitelist(),
            "keyword_blacklist": ctx.blacklist(),
            "master_resume": ctx.master_resume(),
            "do_not_contact": ctx.db.get_setting("do_not_contact", []),
            "exec_cards": ctx.db.get_setting("exec_cards", []),
            "outreach_drafts": ctx.db.get_setting("outreach_drafts", []),
            "exec_posts": ctx.db.get_setting("exec_posts", []),
        },
        "salary_benchmark_rows": ctx.db.get_salary_benchmark(),
        "referrals": ctx.db.list_referrals(),
        "exec_cards": as_list(ctx.db.get_setting("exec_cards", [])),
        "outreach_drafts": as_list(
            ctx.db.get_setting("outreach_drafts", [])),
        "exec_posts": as_list(ctx.db.get_setting("exec_posts", [])),
    }


def _provider_tool(name, call):
    def handler(ctx, args):
        service = load_provider_service()
        if service is None:
            return {"status": "unavailable", "tool": name,
                    "reason": "providers/service.py not found next to "
                              "this server; the provider tools are "
                              "unavailable, nothing was computed or "
                              "faked"}
        return call(service, ctx, args or {})
    handler.__name__ = f"tool_{name}"
    return handler


tool_provider_capabilities = _provider_tool(
    "provider_capabilities",
    lambda svc, ctx, args: svc.provider_capabilities(
        capability=args.get("capability") or None))
tool_top10_strong_fits = _provider_tool(
    "top10_strong_fits",
    lambda svc, ctx, args: svc.job_table(
        "top10", _provider_context(ctx), args))
tool_best_paying_jobs = _provider_tool(
    "best_paying_jobs",
    lambda svc, ctx, args: svc.job_table(
        "best", _provider_context(ctx), args))
tool_salary_benchmark = _provider_tool(
    "salary_benchmark",
    lambda svc, ctx, args: svc.salary_benchmark(
        _provider_context(ctx), args))
tool_find_execs = _provider_tool(
    "find_execs",
    lambda svc, ctx, args: svc.find_execs(_provider_context(ctx), args))
tool_exec_posts = _provider_tool(
    "exec_posts",
    lambda svc, ctx, args: svc.exec_posts(_provider_context(ctx), args))
tool_draft_exec_outreach = _provider_tool(
    "draft_exec_outreach",
    lambda svc, ctx, args: svc.draft_outreach(
        _provider_context(ctx), args))


# -- user-only tools -----------------------------------------------------------

def tool_approve_all_roles(ctx, args):
    ctx.require_user("approve_all_roles", args)
    candidates = []
    for job in ctx.db.list_jobs():
        if job_status(job) != "awaiting_approval":
            continue
        if job.get("blacklist_keyword") or job.get("closed_at"):
            continue
        ring_ok = normalise_ring(job.get("ring")) in ("ring1", "ring2") or \
            bool(job.get("promoted_from_manual")) or \
            bool(yc_exception_evidence(ctx, job))
        fit = job.get("fit_score")
        fit_ok = bool(job.get("whitelist_keyword")) or fit is None or \
            float(fit) >= ctx.fit_threshold()
        if ring_ok and fit_ok:
            candidates.append(job)
    candidates.sort(key=lambda j: (RING_ORDER.get(
        normalise_ring(j.get("ring")), 9),
                                   str(j.get("id"))))
    approved = []
    for job in candidates:
        approve_job(ctx, job)
        approved.append(job.get("id"))
    ctx.log("approve_all_roles", f"user approved {len(approved)} roles")
    return {"approved_job_ids": approved, "count": len(approved)}


def tool_approve_all_packets(ctx, args):
    ctx.require_user("approve_all_packets", args)
    approved = []
    for packet in ctx.db.list_packets():
        if packet_status(packet) != "ready":
            continue
        packet["status"] = "approved"
        packet["decided_by"] = "user"
        packet["updated_at"] = iso_now()
        ctx.db.update_packet(packet)
        job = ctx.db.get_job(first(packet, "job_id", "role_id"))
        if job and (is_discarded(job) or job.get("closed_at")):
            continue
        if job:
            set_status(ctx, job, "ready_to_submit")
        approved.append(packet.get("id"))
    ctx.log("approve_all_packets",
            f"user approved {len(approved)} packets; nothing sent")
    return {"approved_packet_ids": approved, "count": len(approved),
            "note": "Sends nothing itself."}


def tool_set_job_status(ctx, args):
    ctx.require_user("set_job_status", args)
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    decision = str(args.get("decision") or args.get("status") or "").lower()
    mapping = {"approve": "approved", "approved": "approved",
               "skip": "skipped", "skipped": "skipped",
               "pending": "awaiting_approval",
               "awaiting_approval": "awaiting_approval"}
    if decision not in mapping:
        raise ToolError("decision must be approve, skip, or pending")
    status = mapping[decision]
    if is_discarded(job):
        raise ToolError("discarded needs-handoff roles never return "
                        "to an active queue and are never resubmitted.")
    if status == "approved":
        if job.get("closed_at"):
            raise ToolError(
                "closed roles cannot be approved. Evidence: "
                + str(job.get("closed_evidence") or job["closed_at"]))
        if job.get("blacklist_keyword"):
            raise ToolError("blacklisted roles never approve. Remove the "
                            "blacklist keyword first.")
        job = approve_job(ctx, job)
    else:
        job = set_status(ctx, job, status, decided_by="user")
    ctx.log("user_job_decision", f"job {job.get('id')} -> {status}",
            job.get("id"))
    return {"job_id": job.get("id"), "status": status}


def tool_decide_packet(ctx, args):
    ctx.require_user("decide_packet", args)
    packet = ctx.db.get_packet(args.get("packet_id"))
    if not packet:
        raise ToolError(f"packet {args.get('packet_id')} not found")
    decision = str(args.get("decision") or "").lower()
    job = ctx.db.get_job(first(packet, "job_id", "role_id"))
    if decision in ("approve", "approved"):
        if job and job.get("closed_at"):
            raise ToolError(
                "closed roles cannot have packets approved. "
                "Evidence: "
                + str(job.get("closed_evidence") or job["closed_at"]))
        packet["status"] = "approved"
        packet["decided_by"] = "user"
        ctx.db.update_packet(packet)
        if job:
            set_status(ctx, job, "ready_to_submit")
    elif decision in ("reject", "rejected"):
        packet["status"] = "rejected"
        ctx.db.update_packet(packet)
        if job and job_status(job) in ("ready_to_submit", "approved"):
            set_status(ctx, job, "approved", decided_by="user")
    else:
        raise ToolError("decision must be approved or rejected")
    ctx.log("user_packet_decision",
            f"packet {packet.get('id')} -> {packet['status']}",
            first(packet, "job_id", "role_id"))
    return {"packet_id": packet.get("id"), "status": packet["status"]}


def tool_override_fit(ctx, args):
    ctx.require_user("override_fit", args)
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    if is_discarded(job):
        raise ToolError("discarded needs-handoff roles never return "
                        "to an active queue.")
    if job.get("blacklist_keyword"):
        raise ToolError("blacklisted roles cannot be moved to approval. "
                        "Remove the blacklist keyword first.")
    job = set_status(ctx, job, "awaiting_approval", decided_by="user",
                     fit_overridden=True)
    ctx.log("override_fit", f"job {job.get('id')} moved to approval; "
            "not approved", job.get("id"))
    return {"job_id": job.get("id"), "status": "awaiting_approval",
            "note": "Moved to approval. Not approved."}


def tool_promote_from_manual_browse(ctx, args):
    ctx.require_user("promote_from_manual_browse", args)
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    if is_discarded(job):
        raise ToolError("discarded needs-handoff roles never return "
                        "to an active queue.")
    if job.get("blacklist_keyword"):
        raise ToolError("blacklisted roles cannot be promoted.")
    job = set_status(ctx, job, "awaiting_approval", decided_by="user",
                     promoted_from_manual_browse=True)
    ctx.log("promote_from_manual_browse",
            f"job {job.get('id')} promoted; not approved", job.get("id"))
    return {"job_id": job.get("id"), "status": "awaiting_approval",
            "note": "In the approval queue. Not approved."}


def tool_update_packet(ctx, args):
    ctx.require_user("update_packet", args)
    packet = ctx.db.get_packet(args.get("packet_id"))
    if not packet:
        raise ToolError(f"packet {args.get('packet_id')} not found")
    was_approved = packet_status(packet) == "approved"
    if args.get("tailored_resume"):
        packet["tailored_resume"] = _writing_pass(
            str(args["tailored_resume"]), kind="prose",
            master=ctx.master_resume(),
            voice_sample=ctx.voice_sample() or None)["text"]
    if args.get("cover_letter"):
        packet["cover_letter"] = _writing_pass(
            str(args["cover_letter"]), kind="prose",
            master=ctx.master_resume(),
            voice_sample=ctx.voice_sample() or None)["text"]
    master = ctx.master_resume()
    removed = diff_removed(master, packet_resume(packet)) if master else []
    packet["diff_proof"] = {"additions": [], "rewordings": [],
                            "removed": removed,
                            "removed_from_master":
                                "nothing" if not removed else removed}
    packet["banned_phrases_found"] = banned_phrases_in(
        packet_resume(packet) + "\n" + packet_cover(packet))
    packet["status"] = "ready"  # edits need re-approval
    packet["updated_at"] = iso_now()
    ctx.db.update_packet(packet)
    if was_approved:
        job = ctx.db.get_job(first(packet, "job_id", "role_id"))
        if job and job_status(job) == "ready_to_submit":
            set_status(ctx, job, "approved", decided_by="user")
    ctx.log("user_packet_edit",
            f"packet {packet.get('id')} edited; back to ready",
            first(packet, "job_id", "role_id"))
    return {"packet_id": packet.get("id"), "status": "ready",
            "note": "Editing returns the packet to ready for re-approval."}


# --------------------------------------------------------------------------
# Tool registry
# --------------------------------------------------------------------------

def _schema(properties=None, required=None):
    return {"type": "object", "properties": properties or {},
            "required": required or [], "additionalProperties": True}


_JOB_ID = {"job_id": {"type": "integer", "description": "Role id"}}
_USER = {"user_token": {"type": "string",
                        "description": "Must match env JAW_USER_TOKEN"},
         "user_initiated": {"type": "boolean",
                            "description": "Must be true; set only from "
                                           "the user's own action"}}
_JOBS = {"jobs": {"type": "array", "items": {"type": "object"},
                  "description": "Roles with title, company, url, "
                                 "posted_at, description, source"}}


def tool_get_submission_evidence(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    record = _store(ctx).get_submission_evidence(job.get("id"))
    if record is None:
        return {"job_id": job.get("id"), "evidence": None,
                "note": "No submission evidence held for this role. "
                        "Nothing is invented to fill it."}
    return {"job_id": job.get("id"), "evidence": record}


def tool_backfill_submission_evidence(ctx, args):
    result = _store(ctx).backfill_submission_evidence()
    return {**result,
            "manifest": _store(ctx).evidence_manifest(),
            "note": "Backfilled from packets, screening answers and "
                    "events where held. Missing fields are labelled, "
                    "never invented. Evidence is immutable. "
                    "Backfilled submissions are historical: their "
                    "alerts are suppressed and never sent."}


def tool_dispatch_report(ctx, args):
    report = _store(ctx).dispatch_report()
    return {"total": report["total"], "counts": report["counts"],
            "dispatched": report["dispatched"],
            "running": report["running"],
            "queued": report["queued"],
            "waiting": report.get("waiting", 0),
            "wait_reasons": report["wait_reasons"],
            "records": report["records"],
            "note": "One dispatch record and agent per submittable "
                    "application. Dispatched, running, queued and "
                    "waiting are reported apart. Waiting means an "
                    "unhealable block; it is never requeued."}


def tool_set_voice_sample(ctx, args):
    sample = str(args.get("voice_sample") or args.get("sample") or "")
    result = _store(ctx).set_voice_sample(sample)
    profile = ctx.profile()
    profile["voice_sample"] = sample.strip()
    ctx.db.set_setting("profile", profile)
    return {**result,
            "note": "Saved for voice matching in packets, cover "
                    "letters, answers, outreach and follow-ups. "
                    "Two to three paragraphs work best. The banned "
                    "dash rule still wins. No detector promise."}

def tool_set_master_cover_letter(ctx, args):
    return _store(ctx).set_master_cover_letter(
        args.get("text") or args.get("cover_letter") or "",
        args.get("filename") or "")


def tool_get_master_cover_letter(ctx, args):
    return _store(ctx).get_master_cover_letter()


def tool_set_form_filling_guide(ctx, args):
    return _store(ctx).set_form_filling_guide(
        args.get("text") or args.get("guide") or "")


def tool_get_form_filling_guide(ctx, args):
    text = _store(ctx).get_form_filling_guide()
    if not text:
        module = _pipeline_module("form_guide")
        text = module.DEFAULT_FORM_FILLING_GUIDE
    import hashlib as _h
    return {"text": text, "version": _h.sha256(
        text.encode()).hexdigest()[:12],
        "editable_in": "Settings"}


def tool_list_pending_notifications(ctx, args):
    """Due submission alerts, oldest first. The drain step.

    The agent sends each one promptly in chat, one message per
    submission with its tracker link, then marks it sent. Quiet
    hours defer: deferred rows stay pending and are only listed
    here when include_deferred is set.
    """
    store = _store(ctx)
    if not hasattr(store, "list_pending_notifications"):
        raise ToolError("notification outbox is not available in "
                        "this state store; update the state package")
    include_deferred = bool(args.get("include_deferred"))
    limit = args.get("limit")
    pending = store.list_pending_notifications(
        include_deferred=include_deferred,
        limit=int(limit) if limit else None)
    deferred = [n for n in store.list_notifications(status="pending")
                if n["id"] not in {p["id"] for p in pending}]
    return {
        "pending_due": len(pending),
        "notifications": [_notification_summary(n) for n in pending],
        "deferred_count": len(deferred),
        "deferred_until": [n.get("deferred_until") for n in deferred],
        "settings": store.get_notification_settings(),
        "instruction": (
            "Send each alert to the user now, one message per "
            "submission, exactly as formatted with its tracker "
            "link. Then call mark_notification_sent for each. "
            "Never batch alerts into one digest message, and never "
            "mark an alert sent before the user has it.")}


def tool_mark_notification_sent(ctx, args):
    store = _store(ctx)
    if not hasattr(store, "mark_notification_sent"):
        raise ToolError("notification outbox is not available in "
                        "this state store; update the state package")
    try:
        row = store.mark_notification_sent(
            notification_id=args.get("notification_id"),
            evidence_id=args.get("evidence_id"),
            channel=args.get("channel"))
    except (KeyError, ValueError) as exc:
        raise ToolError(str(exc))
    return {"notification": _notification_summary(row),
            "pending_notifications": _pending_notifications_block(ctx)}


def tool_get_notification_settings(ctx, args):
    store = _store(ctx)
    if not hasattr(store, "get_notification_settings"):
        raise ToolError("notification settings are not available "
                        "in this state store; update the state package")
    report = store.notification_report()
    return {"settings": report["settings"],
            "counts": report["counts"],
            "pending_due": report["pending_due"],
            "note": "Alerts ship ON. Channel agent_chat means the "
                    "agent sends each alert in chat and marks it "
                    "sent. Channel webhook posts each alert to "
                    "webhook_url (tools/notifications.py "
                    "send-webhook, or the agent drains and posts). "
                    "Channel telegram sends through the linked bot "
                    "(tools/notifications.py send-telegram; token "
                    "from secure storage only, never a setting). "
                    "Quiet hours defer, never drop."}


def tool_update_notification_settings(ctx, args):
    store = _store(ctx)
    if not hasattr(store, "set_notification_settings"):
        raise ToolError("notification settings are not available "
                        "in this state store; update the state package")
    data = args.get("settings") if isinstance(
        args.get("settings"), dict) else {
        k: args[k] for k in (
            "enabled", "channel", "webhook_url", "quiet_hours_start",
            "quiet_hours_end", "timezone", "tracker_base_url")
        if k in args}
    try:
        saved = store.set_notification_settings(data)
    except ValueError as exc:
        raise ToolError(str(exc))
    ctx.log("submission_alerts_setting",
            "submission alerts settings updated: "
            + ("ON" if saved["enabled"] else "OFF")
            + f", channel {saved['channel']}")
    return {"settings": saved,
            "note": "Saved. New successful submissions use these "
                    "settings at once. Alerts already pending stay "
                    "pending and still go out."}


# -- self-improvement tools (v0.6.0) -------------------------------------

def _self_improve_module():
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    import self_improve
    return self_improve


def tool_self_improve_report(ctx, args):
    module = _self_improve_module()
    metrics = module.collect_metrics(_store(ctx))
    return {"metrics": metrics,
            "blocker_triage": module.triage_blockers(metrics)}


def tool_self_improve_run(ctx, args):
    apply_fixes = args.get("apply_fixes", False)
    if not isinstance(apply_fixes, bool):
        raise ToolError("apply_fixes must be true or false")
    module = _self_improve_module()
    report = module.run_daily(_store(ctx), apply_fixes=apply_fixes)
    ctx.log("self_improve_run", report["one_line_log"])
    return report


def tool_self_improve_calibrate(ctx, args):
    return _self_improve_module().calibrate_fit_threshold(_store(ctx))


def tool_self_improve_audit(ctx, args):
    return _self_improve_module().audit_filter_decisions(_store(ctx))


# -- proof ledger tools (Phase 1, v0.8.0) ------------------------------

def _proof():
    return _pipeline_module("proof_ledger")


def _ledger_claims(ctx):
    store = _store(ctx)
    list_claims = getattr(store, "list_claims", None)
    return list_claims(limit=100000) if callable(list_claims) else []


def _fit_v2_for(ctx, job, claims=None):
    proof = _proof()
    feedback = ctx.db.get_setting("fit_feedback_state", {}) or {}
    return proof.fit_v2(
        job, profile=ctx.profile(), master_text=ctx.master_resume(),
        claims=_ledger_claims(ctx) if claims is None else claims,
        feedback_state=feedback if isinstance(feedback, dict)
        else {})


def tool_ledger_ingest(ctx, args):
    """Ingest a profile source: file, JSON Resume, or manual text.

    File bytes use the existing extraction paths (master file
    inspector for PDF and DOCX, UTF-8 for TXT and MD). Claims start
    unreviewed. A repeat ingest of the same kind and content hash
    pulls nothing."""
    proof = _proof()
    kind = str(args.get("kind") or "manual")
    if kind not in ("file", "json_resume", "manual", "master_cv"):
        raise ToolError(
            "kind must be file, json_resume, manual or master_cv")
    filename = str(args.get("filename") or "") or None
    text = str(args.get("text") or "")
    json_data = args.get("json_resume")
    if args.get("content_base64"):
        try:
            data = base64.b64decode(args["content_base64"])
        except Exception as exc:
            raise ToolError(f"content_base64 is not valid base64: {exc}")
        name = (filename or "").lower()
        if name.endswith(".json") or kind == "json_resume":
            try:
                json_data = json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                raise ToolError(f"JSON Resume file is not valid "
                                f"JSON: {exc}")
            kind = "json_resume"
        elif name.endswith((".txt", ".md", ".text")):
            text = data.decode("utf-8", "replace")
            if kind == "manual":
                kind = "file"
        else:
            module = _master_file_module()
            if module is None:
                raise ToolError(
                    "master file module unavailable; PDF and DOCX "
                    "text cannot be extracted here. Paste the text "
                    "or upload TXT or MD.")
            try:
                meta = module.inspect_master_file(
                    data, filename or "resume.pdf")
            except ValueError as exc:
                raise ToolError(str(exc))
            text = meta.get("text") or ""
            if kind == "manual":
                kind = "file"
            if not text.strip():
                raise ToolError(
                    "the file text layer is thin, so no claims "
                    "were pulled. Paste the resume text or upload "
                    "the DOCX twin. Nothing was invented.")
    if kind == "json_resume" and json_data is None and text:
        try:
            json_data = json.loads(text)
        except ValueError as exc:
            raise ToolError(f"json_resume text is not valid JSON: {exc}")
    if kind != "json_resume" and not text.strip():
        raise ToolError("ledger_ingest needs text, json_resume, or "
                        "content_base64 with a filename")
    try:
        report = proof.ingest_source(
            _store(ctx), kind=kind,
            label=args.get("label") or filename,
            filename=filename, text=text, json_data=json_data,
            reviewed=bool(args.get("reviewed")))
    except (ValueError, KeyError) as exc:
        raise ToolError(str(exc))
    ctx.log("ledger_ingested",
            f"{kind}: pulled {report['pulled']}, skipped "
            f"{report['skipped']}, capped {report['capped']}")
    return {"report": report,
            "counts": _store(ctx).ledger_counts()}


def tool_ledger_upsert_claim(ctx, args):
    store = _store(ctx)
    source_id = args.get("source_id")
    if source_id is None:
        raise ToolError("ledger_upsert_claim needs source_id")
    try:
        claim, created = store.upsert_claim(
            int(source_id), kind=str(args.get("kind") or "other"),
            text=str(args.get("text") or ""),
            section=args.get("section"),
            detail=args.get("detail") or {},
            confidence=args.get("confidence"),
            reviewed=bool(args.get("reviewed")))
    except (ValueError, KeyError) as exc:
        raise ToolError(str(exc))
    return {"claim": claim, "created": created}


def tool_ledger_link(ctx, args):
    store = _store(ctx)
    try:
        edge = store.link_claims(
            int(args.get("from_claim_id")),
            int(args.get("to_claim_id")),
            relation=str(args.get("relation") or "supports"))
    except (TypeError, ValueError, KeyError) as exc:
        raise ToolError(str(exc))
    return {"edge": edge}


def tool_ledger_query(ctx, args):
    query = str(args.get("query") or "")
    if not query.strip():
        raise ToolError("ledger_query needs a query")
    return _store(ctx).query_claims(
        query, limit=int(args.get("limit") or 20),
        reviewed_only=bool(args.get("reviewed_only")))


def tool_ledger_explain_role(ctx, args):
    job = ctx.db.get_job(args.get("job_id"))
    if not job:
        raise ToolError(f"job {args.get('job_id')} not found")
    proof = _proof()
    store = _store(ctx)
    claims = _ledger_claims(ctx)
    fit = _fit_v2_for(ctx, job, claims=claims)
    explained = proof.explain_role(job, claims, fit=fit)
    # Persist requirements and their evidence links so the proof
    # trail survives; record-only, no decision changes.
    persisted = []
    for entry in proof.match_claims(
            proof.extract_requirements(job), claims):
        requirement, _created = store.upsert_requirement(
            job["id"], entry["requirement"]["text"],
            kind=entry["requirement"].get("kind", "requirement"),
            source_text=entry["requirement"].get("source_text"))
        if entry["claim"] is not None:
            store.link_requirement_evidence(
                requirement["id"], entry["claim"]["id"],
                strength=entry["strength"],
                note="reviewed claim covers this requirement")
        persisted.append(requirement["id"])
    store.save_fit_breakdown(job["id"], fit)
    explained["requirement_ids"] = persisted
    explained["stored_requirements"] = store.list_requirements(
        job["id"])
    return explained


def tool_ledger_profile(ctx, args):
    store = _store(ctx)
    limit = int(args.get("limit") or 1000)
    return {"sources": store.list_profile_sources(),
            "claims": store.list_claims(limit=limit),
            "edges": store.list_claim_edges(),
            "counts": store.ledger_counts(),
            "note": "Unreviewed claims are not used until "
                    "reviewed."}


def tool_ledger_delete_source(ctx, args):
    source_id = args.get("source_id")
    if source_id is None:
        raise ToolError("ledger_delete_source needs source_id")
    try:
        counts = _store(ctx).delete_profile_source(int(source_id))
    except (ValueError, KeyError) as exc:
        raise ToolError(str(exc))
    ctx.log("ledger_source_deleted",
            f"source {source_id}: {counts['claims_deleted']} "
            "claims cascaded")
    return {**counts, "counts": _store(ctx).ledger_counts()}


def tool_ledger_backfill_master(ctx, args):
    """Backfill from master CV twins only. Dry-run by default.

    A real run needs dry_run=false explicitly, and its claims
    still start unreviewed: never auto-used before review."""
    proof = _proof()
    texts = {}
    module = _master_file_module()
    for fmt, meta in _masters_with_content(ctx).items():
        if module is not None and meta.get("data"):
            try:
                inspected = module.inspect_master_file(
                    meta["data"], meta.get("filename")
                    or f"master.{fmt}")
                texts[fmt] = inspected.get("text") or ""
            except Exception:
                texts[fmt] = ""
    if not any(text.strip() for text in texts.values()):
        master_text = ctx.master_resume()
        if master_text.strip():
            texts = {"text": master_text}
    dry_run = args.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")
    report = proof.backfill_master_claims(
        _store(ctx), texts, dry_run=dry_run)
    if not texts:
        report["note"] = ("No master CV twins or master text "
                          "held; nothing to backfill.")
    ctx.log("ledger_backfill",
            f"dry_run={dry_run} would_pull={report['would_pull']} "
            f"pulled={report['pulled']}")
    return report


def tool_record_fit_feedback(ctx, args):
    proof = _proof()
    signal = str(args.get("signal") or "")
    if signal not in proof._FEEDBACK_SIGNALS:
        raise ToolError(
            "signal must be one of: "
            + ", ".join(sorted(proof._FEEDBACK_SIGNALS)))
    components = args.get("components")
    job = None
    if args.get("job_id") is not None:
        job = ctx.db.get_job(args.get("job_id"))
        if not job:
            raise ToolError(f"job {args.get('job_id')} not found")
    if not components:
        if job is None:
            raise ToolError(
                "record_fit_feedback needs components or a job_id "
                "to derive them from")
        fit = _fit_v2_for(ctx, job)
        ranked = sorted(
            ((name, comp) for name, comp
             in fit["components"].items()
             if comp.get("score") is not None),
            key=lambda pair: pair[1]["score"], reverse=True)
        if signal in ("user_bad", "skipped", "rejection",
                      "no_response"):
            ranked = list(reversed(ranked))
        components = [name for name, _comp in ranked[:2]]
    state = ctx.db.get_setting("fit_feedback_state", {}) or {}
    updated = proof.apply_fit_feedback(
        state if isinstance(state, dict) else {}, signal,
        components)
    ctx.db.set_setting("fit_feedback_state", updated)
    ctx.log("fit_feedback",
            f"{signal} on {', '.join(components)}; bounded "
            "adjustments saved")
    return {"feedback": updated, "components": components,
            "note": "Bounded: 5 points per component, 10 total. "
                    "Feedback reorders close calls; it never "
                    "overrides approval, the checklist, or the "
                    "fit bar."}


# -- artifact suite tools (Phase 2, v0.9.0) -------------------------------

def _artifacts_module():
    return _pipeline_module("artifacts")


def _artifact_target(ctx, args):
    """Resolve (job, packet) from packet_id or job_id."""
    store = _store(ctx)
    packet = None
    if args.get("packet_id") is not None:
        get_packet = getattr(store, "get_packet", None)
        packet = get_packet(int(args["packet_id"])) \
            if callable(get_packet) else None
        if packet is None:
            raise ToolError(
                f"packet {args.get('packet_id')} not found")
    job_id = args.get("job_id") or (packet or {}).get("job_id")
    if job_id is None:
        raise ToolError(
            "artifact tools need a packet_id or a job_id")
    job = ctx.db.get_job(job_id)
    if not job:
        raise ToolError(f"job {job_id} not found")
    if packet is None:
        packet = latest_packet_for(ctx, job.get("id"))
    if packet is None:
        raise ToolError(
            f"job {job_id} has no packet yet; prepare one first")
    return job, packet


def _artifact_keywords(job, packet):
    keywords = []
    for source in (packet.get("keywords_matched"),
                   packet.get("keywords_missing"),
                   jd_keywords(str(first(
                       job, "description", "job_description",
                       default="") or ""))):
        for keyword in as_list(source):
            if keyword and keyword not in keywords:
                keywords.append(str(keyword))
    return keywords


def tool_artifact_generate(ctx, args):
    """Generate one artifact kind, or all six when kind is absent.

    Rules only, reviewed claims only, humanizer plus unslop with
    the voice sample on every artifact. Failures are recorded
    with a transient or permanent class and never mark ready.
    LinkedIn note is draft only. There is no X DM kind."""
    module = _artifacts_module()
    kind = str(args.get("kind") or "").strip()
    if kind and kind not in module.ARTIFACT_KINDS:
        raise ToolError(
            f"unknown artifact kind: {kind}. Six kinds only "
            f"({', '.join(module.ARTIFACT_KINDS)}); no X DM.")
    job, packet = _artifact_target(ctx, args)
    if is_discarded(job):
        raise ToolError(
            f"job {job.get('id')} was discarded; artifacts are "
            "never generated for discarded roles.")
    store = _store(ctx)
    packet_file = packet.get("packet_file")
    get_file = getattr(store, "get_packet_file", None)
    if callable(get_file) and packet.get("id"):
        packet_file = get_file(packet["id"]) or packet_file
    masters = {}
    list_masters = getattr(store, "list_master_files", None)
    if callable(list_masters):
        masters = list_masters() or {}
    kinds = [kind] if kind else list(module.ARTIFACT_KINDS)
    ready, failures = [], []
    for one_kind in kinds:
        try:
            built = module.generate_artifact(
                one_kind, job=job, packet=packet,
                profile=ctx.profile(), claims=_ledger_claims(ctx),
                master_text=ctx.master_resume(),
                packet_file=packet_file, master_files=masters,
                keywords=_artifact_keywords(job, packet),
                banned_phrases=BANNED_PHRASES,
                writing_pass=_writing_pass,
                voice_sample=ctx.voice_sample() or None)
        except module.ArtifactFailure as exc:
            failures.append(store.record_artifact_failure(
                job["id"], packet["id"], one_kind,
                failure_class=exc.failure_class,
                reason=exc.reason))
            continue
        except Exception as exc:  # noqa: BLE001 - recorded, classed
            failures.append(store.record_artifact_failure(
                job["id"], packet["id"], one_kind,
                failure_class=module.classify_failure(str(exc)),
                reason=str(exc)))
            continue
        built["job_id"] = job["id"]
        built["packet_id"] = packet["id"]
        ready.append(store.save_artifact(built))
    rows = store.list_artifacts(packet_id=packet["id"])
    ctx.log("artifacts_generated",
            f"packet {packet['id']}: {len(ready)} ready, "
            f"{len(failures)} failed", job.get("id"))
    return {"job_id": job["id"], "packet_id": packet["id"],
            "artifacts": ready, "failures": failures,
            "interlock": module.interlock(rows),
            "checklist_extension": module.checklist_extension(
                rows, packet, banned_phrases=BANNED_PHRASES),
            "note": "Rules only, no model. LinkedIn note is "
                    "draft only, never sent in LinkedIn. "
                    "Failures never mark ready."}


def tool_artifact_list(ctx, args):
    """Artifacts for one packet: latest per kind by default,
    every version with include_versions, plus the interlock
    rail and checklist extension. Packet files migrate by
    reference first, so legacy packets show honestly."""
    module = _artifacts_module()
    job, packet = _artifact_target(ctx, args)
    store = _store(ctx)
    migrate = getattr(store, "migrate_packet_artifacts", None)
    if callable(migrate):
        migrate()
    rows = store.list_artifacts(packet_id=packet["id"])
    shown = rows if args.get("include_versions") else [
        row for row in store.list_artifacts(
            packet_id=packet["id"], latest_only=True)]
    return {"job_id": job["id"], "packet_id": packet["id"],
            "artifacts": shown,
            "interlock": module.interlock(rows),
            "checklist_extension": module.checklist_extension(
                rows, packet, banned_phrases=BANNED_PHRASES),
            "kinds": list(module.ARTIFACT_KINDS),
            "note": "Six kinds, no X DM. One next blocker at a "
                    "time. LinkedIn note is draft only."}



# -- Phase 3 reach tools ----------------------------------------------------

def _reach_modules():
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from discovery import community, reach
    return community, reach


def _canonical_rows(jobs, source_label):
    rows = []
    for job in jobs:
        rows.append({
            "company": job.get("company") or "",
            "title": job.get("title") or "",
            "location": job.get("location"),
            "cities": job.get("cities") or (
                [job["location"]] if job.get("location") else []),
            "url": job.get("apply_url") or job.get("job_url") or "",
            "apply_url": job.get("apply_url") or job.get("job_url"),
            "posted_at": job.get("date_posted"),
            "description": str(job.get("description") or "")[:12000],
            "external_id": job.get("external_id"),
            "source": source_label,
            "canonical_url": job.get("canonical_url"),
            "hunt_only": bool(job.get("hunt_only")),
            "provenance": job.get("provenance") or {},
        })
    return rows


def tool_run_reach_sweep(ctx, args):
    """Sweep HN, GitHub and Reddit lanes. Payloads work offline.

    Network fetch (HN thread, GitHub public issues) needs
    JAW_ATS_ALLOW_NETWORK=1, same gate as the ATS sweep. Reddit is
    manual deep-link only under its current terms; a payload from
    the user's own approved OAuth client can be supplied instead.
    """
    community, reach = _reach_modules()
    lanes = args.get("lanes") or ["hn_who_is_hiring", "github_jobs",
                                  "reddit_jobs"]
    payloads = args.get("payloads") or {}
    network = os.environ.get("JAW_ATS_ALLOW_NETWORK") == "1"
    report, all_rows = {}, []
    for lane in lanes:
        try:
            if lane == "hn_who_is_hiring":
                if "hn_who_is_hiring" in payloads:
                    jobs = community.parse(
                        payloads["hn_who_is_hiring"],
                        story_id=args.get("story_id"))
                elif network and args.get("story_id"):
                    jobs = community.fetch(
                        {"story_id": args["story_id"]})
                else:
                    report[lane] = {
                        "status": "needs_story_id_or_payload",
                        "note": "Find the current thread, pass "
                                "story_id with network enabled, or "
                                "supply the Algolia payload."}
                    continue
            elif lane == "github_jobs":
                if "github_jobs" in payloads:
                    jobs = reach.parse_github(payloads["github_jobs"])
                elif network:
                    jobs = reach.fetch_github(
                        {"query": args.get("query") or
                         "product manager hiring"})
                else:
                    report[lane] = {
                        "status": "network_off",
                        "note": "Keyless public GitHub API (60/hour "
                                "per IP). Set JAW_ATS_ALLOW_NETWORK=1 "
                                "or supply a payload."}
                    continue
            elif lane == "reddit_jobs":
                if "reddit_jobs" in payloads:
                    jobs = reach.parse_reddit(payloads["reddit_jobs"])
                else:
                    report[lane] = {
                        "status": "manual",
                        "deep_link": reach.reddit_deep_link(
                            args.get("subreddit") or "forhire",
                            args.get("query") or ""),
                        "note": "Reddit blocks unauthenticated API "
                                "traffic and requires approved OAuth "
                                "access (checked 14 Dec 2026). "
                                "Browse the deep link or supply a "
                                "payload from your own approved "
                                "client. Nothing is scraped."}
                    continue
            else:
                report[lane] = {"status": "unknown_lane"}
                continue
        except Exception as exc:  # one lane down, sweep continues
            report[lane] = {"status": "error", "detail": str(exc)[:300]}
            continue
        collapsed = reach.collapse_multicity(jobs)
        rows = _canonical_rows(collapsed, lane)
        all_rows.extend(rows)
        report[lane] = {"status": "ok", "fetched": len(jobs),
                        "after_multicity_collapse": len(collapsed)}
    result = save_jobs_batch(ctx, all_rows, "reach_sweep") \
        if all_rows else {"saved": [], "saved_count": 0,
                          "dropped": [], "duplicates": []}
    ctx.log("reach_sweep",
            f"lanes {lanes}, saved {result['saved_count']}")
    return {"lanes": report, "saved_count": result["saved_count"],
            "saved": result["saved"][:20],
            "duplicates": len(result["duplicates"]),
            "dropped": result["dropped"],
            "note": "Roles are saved for approval, never approved "
                    "by this tool. Attribution stays in provenance."}


def tool_record_sweep_presence(ctx, args):
    """Closed-role detection: two missed sweeps mark closed_at.

    Approval state is never changed. Closed roles leave the board
    (list_jobs) and reopen if seen again.
    """
    _community, reach = _reach_modules()
    seen_ids = args.get("seen_job_ids") or []
    source = args.get("source")
    jobs = ctx.db.list_jobs()
    if source:
        jobs = [j for j in jobs if j.get("source") == source]
    sweep_id = str(args.get("sweep_id") or iso_now())
    updated = reach.apply_sweep_presence(
        jobs, seen_ids, now=iso_now(), sweep_id=sweep_id)
    closed_now, reopened = [], []
    for before, after in zip(jobs, updated):
        if (before.get("missed_sweeps") != after.get("missed_sweeps")
                or before.get("closed_at") != after.get("closed_at")):
            ctx.db.update_job({
                "id": after["id"],
                "missed_sweeps": after.get("missed_sweeps") or 0,
                "closed_at": after.get("closed_at"),
                "closed_evidence": after.get("closed_evidence"),
            })
        if after.get("closed_at") and not before.get("closed_at"):
            closed_now.append(after["id"])
        if before.get("closed_at") and not after.get("closed_at"):
            reopened.append(after["id"])
    ctx.log("sweep_presence",
            f"{sweep_id}: closed {closed_now}, reopened {reopened}")
    return {"sweep_id": sweep_id, "checked": len(jobs),
            "closed_now": closed_now, "reopened": reopened,
            "note": "Approval state unchanged. Closed roles leave "
                    "the board; include_closed=true shows them."}



def tool_detect_closed_roles(ctx, args):
    """Positive-evidence closed-role detection for active roles.

    A role closes only when its ATS record or apply page answers
    404 or 410, or the page says it is closed or filled. Timeouts,
    403 walls and login pages are unknown and write nothing.
    Status is never rewritten; closed roles cannot be approved.
    Real fetches need JAW_ATS_ALLOW_NETWORK=1, the same gate as
    the ATS and reach sweeps. LinkedIn is never fetched.
    """
    if os.environ.get("JAW_ATS_ALLOW_NETWORK") != "1":
        return {"status": "network_off", "checked": 0, "written": 0,
                "closed_count": 0, "closed": [], "reopened": [],
                "unknown": [], "dry_run": bool(args.get("dry_run")),
                "note": "Set JAW_ATS_ALLOW_NETWORK=1 to probe apply "
                        "pages. Nothing was checked or written."}
    _community, reach = _reach_modules()
    jobs = ctx.db.list_jobs()
    wanted = {str(i) for i in (args.get("job_ids") or [])}
    if wanted:
        jobs = [j for j in jobs if str(j.get("id")) in wanted]
    report = reach.detect_closed_roles(
        jobs, fetcher=reach.http_fetch, now=iso_now(),
        limit=args.get("limit") or 20,
        dry_run=bool(args.get("dry_run")),
        recheck_closed=bool(args.get("recheck_closed")))
    for update in report.pop("updates", []):
        ctx.db.update_job(update)
    ctx.log("detect_closed_roles",
            f"checked {report['checked']}, closed "
            f"{report['closed_count']}, unknown "
            f"{len(report['unknown'])}, written {report['written']}")
    return report


def tool_profile_ingest(ctx, args):
    """Ingest GitHub profile, portfolio, or LinkedIn export zip.

    Claims start unreviewed in the proof ledger, like every other
    ingest. Portfolio crawl is SSRF guarded and same-host only.
    LinkedIn reads only the export zip the user supplies.
    """
    ingest = _pipeline_module("profile_ingest")
    proof = _proof()
    kind = str(args.get("kind") or "")
    if kind == "github":
        if args.get("user") is not None:
            text = ingest.github_profile_text(
                args.get("user") or {}, args.get("repos") or [])
            label = "github:" + str(
                (args.get("user") or {}).get("login") or "profile")
        elif args.get("username"):
            if os.environ.get("JAW_ATS_ALLOW_NETWORK") != "1":
                raise ToolError(
                    "network is off; supply user and repos payloads, "
                    "or set JAW_ATS_ALLOW_NETWORK=1 for the keyless "
                    "public GitHub API fetch (60/hour per IP)")
            from discovery.fetch import fetch_json
            user_url, repos_url = ingest.github_profile_urls(
                args["username"])
            headers = {"Accept": "application/vnd.github+json"}
            user = fetch_json(user_url, headers=headers)
            repos = fetch_json(repos_url, headers=headers)
            text = ingest.github_profile_text(user, repos)
            label = "github:" + str(args["username"])
        else:
            raise ToolError("github ingest needs username or user "
                            "and repos payloads")
        ledger_kind = "github"
    elif kind == "portfolio":
        url = str(args.get("url") or "")
        if not url:
            raise ToolError("portfolio ingest needs url")
        if args.get("html") is not None:
            # Offline payload path, still SSRF checked.
            ingest.assert_public_url(
                url, resolver=lambda host: ["93.184.216.34"])
            text = str(args["html"])
            label = "portfolio:" + url
        else:
            if os.environ.get("JAW_ATS_ALLOW_NETWORK") != "1":
                raise ToolError(
                    "network is off; supply html, or set "
                    "JAW_ATS_ALLOW_NETWORK=1 for the SSRF-guarded "
                    "same-host crawl")
            crawled = ingest.crawl_portfolio(url)
            text = crawled["text"]
            label = "portfolio:" + url
        ledger_kind = "portfolio"
    elif kind == "linkedin_zip":
        if not args.get("content_base64"):
            raise ToolError(
                "linkedin_zip needs content_base64 of the export "
                "zip the user downloaded themselves")
        try:
            data = base64.b64decode(args["content_base64"])
            text = ingest.linkedin_zip_text(data)
        except ValueError as exc:
            raise ToolError(str(exc))
        label = "linkedin_export"
        ledger_kind = "linkedin_zip"
    else:
        raise ToolError("kind must be github, portfolio or "
                        "linkedin_zip")
    if not text.strip():
        raise ToolError("nothing readable to ingest; no claims "
                        "were invented")
    report = proof.ingest_source(
        _store(ctx), kind=ledger_kind, label=label, text=text,
        reviewed=bool(args.get("reviewed")))
    ctx.log("profile_ingested",
            f"{ledger_kind}: pulled {report['pulled']}")
    return {"report": report, "counts": _store(ctx).ledger_counts(),
            "note": "Claims start unreviewed and are not used "
                    "until reviewed."}


def tool_onboarding_run(ctx, args):
    onboarding = _pipeline_module("onboarding")
    dry_run = args.get("dry_run", True)
    if not isinstance(dry_run, bool):
        raise ToolError("dry_run must be true or false")

    def save(summary):
        profile = dict(ctx.profile())
        profile.update({"name": summary["name"],
                        "email": summary["email"],
                        "target_titles": summary["titles"],
                        "home_country": summary["home_country"],
                        "remote": summary["remote"],
                        "discovery_lanes": summary["lanes"]})
        ctx.db.set_setting("profile", profile)
        ctx.db.set_setting("onboarding_summary", summary)

    result = onboarding.run_onboarding(
        args.get("answers") or {}, dry_run=dry_run, save=save)
    ctx.log("onboarding",
            f"dry_run={dry_run} complete={result['complete']}")
    return result


def tool_source_calibration(ctx, args):
    _community, reach = _reach_modules()
    outcomes = args.get("outcomes")
    if outcomes is None:
        outcomes = []
        for job in ctx.db.list_jobs():
            outcome = job.get("submission_outcome")
            if outcome:
                outcomes.append({"source": job.get("source"),
                                 "outcome": outcome})
    calibration = reach.calibrate_sources(outcomes)
    return {"sources": calibration,
            "note": "Bounded at 5 points, zero until 5 scored "
                    "outcomes. Reorders close calls only; never "
                    "overrides approval or the fit bar."}
# -- instrument tools (Phase 4) -----------------------------------------
# Read-only views over the same rows the board shows. Rules-only,
# zero spend, secrets never rendered. delta_digest only writes when
# record_snapshot is explicitly true, and what it writes is the
# numeric snapshot the next delta compares against.

def _instrument():
    root = str(Path(__file__).resolve().parents[1])
    if root not in sys.path:
        sys.path.insert(0, root)
    from jaw_platform import instrument
    return instrument


def _instrument_rows(ctx):
    store = _store(ctx)
    def rows(name, default, **kw):
        fn = getattr(store, name, None)
        if not callable(fn):
            return default
        try:
            return fn(**kw)
        except Exception:
            return default
    return store, {
        "jobs": rows("list_jobs", []),
        "packets": rows("list_packets", []),
        "evidence": rows("list_submission_evidence", []),
        "notifications": rows("list_notifications", []),
        "dispatch": rows("list_dispatch", []),
        "events": rows("list_events", [], limit=200),
        "scan_runs": rows("list_scan_runs", [], limit=200),
        "transitions": rows("list_transitions", [], limit=200),
        "claims": rows("list_claims", [], limit=100000),
        "edges": rows("list_claim_edges", []),
        "sources": rows("list_profile_sources", []),
    }


def tool_dashboard_kpis(ctx, args):
    inst = _instrument()
    _, data = _instrument_rows(ctx)
    return inst.compute_kpis(
        data["jobs"], packets=data["packets"],
        evidence=data["evidence"],
        notifications=data["notifications"],
        dispatch=data["dispatch"])


def tool_activity_stream(ctx, args):
    inst = _instrument()
    _, data = _instrument_rows(ctx)
    return inst.activity_stream(
        events=data["events"], scan_runs=data["scan_runs"],
        transitions=data["transitions"],
        notifications=data["notifications"],
        limit=int(args.get("limit") or 50))


def tool_claims_graph(ctx, args):
    inst = _instrument()
    _, data = _instrument_rows(ctx)
    return inst.claims_graph(
        data["claims"], data["edges"], data["sources"],
        cap=int(args.get("cap") or 60))


def tool_provider_routing_status(ctx, args):
    inst = _instrument()
    store = _store(ctx)
    config = {}
    try:
        config = store.get_setting("provider_routing", {}) or {}
    except Exception:
        config = {}
    return inst.provider_routing_view(
        config=config if isinstance(config, dict) else {},
        configured={"ollama": bool(os.environ.get("OLLAMA_HOST"))})


def tool_delta_digest(ctx, args):
    inst = _instrument()
    store, data = _instrument_rows(ctx)
    kpis = inst.compute_kpis(
        data["jobs"], packets=data["packets"],
        evidence=data["evidence"],
        notifications=data["notifications"],
        dispatch=data["dispatch"])
    snapshot = inst.kpi_snapshot(kpis)
    previous = None
    try:
        previous = store.get_cursor("delta_digest_snapshot")
    except Exception:
        previous = None
    result = inst.delta_digest(
        snapshot, previous if isinstance(previous, dict) else None)
    result["snapshot"] = snapshot
    if args.get("record_snapshot"):
        store.set_cursor("delta_digest_snapshot", snapshot)
        ctx.log("delta_digest_snapshot",
                "Delta digest snapshot recorded")
        result["recorded"] = True
    else:
        result["recorded"] = False
    return result


def tool_followup_queue(ctx, args):
    inst = _instrument()
    _, data = _instrument_rows(ctx)
    return inst.followup_queue(data["jobs"])


def tool_transition_log(ctx, args):
    store = _store(ctx)
    list_transitions = getattr(store, "list_transitions", None)
    if not callable(list_transitions):
        return {"transitions": [],
                "note": "transition log unavailable"}
    rows = list_transitions(
        entity=args.get("entity") or None,
        entity_id=args.get("entity_id"),
        job_id=args.get("job_id"),
        limit=int(args.get("limit") or 100))
    return {"transitions": rows, "count": len(rows),
            "immutable": True}


TOOLS = [
    # name, description, schema, handler
    ("get_workflow_state", "Counts per stage and ring, plus ring-ordered "
     "lists: awaiting approval/tailoring, packets ready, ready to submit, "
     "blocked, stuck, eligibility, referrals, checklist blocks.",
     _schema(), tool_get_workflow_state),
    ("list_jobs", "Full board: every role with packets, profile summary, "
     "recent events.", _schema({"status": {"type": "string"},
     "ring": {"type": ["integer", "string"]},
     "event_limit": {"type": "integer"}}), tool_list_jobs),
    ("refresh_discovery", "Honest stub: records the request and returns "
     "discovery instructions. Discovery is agent-driven; save findings "
     "with save_discovered_jobs. Never fakes results.",
     _schema(), tool_refresh_discovery),
    ("set_employer_seeds", "Store validated employer seed list "
     "(company, ats, explicit board token). Tokens never guessed; "
     "invalid entries refused with every problem named.",
     _schema({"seeds": {"type": "array",
                        "items": {"type": "object"}},
              "text": {"type": "string"},
              "format": {"type": "string"}}),
     tool_set_employer_seeds),
    ("get_employer_seeds", "Read the stored seed list, its board "
     "instances, last run times and honest source health. Empty "
     "means no seeds yet.",
     _schema(), tool_get_employer_seeds),
    ("get_cover_template_bank", "Cover letter template bank agents "
     "must browse before drafting: version, research sources, every "
     "template with tone, taste, structure slots, word cap and "
     "patterns. With job_id it also returns the selected template "
     "ids and the drafting instruction. Record ids and version on "
     "the packet; humanizer plus unslop after drafting; rendered "
     "cover PDF exactly one page or the checklist hard-fails.",
     _schema({"job_id": {"type": ["integer", "string"]}}),
     tool_get_cover_template_bank),
    ("run_ats_sweep", "Sweep every due employer ATS board through "
     "its public endpoint, save real roles with true posting "
     "dates, record source health. Never approves or applies. "
     "Board fetch only with JAW_ATS_ALLOW_NETWORK=1; without it "
     "the due list returns and nothing is invented. "
     "force=true sweeps outside the cadence window.",
     _schema({"force": {"type": "boolean"},
              "limit": {"type": "integer"},
              "per_board_limit": {"type": "integer"},
              "titles": {"type": "array",
                         "items": {"type": "string"}},
              "filter_titles": {"type": "boolean"}}),
     tool_run_ats_sweep),
    ("refresh_digest", "Honest stub: records the request and returns "
     "email-alert scan instructions. Save findings with save_scan_results.",
     _schema(), tool_refresh_digest),
    ("save_discovered_jobs", "Save discovered roles. Dedupe, ring from "
     "real posting date, whitelist/blacklist and eligibility applied at "
     "save time. Over 30 days dropped.",
     _schema(_JOBS, ["jobs"]), tool_save_discovered_jobs),
    ("save_scan_results", "Save email-scan roles. Dedupe by message and "
     "company+title. No posting date means ring unknown.",
     _schema(_JOBS, ["jobs"]), tool_save_scan_results),
    ("save_job_description", "Save full job description and real posting "
     "date. This is how an alert role earns its ring.",
     _schema({**_JOB_ID, "description": {"type": "string"},
              "posted_at": {"type": "string"}}, ["job_id", "description"]),
     tool_save_job_description),
    ("save_external_apply_link", "Record a hunt-only check: external apply "
     "URL (validated non-LinkedIn) or not_found=true.",
     _schema({**_JOB_ID, "external_apply_url": {"type": "string"},
              "not_found": {"type": "boolean"}}, ["job_id"]),
     tool_save_external_apply_link),
    ("drive_workflow", "One agent per application: watchdog, one dispatch "
     "record per approved role, tailor each, then dispatch sends under "
     "the CPU and load cap and 5 starts per hour per site. Dispatched, "
     "running and queued reported apart.",
     _schema(), tool_drive_workflow),
    ("run_automation_cycle", "One full pass with a one-line summary. "
     "Discovery/email scan steps return agent instructions, honestly.",
     _schema(), tool_run_automation_cycle),
    ("prepare_packet", "Tailor one approved role with the deterministic "
     "add-only stub (no LLM): supported keywords added, diff proof with "
     "removed=[], requirement-evidence map, banned-phrase check, and "
     "the exact packet CV file built from the master file. "
     "Refuses non-approved and country-restricted roles.",
     _schema({**_JOB_ID,
              "accepted_cv_formats": {"type": "array"}},
             ["job_id"]), tool_prepare_packet),
    ("save_packet", "Save an agent-produced packet with reviewer fields. "
     "Pass added_keywords so words are edited inside the DOCX master; "
     "the packet carries the exact CV file to upload. Lands at ready; "
     "needs materials approval unless Auto mode is on.",
     _schema({**_JOB_ID, "tailored_resume": {"type": "string"},
              "cover_letter": {"type": "string"},
              "scores": {"type": "object"},
              "reviewer_notes": {"type": "string"},
              "requirement_evidence_map": {"type": "array"},
              "added_keywords": {"type": "array"},
              "missing_keywords": {"type": "array"},
              "keyword_coverage_percent": {"type": "number"},
              "accepted_cv_formats": {"type": "array"},
              "cv_file": {"type": "object"}},
             ["job_id", "tailored_resume", "cover_letter"]),
     tool_save_packet),
    ("submit_all_ready", "Per-application dispatch: watchdog first, one "
     "dispatch record and agent per ready role, 16-item checklist per "
     "role, CPU and load concurrency cap, 5 starts per hour per site, "
     "queued roles carry wait reasons and ETA. Without a runner, "
     "records runner_not_installed and sends nothing.",
     _schema(), tool_submit_all_ready),
    ("request_submission", "Submit one role whose packet is approved and "
     "checklist-clean, via the runner hook. Checklist hard fail blocks "
     "with exact failed items.",
     _schema(_JOB_ID, ["job_id"]), tool_request_submission),
    ("check_stuck_submissions", "Watchdog: roles submitting over 4 hours "
     "fail with one queued retry (email check not wired in this server, "
     "stated plainly).", _schema(), tool_check_stuck_submissions),
    ("save_submission_result", "Record a submission outcome: submitted "
     "with confirmation wording and immutable evidence (CV and cover "
     "letter as sent, screening Q and A, salary answer, route, URL, "
     "timestamp, receipt, attempt chain; missing fields labelled "
     "incomplete), blocked/failed with exact reason, or "
     "needs_handoff/captcha/needs_user, which discards the role "
     "with its reason (never parked, never resubmitted).",
     _schema({**_JOB_ID, "outcome": {"type": "string",
              "enum": ["submitted", "blocked", "failed",
                       "needs_handoff", "captcha", "needs_user"]},
              "confirmation": {"type": "string"},
              "reason": {"type": "string"},
              "evidence": {"type": "object"}}, ["job_id", "outcome"]),
     tool_save_submission_result),
    ("refresh_application_status", "Inbox check for confirmations/replies. "
     "Honest not-configured unless an email lane is set; this server "
     "never reads email itself.", _schema(),
     tool_refresh_application_status),
    ("send_heartbeat", "Build and log the heartbeat digest, naming "
     "every discarded needs-handoff role with its reason. Sends no "
     "external message; the agent delivers it.",
     _schema(), tool_send_heartbeat),
    ("get_automatic_applications", "Read the automatic-applications "
     "toggle and preset parameters. Ships OFF; only the user turns "
     "it on. Read-only.",
     _schema(), tool_get_automatic_applications),
    ("evaluate_automatic_application", "Evaluate one role against "
     "the automatic-applications preset and return the parameter "
     "match proof. Read-only; approves nothing.",
     _schema(_JOB_ID, ["job_id"]),
     tool_evaluate_automatic_application),
    ("discard_handoff_role", "Discard one needs-handoff role with "
     "its reason: out of every active queue, record kept in the "
     "tracker and history, never resubmitted, named in the digest.",
     _schema({**_JOB_ID, "reason": {"type": "string"}},
             ["job_id", "reason"]), tool_discard_handoff_role),
    ("get_submission_evidence", "Read the immutable submission evidence "
     "for one role: CV and cover letter as sent, screening Q and A, "
     "salary answer, route, URL, timestamp, confirmation receipt, "
     "attempt chain, completeness and content hash. Read-only.",
     _schema(_JOB_ID, ["job_id"]), tool_get_submission_evidence),
    ("backfill_submission_evidence", "Backfill evidence for applied "
     "roles from packets, screening answers and events where held. "
     "Missing fields labelled incomplete, never invented. Idempotent.",
     _schema(), tool_backfill_submission_evidence),
    ("dispatch_report", "Per-application dispatch report: total, "
     "dispatched, running, queued, wait reasons and every record. "
     "One agent per approved application. Read-only.",
     _schema(), tool_dispatch_report),
    ("set_voice_sample", "Save the user writing sample (2 to 3 "
     "paragraphs) for humanizer voice matching in packets, cover "
     "letters, answers, outreach and follow-ups. No detector promise.",
     _schema({"voice_sample": {"type": "string"}}, ["voice_sample"]),
     tool_set_voice_sample),
    ("set_master_cover_letter", "Store the master cover letter "
     "text and master filename. Tailoring preserves tone, style "
     "and design; employer, role and ATS slots only.",
     _schema({"text": {"type": "string"},
              "filename": {"type": "string"}}, ["text"]),
     tool_set_master_cover_letter),
    ("get_master_cover_letter", "Read the stored master cover "
     "letter, filename, words and hash. Read-only.",
     _schema(), tool_get_master_cover_letter),
    ("set_form_filling_guide", "Save the editable Application "
     "Form Filling Guide from Settings. Effective on the next "
     "dispatch; version logged in evidence.",
     _schema({"text": {"type": "string"}}, ["text"]),
     tool_set_form_filling_guide),
    ("get_form_filling_guide", "Read the current Application Form "
     "Filling Guide and version. Submission agents must follow it.",
     _schema(), tool_get_form_filling_guide),
    ("list_pending_notifications", "Drain step for submission "
     "alerts: every successful submission queues one alert, unique "
     "on evidence id. Call this after every submission batch and "
     "send each alert promptly in chat, one message per submission "
     "with its tracker deep link, then mark each sent. Never batch "
     "alerts away. Quiet hours defer, never drop; deferred rows "
     "show only with include_deferred=true.",
     _schema({"include_deferred": {"type": "boolean"},
              "limit": {"type": "integer"}}),
     tool_list_pending_notifications),
    ("mark_notification_sent", "Mark one submission alert delivered "
     "after the user has it in chat (or the webhook or Telegram "
     "bot accepted it). "
     "Idempotent: marking a sent alert again changes nothing.",
     _schema({"notification_id": {"type": "integer"},
              "evidence_id": {"type": "integer"},
              "channel": {"type": "string",
                          "enum": ["agent_chat", "webhook", "telegram"]}}),
     tool_mark_notification_sent),
    ("get_notification_settings", "Read submission-alert settings "
     "and outbox counts. Alerts ship ON, channel agent_chat, "
     "timezone Africa/Lagos unless the user set another.",
     _schema(), tool_get_notification_settings),
    ("update_notification_settings", "Update submission-alert "
     "settings: enabled (default ON), channel (agent_chat, "
     "webhook or telegram), webhook_url, quiet_hours_start and quiet_hours_end "
     "(24h HH:MM local, defer not drop), timezone, "
     "tracker_base_url for alert links.",
     _schema({"settings": {"type": "object"},
              "enabled": {"type": "boolean"},
              "channel": {"type": "string",
                          "enum": ["agent_chat", "webhook", "telegram"]},
              "webhook_url": {"type": "string"},
              "quiet_hours_start": {"type": ["string", "null"]},
              "quiet_hours_end": {"type": ["string", "null"]},
              "timezone": {"type": "string"},
              "tracker_base_url": {"type": "string"}}),
     tool_update_notification_settings),
    ("update_profile", "Save profile fields: contact details, "
     "master_resume, submit_mode (auto|packet_review), whitelist, "
     "blacklist, home_country, target companies, answer bank, salary "
     "benchmark. Saving keyword lists re-checks the board.",
     _schema({"profile": {"type": "object"}}), tool_update_profile),
    ("import_resume_file", "Import the master CV: content_base64 + "
     "filename stores PDF and/or DOCX master bytes as the design "
     "(twins apart, hash and pages recorded) and extracts text for "
     "tailoring. Plain text via text or .txt/.md. A PDF with a thin "
     "text layer still stores and uploads unchanged. Nothing "
     "invented, nothing re-rendered.",
     _schema({"filename": {"type": "string"}, "text": {"type": "string"},
              "content_base64": {"type": "string"}}),
     tool_import_resume_file),
    ("set_master_file", "Store one master CV file twin (PDF or DOCX "
     "bytes, content_base64 + filename). The file is the design; "
     "packets edit words inside it or upload the PDF unchanged.",
     _schema({"filename": {"type": "string"},
              "content_base64": {"type": "string"}},
             ["filename", "content_base64"]),
     tool_set_master_file),
    ("get_master_file_status", "Master CV file status: PDF/DOCX "
     "twins held, filename, size, pages, hash, twin status, and "
     "the allow_text_fallback consent setting. Read-only.",
     _schema(), tool_get_master_file_status),
    ("download_master_file", "Download one stored master CV twin "
     "as base64 with its metadata. Read-only.",
     _schema({"format": {"type": "string",
                         "enum": ["pdf", "docx"]}}, ["format"]),
     tool_download_master_file),
    ("get_packet_file", "The exact CV file a packet uploads, as "
     "base64 with filename, format, hash lineage and design proof. "
     "Upload this exact file; never re-render from text.",
     _schema({**_JOB_ID, "packet_id": {"type": "integer"}}),
     tool_get_packet_file),
    ("set_allow_text_fallback", "USER-ONLY. Consent for a labelled "
     "text fallback when no master CV file is held. Default false; "
     "only the user turns it on. With a master file held it changes "
     "nothing: packets upload the file built from the master.",
     _schema({"allowed": {"type": "boolean"}}, ["allowed"]),
     tool_set_allow_text_fallback),
    ("set_application_details", "Record how an application was sent and "
     "the proof link. Marks applied only with real confirmation.",
     _schema({**_JOB_ID, "method": {"type": "string"},
              "proof_link": {"type": "string"},
              "confirmation": {"type": "string"},
              "mark_applied": {"type": "boolean"}}, ["job_id"]),
     tool_set_application_details),
    ("update_tracker_row", "Edit tracker fields: notes, follow_up_date, "
     "salary, industry, role_family, work_mode, location, "
     "salary_answer, knockout questions/answers, connections, "
     "cover_letter_mode (yes/no/website/no option/unknown), "
     "resume_variant, resume_upload, resume_form_filled "
     "(yes/no/Indeed/unknown), latest_word, latest_word_date, "
     "contact_name, contact_email (verified or user-entered only, "
     "never guessed), shade, priority, flag.",
     _schema({**_JOB_ID, "fields": {"type": "object"}}, ["job_id"]),
     tool_update_tracker_row),
    # Read-only extra tools (jaw_platform.mcp_extras). No token needed;
    # they never approve, send, or mutate state.
    ("score_job_fit", "Explainable 0-100 fit score and band for one "
     "job (job_id on the board, or a job dict) against the profile. "
     "Read-only; never approves.",
     _schema({**_JOB_ID, "job": {"type": "object"},
              "profile": {"type": "object"}}), tool_score_job_fit),
    ("evaluate_lead_quality", "Deterministic lead-quality / ghost-risk "
     "screen for one job, every deduction listed. Read-only.",
     _schema({**_JOB_ID, "job": {"type": "object"}}),
     tool_evaluate_lead_quality),
    ("extract_lead_intel", "Structured facts (pay, work mode, "
     "deadline, requirements, sponsorship) from one posting. Missing "
     "facts stay null. Read-only.",
     _schema({**_JOB_ID, "job": {"type": "object"}}),
     tool_extract_lead_intel),
    ("get_pending_approvals", "Roles awaiting user approval and "
     "packets awaiting materials review. Read-only; only the user "
     "approves.",
     _schema({"limit": {"type": "integer"}}),
     tool_get_pending_approvals),
    ("get_tracker_summary", "Funnel counts by stage/ring/source, "
     "response rate and fit summary. Read-only.",
     _schema(), tool_get_tracker_summary),
    ("ats_fetch", "Parse one employer's public ATS board "
     "(greenhouse/lever/ashby/smartrecruiters/workable/recruitee/"
     "personio/breezy) from a supplied payload. No network call "
     "unless the server runs with JAW_ATS_ALLOW_NETWORK=1; otherwise "
     "returns status unavailable with the endpoint it would use. "
     "Read-only; saves nothing.",
     _schema({"provider": {"type": "string"},
              "board": {"type": "string"}, "payload": {}},
             ["provider"]), tool_ats_fetch),
    # Read-only provider tools (providers/service.py). No token needed;
    # they never approve, send, or mutate state. Spend never stalls:
    # paid/quota-exhausted/unconnected tiers pivot to free defaults.
    ("provider_capabilities", "Probe every data provider: connected "
     "or missing, connect link, free allowance, what it unlocks, and "
     "the budget caps. Read-only, calls no provider, returns no key. "
     "Missing providers never block the hunt.",
     _schema({"capability": {"type": "string",
                             "enum": ["jobs", "salary", "people",
                                      "posts"]}}),
     tool_provider_capabilities),
    ("top10_strong_fits", "Top 10 strong fits table (company, role, "
     "location, salary, date, link, why it fits) from stored jobs, "
     "merged with provider rows when the board cannot fill it: "
     "keyless free feeds, Hirebase direct free tier, then Firecrawl "
     "credits inside the budget cap. Read-only; saves nothing. "
     "fetch=false uses stored/supplied rows only. Every result names "
     "the tier that served it and any tier skipped.",
     _schema({"titles": {"type": "array", "items": {"type": "string"}},
              "city": {"type": "string"},
              "country_code": {"type": "string"},
              "remote": {"type": "boolean"},
              "days": {"type": "integer"},
              "limit": {"type": "integer"},
              "fetch": {"type": "boolean"},
              "rows": {"type": "array", "items": {"type": "object"}}}),
     tool_top10_strong_fits),
    ("best_paying_jobs", "Best-Paying table: highest salary-stated "
     "roles for the profile titles/location, from stored jobs merged "
     "with provider rows (salary sort) when needed. Currencies are "
     "shown per row and never converted at an invented rate; mixed "
     "currencies are flagged. Read-only; saves nothing.",
     _schema({"titles": {"type": "array", "items": {"type": "string"}},
              "city": {"type": "string"},
              "country_code": {"type": "string"},
              "remote": {"type": "boolean"},
              "days": {"type": "integer"},
              "limit": {"type": "integer"},
              "fetch": {"type": "boolean"},
              "rows": {"type": "array", "items": {"type": "object"}}}),
     tool_best_paying_jobs),
    ("salary_benchmark", "Market salary percentiles (median, p25, "
     "p75, confidence, sample size) by title or posting URL: "
     "Hirebase direct free tier first, own posting corpus as the "
     "free default pivot. Compared with the floor-target-stretch "
     "benchmark when one matches. Read-only; no figure is invented "
     "when no tier can serve.",
     _schema({"title": {"type": "string"}, "url": {"type": "string"},
              "region": {"type": "string"}, "level": {"type": "string"},
              "currency": {"type": "string"}}),
     tool_salary_benchmark),
    ("find_execs", "Find the two execs who own a hire at a company: "
     "the hiring manager and their VP/C-level boss (founder at a "
     "small company), each with ownership confidence and reasons. "
     "Verified email via the firecrawl-enrich/Hunter/Apollo "
     "waterfall; guessed patterns are never verified. "
     "Do-not-contact is a hard block. Read-only; sends nothing.",
     _schema({"company": {"type": "string"},
              "domain": {"type": "string"},
              "role": {"type": "string"},
              "company_size": {"type": "integer"},
              "limit": {"type": "integer"},
              "fetch": {"type": "boolean"},
              "resolve_email": {"type": "boolean"},
              "candidates": {"type": "array",
                             "items": {"type": "object"}},
              "do_not_contact": {"type": "array",
                                 "items": {"type": "string"}}}),
     tool_find_execs),
    ("exec_posts", "Recent-post research for one exec (90 days): "
     "their own dated, linked posts, company news labelled apart, "
     "and a plain statement when nothing is recent. Supplied/stored "
     "items first, then web/Apify/Firecrawl posts tiers. Read-only.",
     _schema({"person": {"type": "object"},
              "person_name": {"type": "string"},
              "company": {"type": "string"},
              "linkedin_url": {"type": "string"},
              "days": {"type": "integer"},
              "fetch": {"type": "boolean"},
              "posts": {"type": "array", "items": {"type": "object"}},
              "do_not_contact": {"type": "array",
                                 "items": {"type": "string"}}}),
     tool_exec_posts),
    ("draft_exec_outreach", "Draft a short outreach email tying the "
     "user's experience bullets to a dated, linked quote from the "
     "exec. DRAFT ONLY: nothing is sent, ever; the user approves "
     "and sends it themselves. Refuses without quote+date+link, on "
     "company news, or when do-not-contact. Returns the outreach "
     "checklist (quote verified, do-not-contact clear, email "
     "verified, drafts-only, budget zero paid).",
     _schema({"person": {"type": "object"},
              "person_name": {"type": "string"},
              "company": {"type": "string"},
              "role_title": {"type": "string"},
              "post": {"type": "object"},
              "experience_bullets": {"type": "array",
                                     "items": {"type": "string"}},
              "fetch_posts": {"type": "boolean"},
              "do_not_contact": {"type": "array",
                                 "items": {"type": "string"}}}),
     tool_draft_exec_outreach),
    ("gate_explain", "Why one role is shown, filtered, parked or "
     "discarded: verdict, stable rule codes, evidence, fix hint, "
     "signal strip and recorded gate events. Record-only; changes "
     "no decision. Read-only.",
     _schema(_JOB_ID, ["job_id"]), tool_gate_explain),
    ("source_diagnostics", "Per-source diagnostics from the health "
     "log: last attempt, last success, attempts, failures, error "
     "class and one repair hint. Never-run sources say so. "
     "Fetches nothing, spends nothing. Read-only.",
     _schema(), tool_source_diagnostics),
    ("cadence_status", "Hunt, pipeline, digest and self-improve "
     "slots: schedule, last recorded run, next slot, outcome and "
     "pause state, in the user timezone. No run recorded says so. "
     "Read-only.",
     _schema({"timezone": {"type": "string"}}),
     tool_cadence_status),
    ("grow_gaps", "Grow view: repeated missing proof terms across "
     "strong matches, counted once per role, with examples. A gap "
     "means not found in profile evidence, never that you lack it. "
     "Rules only, read-only.",
     _schema({"min_fit": {"type": "integer"},
              "limit": {"type": "integer"}}),
     tool_grow_gaps),
    ("ledger_ingest", "Ingest a profile source into the proof "
     "ledger: file (PDF, DOCX, TXT, MD), JSON Resume, or manual "
     "text. Dedup by kind plus content hash; report pulled, "
     "skipped, capped; location detected or not stated; claims "
     "start unreviewed and are not used until reviewed.",
     _schema({"kind": {"type": "string",
                       "enum": ["file", "json_resume", "manual",
                                "master_cv"]},
              "label": {"type": "string"},
              "filename": {"type": "string"},
              "text": {"type": "string"},
              "json_resume": {"type": "object"},
              "content_base64": {"type": "string"},
              "reviewed": {"type": "boolean"}}),
     tool_ledger_ingest),
    ("ledger_upsert_claim", "Add or update one claim under a "
     "profile source. Dedup by kind plus normalised text; "
     "reviewed=true marks it reviewed and never flips back.",
     _schema({"source_id": {"type": "integer"},
              "kind": {"type": "string"},
              "text": {"type": "string"},
              "section": {"type": "string"},
              "detail": {"type": "object"},
              "confidence": {"type": "number"},
              "reviewed": {"type": "boolean"}},
             ["source_id", "text"]),
     tool_ledger_upsert_claim),
    ("ledger_link", "Link two claims with a relation (supports, "
     "uses, proves). Idempotent; a claim cannot link to itself.",
     _schema({"from_claim_id": {"type": "integer"},
              "to_claim_id": {"type": "integer"},
              "relation": {"type": "string"}},
             ["from_claim_id", "to_claim_id"]),
     tool_ledger_link),
    ("ledger_query", "FTS5 claim search plus one-hop edge "
     "neighbours, each neighbour naming the claim it came via. "
     "reviewed_only filters to reviewed claims. Read-only.",
     _schema({"query": {"type": "string"},
              "limit": {"type": "integer"},
              "reviewed_only": {"type": "boolean"}}, ["query"]),
     tool_ledger_query),
    ("ledger_explain_role", "Why this role, why now, what is "
     "missing, citing reviewed claims: at least two claims plus "
     "one gap, or insufficient evidence said plainly. Persists "
     "requirements, evidence links and the fit v2 breakdown. "
     "Record-only; changes no decision.",
     _schema(_JOB_ID, ["job_id"]), tool_ledger_explain_role),
    ("ledger_profile", "Profile surface: sources with claim and "
     "reviewed counts, claims, edges and ledger counts. "
     "Read-only.",
     _schema({"limit": {"type": "integer"}}), tool_ledger_profile),
    ("ledger_delete_source", "Delete one profile source; its "
     "claims, edges, FTS rows and requirement evidence cascade "
     "away. Counts returned.",
     _schema({"source_id": {"type": "integer"}}, ["source_id"]),
     tool_ledger_delete_source),
    ("ledger_backfill_master", "Backfill claims from master CV "
     "twins only. Dry-run by default and saves nothing; a real "
     "run needs dry_run=false and its claims still start "
     "unreviewed, never auto-used before review.",
     _schema({"dry_run": {"type": "boolean"}}),
     tool_ledger_backfill_master),
    ("record_fit_feedback", "Bounded fit feedback: one signal "
     "(user_good, user_bad, applied, skipped, response, "
     "interview, offer, rejection, no_response) moves named "
     "components by one point, capped at 5 per component and 10 "
     "total. Never overrides approval or the fit bar.",
     _schema({**_JOB_ID, "signal": {"type": "string"},
              "components": {"type": "array",
                             "items": {"type": "string"}}},
             ["signal"]),
     tool_record_fit_feedback),
    ("artifact_generate", "Generate the six-artifact suite for one "
     "packet, or one kind: tailored resume PDF (existing DOCX flow "
     "by reference), full CV PDF, cover letter, cold email, "
     "LinkedIn note (draft only, never sent in LinkedIn), founder "
     "three-liner. No X DM. Rules only from reviewed claims, "
     "humanizer plus unslop with voice sample, keyword coverage "
     "matched/missing/injected, failures recorded transient or "
     "permanent and never ready.",
     _schema({**_JOB_ID, "packet_id": {"type": "integer"},
              "kind": {"type": "string",
                       "enum": ["tailored_resume_pdf",
                                "full_cv_pdf", "cover_letter",
                                "cold_email", "linkedin_note",
                                "founder_three_liner"]}}),
     tool_artifact_generate),
    ("artifact_list", "Artifacts for one packet with versions, "
     "coverage, hash lineage, the interlock rail (single next "
     "blocker) and the checklist extension subchecks. Packet "
     "files migrate by reference first. Read-only apart from "
     "that idempotent migration.",
     _schema({**_JOB_ID, "packet_id": {"type": "integer"},
              "include_versions": {"type": "boolean"}}),
     tool_artifact_list),
    ("run_reach_sweep", "Sweep HN Who is hiring, GitHub hiring "
     "issues (keyless public API) and Reddit (manual deep-link "
     "under current terms; payload from your own approved OAuth "
     "client accepted). Multi-city roles collapse to one row "
     "listing cities. Saved for approval, never approved here.",
     _schema({"lanes": {"type": "array",
                        "items": {"type": "string"}},
              "payloads": {"type": "object"},
              "story_id": {"type": "integer"},
              "query": {"type": "string"},
              "subreddit": {"type": "string"}}),
     tool_run_reach_sweep),
    ("record_sweep_presence", "Closed-role detection: roles "
     "missing from two consecutive sweeps get closed_at with "
     "evidence and leave the board. Approval state unchanged. "
     "Seen again means reopened.",
     _schema({"seen_job_ids": {"type": "array",
                               "items": {"type": "integer"}},
              "source": {"type": "string"},
              "sweep_id": {"type": "string"}}),
     tool_record_sweep_presence),
    ("detect_closed_roles", "Positive-evidence closed-role check: "
     "an ATS record or apply page answering 404 or 410, or page "
     "wording that says closed or filled, sets closed_at with "
     "evidence. Timeouts, 403 walls and login pages are unknown "
     "and write nothing. Status is never rewritten and closed "
     "roles cannot be approved. Needs JAW_ATS_ALLOW_NETWORK=1; "
     "LinkedIn is never fetched. dry_run writes nothing.",
     _schema({"limit": {"type": "integer"},
              "job_ids": {"type": "array",
                          "items": {"type": "integer"}},
              "dry_run": {"type": "boolean"},
              "recheck_closed": {"type": "boolean"}}),
     tool_detect_closed_roles),
    ("profile_ingest", "Ingest proof claims from a GitHub profile, "
     "a portfolio site (SSRF guarded, same-host crawl), or the "
     "LinkedIn export zip the user supplies. Claims start "
     "unreviewed. LinkedIn is never scraped or applied on.",
     _schema({"kind": {"type": "string",
                       "enum": ["github", "portfolio",
                                "linkedin_zip"]},
              "username": {"type": "string"},
              "user": {"type": "object"},
              "repos": {"type": "array",
                        "items": {"type": "object"}},
              "url": {"type": "string"},
              "html": {"type": "string"},
              "content_base64": {"type": "string"},
              "reviewed": {"type": "boolean"}}, ["kind"]),
     tool_profile_ingest),
    ("onboarding_run", "Six-step onboarding wizard. Dry-run by "
     "default and saves nothing; replayable. A real run saves "
     "once, only when every step validates.",
     _schema({"answers": {"type": "object"},
              "dry_run": {"type": "boolean"}}),
     tool_onboarding_run),
    ("source_calibration", "Per-source quality calibration from "
     "outcomes: bounded at 5 points, labelled, zero until 5 "
     "scored outcomes per source.",
     _schema({"outcomes": {"type": "array",
                           "items": {"type": "object"}}}),
     tool_source_calibration),
    ("dashboard_kpis", "Phase 4 key numbers with reconciliation: "
     "status, ring and source splits that sum to the total, "
     "applied, responses, response rate, packets, evidence, "
     "alerts and follow-ups due. Read-only, rules only.",
     _schema(), tool_dashboard_kpis),
    ("activity_stream", "One merged activity stream, newest "
     "first, attributed per source and per agent: events, scan "
     "runs, immutable transitions and submission alerts. "
     "Read-only.",
     _schema({"limit": {"type": "integer"}}),
     tool_activity_stream),
    ("claims_graph", "Proof ledger graph view data: claim nodes "
     "with degree and reviewed state, edges, orphan count and an "
     "honest node cap. Read-only.",
     _schema({"cap": {"type": "integer"}}), tool_claims_graph),
    ("provider_routing_status", "Per-step provider routing "
     "against the allowlist (rules, local ollama). Rules-only by "
     "default, paid providers fall back to rules with the reason, "
     "and secrets are never rendered. Read-only.",
     _schema(), tool_provider_routing_status),
    ("delta_digest", "What changed since the previous KPI "
     "snapshot, in plain lines. First run is a baseline. "
     "record_snapshot=true stores the numeric snapshot the next "
     "delta compares against; otherwise read-only.",
     _schema({"record_snapshot": {"type": "boolean"}}),
     tool_delta_digest),
    ("followup_queue", "Follow-ups due, upcoming in 14 days, and "
     "applied roles missing a follow-up date with a suggested "
     "date (applied plus seven days). Read-only; nothing is "
     "written.",
     _schema(), tool_followup_queue),
    ("transition_log", "The immutable status transition log for "
     "jobs, packets and dispatch tasks. Filter by entity, "
     "entity_id or job_id. Read-only; rows can never be edited "
     "or deleted.",
     _schema({"entity": {"type": "string",
                         "enum": ["job", "packet", "dispatch"]},
              "entity_id": {"type": "integer"},
              "job_id": {"type": "integer"},
              "limit": {"type": "integer"}}),
     tool_transition_log),
    ("self_improve_report", "Daily self-improvement metrics: "
     "discovery yield, ring mix, filter decisions, submission "
     "blockers, checklist blocks, caps, discards, response signals, "
     "plus blocker triage ranked by frequency times impact. "
     "Read-only.",
     _schema({}), tool_self_improve_report),
    ("self_improve_run", "One daily self-improvement pass: metrics, "
     "blocker triage, ranked proposals, escalations for product "
     "decisions, and a one-line log. Safe fixes (config thresholds "
     "inside documented bounds, allow-listed parser rules) apply "
     "only with apply_fixes=true, each logged and reversible in "
     "the outcomes log. Never changes approval or safety rules.",
     _schema({"apply_fixes": {"type": "boolean"}}),
     tool_self_improve_run),
    ("self_improve_calibrate", "Weekly fit-threshold calibration "
     "from the user's own approve/skip labels. Bounded to a move "
     "of at most 5 points; reports insufficient_data plainly when "
     "labels are too few. Read-only suggestion.",
     _schema({}), tool_self_improve_calibrate),
    ("self_improve_audit", "Filter decision audit: false-filter "
     "labels (user approved under the bar), skip-in-fit signals, "
     "and filtered roles with unclear eligibility and no "
     "restriction evidence. Read-only.",
     _schema({}), tool_self_improve_audit),
    # User-only tools. Token + user_initiated required; see Context.
    ("set_automatic_applications", "USER-ONLY. Turn the automatic-"
     "applications toggle on or off and edit its preset parameters "
     "(fit_threshold, rings, allowed_eligibility, "
     "require_whitelist_match, whitelist, blacklist, "
     "salary_floor_amount/currency/period, allowed_countries, "
     "blocked_countries). No daily application cap or ceiling "
     "exists. Default OFF. Nobody enables it for the user; the "
     "per-site hourly pace, checklist, LinkedIn hunt-only, no "
     "duplicates and the CAPTCHA stop still apply when ON.",
     _schema({**_USER, "settings": {"type": "object"}},
             ["user_token", "user_initiated"]),
     tool_set_automatic_applications),
    ("approve_all_roles", "USER-ONLY. Approve every pending auto-queue "
     "role (rings 1-2 or user-promoted) that passes the fit bar, in ring "
     "order. Never blacklisted, never manual-browse.",
     _schema(_USER, ["user_token", "user_initiated"]),
     tool_approve_all_roles),
    ("approve_all_packets", "USER-ONLY. Approve every packet waiting on "
     "materials approval. Moves roles to ready-to-submit. Sends nothing.",
     _schema(_USER, ["user_token", "user_initiated"]),
     tool_approve_all_packets),
    ("set_job_status", "USER-ONLY. Record the user's decision on one "
     "role: approve, skip, or pending.",
     _schema({**_JOB_ID, **_USER,
              "decision": {"type": "string",
                           "enum": ["approve", "skip", "pending"]}},
             ["job_id", "decision", "user_token", "user_initiated"]),
     tool_set_job_status),
    ("decide_packet", "USER-ONLY. Materials decision: approved unlocks "
     "sending; rejected returns the role to the tailoring queue.",
     _schema({"packet_id": {"type": "integer"}, **_USER,
              "decision": {"type": "string",
                           "enum": ["approved", "rejected"]}},
             ["packet_id", "decision", "user_token", "user_initiated"]),
     tool_decide_packet),
    ("override_fit", "USER-ONLY. Move one filtered role to awaiting "
     "approval. Does not approve it.",
     _schema({**_JOB_ID, **_USER},
             ["job_id", "user_token", "user_initiated"]), tool_override_fit),
    ("promote_from_manual_browse", "USER-ONLY. Move one manual-browse "
     "role into the approval queue. Does not approve it.",
     _schema({**_JOB_ID, **_USER},
             ["job_id", "user_token", "user_initiated"]),
     tool_promote_from_manual_browse),
    ("update_packet", "USER-ONLY. Edit a packet. Editing an approved "
     "packet returns it to ready for re-approval.",
     _schema({"packet_id": {"type": "integer"}, **_USER,
              "tailored_resume": {"type": "string"},
              "cover_letter": {"type": "string"}},
             ["packet_id", "user_token", "user_initiated"]),
     tool_update_packet),
]

TOOL_HANDLERS = {name: handler for name, _, _, handler in TOOLS}


def tools_list():
    result = []
    for name, description, schema, _ in TOOLS:
        entry = {"name": name, "description": description,
                 "inputSchema": schema}
        if name in USER_ONLY_TOOLS:
            entry["annotations"] = {"userOnly": True}
        result.append(entry)
    return result


# --------------------------------------------------------------------------
# JSON-RPC 2.0 / MCP dispatch
# --------------------------------------------------------------------------

class McpServer:
    def __init__(self, ctx: Context):
        self.ctx = ctx

    def handle(self, message):
        """Handle one JSON-RPC message. Return response dict or None."""
        if isinstance(message, list):  # JSON-RPC batch
            responses = [r for r in (self.handle(m) for m in message)
                         if r is not None]
            return responses or None
        if not isinstance(message, dict):
            return self._error(None, -32600, "invalid request")
        method = message.get("method", "")
        msg_id = message.get("id")
        params = message.get("params") or {}
        if msg_id is None:  # notification
            return None
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": params.get("protocolVersion")
                    or DEFAULT_PROTOCOL,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME,
                                   "version": SERVER_VERSION},
                    "instructions": "Job-application workflow. The user "
                    "approves every role. User-only tools need the "
                    "user token. See AGENT-MANUAL.md.",
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": tools_list()}
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                return self._error(msg_id, -32601,
                                   f"method not found: {method}")
        except ToolError as exc:
            result = {"content": [{"type": "text", "text": str(exc)}],
                      "isError": True}
        except PermissionError as exc:
            self.ctx.log("approval_blocked", f"store refused: {exc}")
            result = {"content": [{"type": "text",
                                   "text": f"refused: {exc}"}],
                      "isError": True}
        except Exception as exc:  # plain error, no silent failure
            result = {"content": [{"type": "text",
                                   "text": f"error: {type(exc).__name__}: "
                                           f"{exc}"}],
                      "isError": True}
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _call_tool(self, params):
        name = params.get("name", "")
        # Accept ACTION-API.md spellings too (approveallroles etc.).
        name = ACTION_NAME_MAP.get(str(name).lower().replace("_", ""), name) \
            if name not in TOOL_HANDLERS else name
        handler = TOOL_HANDLERS.get(name)
        if handler is None:
            raise ToolError(f"unknown tool: {params.get('name')}")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            raise ToolError("tool arguments must be an object")
        output = handler(self.ctx, args)
        return {"content": [{"type": "text",
                             "text": json.dumps(output, default=str)}],
                "structuredContent": output, "isError": False}

    @staticmethod
    def _error(msg_id, code, message):
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message}}


# --------------------------------------------------------------------------
# Transports
# --------------------------------------------------------------------------

def serve_stdio(server: McpServer, instream=None, outstream=None):
    instream = instream or sys.stdin
    outstream = outstream or sys.stdout
    # MCP clients send UTF-8; stock Windows stdin decodes cp1252 and
    # mojibakes or crashes on non-ASCII JSON.
    for stream in (instream, outstream):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    for line in instream:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            response = McpServer._error(None, -32700, "parse error")
            outstream.write(json.dumps(response) + "\n")
            outstream.flush()
            continue
        response = server.handle(message)
        if response is not None:
            outstream.write(json.dumps(response, default=str) + "\n")
            outstream.flush()


def _content_length(headers, cap=10_000_000):
    """Clamped Content-Length: malformed/negative must not hang a thread."""
    try:
        return max(0, min(cap, int(headers.get("Content-Length") or 0)))
    except (TypeError, ValueError):
        return 0

def _http_origin_allowed(headers) -> bool:
    """Streamable HTTP guard against DNS rebinding (row 70).

    A browser page on another origin must not reach this local
    server. Requests with no Origin header are non-browser clients
    (the user's own agent) and pass. An Origin, when present, must
    be a loopback origin. The Host header must also name a
    loopback host, so a rebinding domain that resolves here still
    refuses.
    """
    host = (headers.get("Host") or "").strip().lower()
    hostname = urlparse("//" + host).hostname or "" if host else ""
    if hostname and hostname not in ("127.0.0.1", "localhost", "::1"):
        return False
    origin = (headers.get("Origin") or "").strip().lower()
    if not origin:
        return True
    origin_host = urlparse(origin).hostname or ""
    return origin_host in ("127.0.0.1", "localhost", "::1")


def make_http_handler(server: McpServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):  # keep stdout clean
            pass

        def _send_json(self, code, payload):
            body = json.dumps(payload, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/health", "/healthz"):
                self._send_json(200, {"status": "ok",
                                      "server": SERVER_NAME,
                                      "version": SERVER_VERSION})
            else:
                self._send_json(405, {"error": "POST JSON-RPC to /mcp"})

        def do_POST(self):
            if not _http_origin_allowed(self.headers):
                self._send_json(403, {"error": "origin or host not "
                                      "allowed; this MCP server is "
                                      "local only"})
                return
            if urlparse(self.path).path != "/mcp":
                self._send_json(404, {"error": "not found; use POST /mcp"})
                return
            length = _content_length(self.headers)
            raw = self.rfile.read(length) if length else b""
            try:
                message = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, McpServer._error(None, -32700,
                                                      "parse error"))
                return
            response = server.handle(message)
            if response is None:  # notification
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(200, response)

    return Handler


def serve_http(server: McpServer, host: str, port: int):
    httpd = ThreadingHTTPServer((host, port), make_http_handler(server))
    print(f"{SERVER_NAME} MCP server on http://{host}:{port}/mcp",
          file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def build_server(db_path=None, user_token=None) -> McpServer:
    store_cls = load_store_class()
    path = db_path or os.environ.get("JAW_DB_PATH") or str(
        Path(__file__).resolve().parent.parent / "jaw.db")
    token = user_token if user_token is not None else os.environ.get(
        "JAW_USER_TOKEN", "")
    return McpServer(Context(StoreAdapter(store_cls(path)), token))


HTTP_WARNING = (
    "WARNING: HTTP transport is on by explicit opt-in. It has no auth "
    "of its own: anyone who can reach the port can call tools. Keep "
    "it on 127.0.0.1, or put your own auth in front. Stdio is the "
    "default transport and needs no port.")


def choose_transport(argv, env):
    """One transport. Stdio by default; HTTP only on explicit opt-in
    (--http flag or JAW_TRANSPORT=http). A port alone never switches."""
    argv = list(argv or [])
    env = dict(env or {})
    host = env.get("JAW_HTTP_HOST", "127.0.0.1")
    if "--stdio" in argv:
        return {"transport": "stdio", "host": host, "port": None,
                "warning": ""}
    port = None
    explicit = False
    if "--http" in argv:
        idx = argv.index("--http")
        port = int(argv[idx + 1]) if idx + 1 < len(argv) else 8765
        explicit = True
    elif str(env.get("JAW_TRANSPORT", "")).lower() == "http":
        port = int(env.get("JAW_HTTP_PORT") or 8765)
        explicit = True
    if not explicit:
        warning = ""
        if env.get("JAW_HTTP_PORT"):
            warning = ("JAW_HTTP_PORT is set but ignored: stdio is the "
                       "default transport. Set JAW_TRANSPORT=http to "
                       "opt into HTTP explicitly.")
        return {"transport": "stdio", "host": host, "port": None,
                "warning": warning}
    if host not in ("127.0.0.1", "localhost", "::1") and \
            env.get("JAW_HTTP_ALLOW_REMOTE") != "1":
        return {"transport": "refused", "host": host, "port": port,
                "warning": HTTP_WARNING + f" Refusing non-local host "
                           f"{host} without JAW_HTTP_ALLOW_REMOTE=1."}
    return {"transport": "http", "host": host, "port": port,
            "warning": HTTP_WARNING}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    choice = choose_transport(argv, os.environ)
    if choice["warning"]:
        print(choice["warning"], file=sys.stderr)
    if choice["transport"] == "refused":
        return 2
    server = build_server()
    if choice["transport"] == "http":
        serve_http(server, choice["host"], choice["port"])
    else:
        serve_stdio(server)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
