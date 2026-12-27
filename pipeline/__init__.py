"""Submission, follow-up, and tracker pipeline (Batch D).

Stdlib only. Agent-neutral: any coding agent or plain script can
import this package. Standing rules enforced in code: the user
approval gate (automation never approves silently; the automatic-
applications toggle ships OFF and only the user's preset opt-in
approves, with parameter-match proof in the audit log), needs-
handoff roles discarded not parked, LinkedIn
hunt-only, and the default-deny 16-item pre-submission checklist.

The existing Playwright runner is untouched; ``guards`` and
``receipts`` are additive helpers a runner may call.
"""

from .audit import ATTEMPT_OUTCOMES, ATTEMPTS_TABLE_SQL, Attempt, AuditTrail
from .consent import (
    CHECKLIST_ITEMS, AutoApplyConsent, AutonomyLevel,
    checklist_verdict, evaluate_auto_apply, generate_user_token,
    hash_token, is_linkedin_url, verify_token,
)
from .email_apply import (
    EmailDraft, EmailSendRefused, SmtpConfig, build_email_draft,
    send_email_draft,
)
from .export_notion import (
    notion_property_schema, notion_ready_export, write_notion_export,
)
from .followup import due_followups, schedule_followups, thank_you_draft
from .guards import (
    Deadline, GuardRefused, assert_dom_ready, assert_safe_click,
    assert_safe_url, dom_ready, is_dangerous_click, ssrf_refusal_reason,
)
from .inbox import apply_approved_proposals, propose_status_updates
from .interview import evaluate_take_home, generate_interview_pack
from .locking import FileUserLock, LockUnavailable, user_serialization_lock
from .metrics import funnel_metrics, weekly_review
from .preflight import is_sensitive_question, preflight_form, verify_confirmation
from .receipts import capture_receipt, receipt_path, validate_receipt_file
from .retry import MAX_RETRIES, decide_retry
from .checklist_checks import (
    anti_sameness, apply_route, banned_phrases_precise,
    cover_letter_structure,
    clean_legacy_packet, contact_match, master_headings, resume_format_check,
    classify_knockout_entry, knockout_verdict,
    cv_fact_check, resume_removed, self_heal_plan,
    writing_check,
)
from .throughput import (
    BATCH_SIZE, CADENCE_MINUTES, MAX_WORKERS, SCHEDULER_DEFAULTS,
    ClaimRegistry, PassCursor, queue_metrics, run_pass,
)
from .dispatch import (
    SITE_CAP_PER_HOUR, concurrency_cap, plan_dispatch,
    simulate_approvals, site_of,
)
from .queue_triage import (
    HOST_CAP_PER_HOUR, heal_candidates, triage_queues,
    waiting_candidates,
)
from .handoff_discard import (
    HANDOFF_OUTCOMES, DiscardedRoleError, apply_handoff_outcome,
    assert_not_discarded, digest_lines as handoff_digest_lines,
    discard_for_handoff, in_active_queue, is_discarded,
    is_handoff_outcome, sitting_totals,
)
from .employer_limits import (
    SETTING_KEY as EMPLOYER_LIMITS_SETTING_KEY,
    EmployerLimit, EmployerLimitDecision,
    evaluate as evaluate_employer_limits,
    normalise_employer, parse_limits as parse_employer_limits,
)
from .auto_apply import (
    AutomaticApplications, build_audit_record,
    default_settings as automatic_applications_defaults,
    evaluate_automatic_application,
)
from .tiers import TIER_TABLE, build_handoff_packet, classify_submission
from .yc_exception import (
    LABEL as YC_NO_DATE_EXCEPTION_LABEL,
    exception_for as yc_no_date_exception_for,
    is_duplicate_of as yc_duplicate_of,
    preferred_titles as yc_preferred_titles,
    recorded_exception as yc_recorded_exception,
)
from .greenhouse_allowlist import (
    GREENHOUSE_HOSTS, greenhouse_verdict, looks_like_greenhouse,
)
from .notion_publish import (
    NotionNotConfigured, metadata_record as notion_metadata_record,
    publish as notion_publish_metadata,
)
from .notifications import (
    NOTIFICATION_CHANNELS, NOTIFICATION_DEFAULTS, NOTIFICATION_STATUSES,
    build_notification_payload, confirmation_summary,
    format_submission_alert, format_submitted_time, in_quiet_hours,
    quiet_hours_defer_until, send_webhook, tracker_deep_link,
    validate_notification_settings,
)
from .telegram_channel import (
    TelegramChannel, TelegramError, channel_from_env,
)
from .tracker import (
    COVER_LETTER_MODES, DISPLAY_STATUS, DISPLAY_STATUS_VALUES,
    RESUME_FORM_VALUES, RESUME_UPLOAD_VALUES, STATUS_VOCABULARY,
    TRACKER_FIELDS, build_display_row, can_transition,
    display_status_for, expand_tracker_row, is_valid_status,
    normalise_status, suggest_next_action, validate_tracker_row,
)

__version__ = "0.1.0"

__all__ = [
    "ATTEMPT_OUTCOMES", "ATTEMPTS_TABLE_SQL", "Attempt", "AuditTrail",
    "CHECKLIST_ITEMS", "AutoApplyConsent", "AutonomyLevel",
    "checklist_verdict", "evaluate_auto_apply", "generate_user_token",
    "hash_token", "is_linkedin_url", "verify_token",
    "EmailDraft", "EmailSendRefused", "SmtpConfig", "build_email_draft",
    "send_email_draft",
    "notion_property_schema", "notion_ready_export", "write_notion_export",
    "due_followups", "schedule_followups", "thank_you_draft",
    "Deadline", "GuardRefused", "assert_dom_ready", "assert_safe_click",
    "assert_safe_url", "dom_ready", "is_dangerous_click",
    "ssrf_refusal_reason",
    "apply_approved_proposals", "propose_status_updates",
    "evaluate_take_home", "generate_interview_pack",
    "FileUserLock", "LockUnavailable", "user_serialization_lock",
    "funnel_metrics", "weekly_review",
    "is_sensitive_question", "preflight_form", "verify_confirmation",
    "capture_receipt", "receipt_path", "validate_receipt_file",
    "MAX_RETRIES", "decide_retry",
    "TIER_TABLE", "build_handoff_packet", "classify_submission",
    "YC_NO_DATE_EXCEPTION_LABEL", "yc_no_date_exception_for",
    "yc_duplicate_of", "yc_preferred_titles", "yc_recorded_exception",
    "GREENHOUSE_HOSTS", "greenhouse_verdict", "looks_like_greenhouse",
    "NotionNotConfigured", "notion_metadata_record",
    "notion_publish_metadata",
    "NOTIFICATION_CHANNELS", "NOTIFICATION_DEFAULTS",
    "NOTIFICATION_STATUSES", "build_notification_payload",
    "confirmation_summary", "format_submission_alert",
    "format_submitted_time", "in_quiet_hours",
    "quiet_hours_defer_until", "send_webhook", "tracker_deep_link",
    "validate_notification_settings",
    "TelegramChannel", "TelegramError", "channel_from_env",
    "HOST_CAP_PER_HOUR", "heal_candidates", "triage_queues",
    "waiting_candidates",
    "HANDOFF_OUTCOMES", "DiscardedRoleError", "apply_handoff_outcome",
    "assert_not_discarded", "handoff_digest_lines",
    "discard_for_handoff", "in_active_queue", "is_discarded",
    "is_handoff_outcome", "sitting_totals",
    "EMPLOYER_LIMITS_SETTING_KEY", "EmployerLimit",
    "EmployerLimitDecision", "evaluate_employer_limits",
    "normalise_employer", "parse_employer_limits",
    "AutomaticApplications", "build_audit_record",
    "automatic_applications_defaults",
    "evaluate_automatic_application",
    "STATUS_VOCABULARY", "TRACKER_FIELDS", "can_transition",
    "COVER_LETTER_MODES", "DISPLAY_STATUS", "DISPLAY_STATUS_VALUES",
    "RESUME_FORM_VALUES", "RESUME_UPLOAD_VALUES", "build_display_row",
    "display_status_for",
    "expand_tracker_row", "is_valid_status", "normalise_status",
    "suggest_next_action", "validate_tracker_row",
    "BATCH_SIZE", "CADENCE_MINUTES", "MAX_WORKERS",
    "SCHEDULER_DEFAULTS", "ClaimRegistry", "PassCursor",
    "queue_metrics", "run_pass",
    "SITE_CAP_PER_HOUR", "concurrency_cap", "plan_dispatch",
    "simulate_approvals", "site_of",
    "anti_sameness", "apply_route", "banned_phrases_precise",
    "cover_letter_structure",
    "clean_legacy_packet", "contact_match", "master_headings",
    "cv_fact_check", "resume_format_check", "resume_removed",
    "self_heal_plan", "writing_check",
    "classify_knockout_entry", "knockout_verdict",
]
