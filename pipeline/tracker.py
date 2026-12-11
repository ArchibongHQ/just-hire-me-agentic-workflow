"""Tracker fields, status vocabulary, display rows, next actions.

Pure helpers only. The state store, the board UI, the MCP server, and
the exports read the same field names so the columns never drift. The
column set matches a detailed human tracker (position, company,
industry, role, location, dates, connections, cover letter, resume
upload and variant, resume form, salary range, notes, status pill,
latest word, contact, SHADE) plus the workflow extras (priority, flag,
fit, ring, ATS score, eligibility, source, follow-up).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

# name, type, description. Types: text | number | date | url | bool |
# select | list. ``core`` fields already exist in typical job rows;
# the rest are the expansion.
TRACKER_FIELDS = (
    {"name": "id", "type": "number", "core": True,
     "description": "Stable tracker id."},
    {"name": "company", "type": "text", "core": True,
     "description": "Employer name as posted."},
    {"name": "title", "type": "text", "core": True,
     "description": "Role title as posted."},
    {"name": "status", "type": "select", "core": True,
     "description": "Pipeline status from STATUS_VOCABULARY."},
    {"name": "industry", "type": "text", "core": False,
     "description": "Employer industry, when known."},
    {"name": "role_family", "type": "text", "core": False,
     "description": "Normalised role family for grouping."},
    {"name": "ghost_risk", "type": "select", "core": False,
     "description": "Ghost-job risk: low | medium | high | unknown."},
    {"name": "priority", "type": "select", "core": False,
     "description": "User priority: high | normal | low."},
    {"name": "flag", "type": "text", "core": False,
     "description": "Free-form user flag, e.g. 'referral pending'."},
    {"name": "next_action", "type": "text", "core": False,
     "description": "The single next step, in plain words."},
    {"name": "next_action_date", "type": "date", "core": False,
     "description": "When the next action is due."},
    {"name": "connections", "type": "list", "core": False,
     "description": "Known contacts at the company (names/URLs the "
                    "user recorded)."},
    {"name": "referral_status", "type": "select", "core": False,
     "description": "none | identified | asked | agreed | submitted."},
    {"name": "salary_normalised_amount", "type": "number", "core": False,
     "description": "Salary normalised to the stated period."},
    {"name": "salary_normalised_currency", "type": "text", "core": False,
     "description": "ISO currency of the normalised salary."},
    {"name": "salary_normalised_period", "type": "select", "core": False,
     "description": "hour | month | year."},
    {"name": "application_form", "type": "select", "core": False,
     "description": "How applying works: external_form | email | "
                    "handoff | internal_only. Internal-only on LinkedIn "
                    "means hunt-only: record and stop."},
    {"name": "source", "type": "text", "core": True,
     "description": "Where the role was found."},
    {"name": "job_url", "type": "url", "core": True,
     "description": "Posting URL."},
    {"name": "apply_url", "type": "url", "core": True,
     "description": "External apply URL."},
    {"name": "fit_score", "type": "number", "core": True,
     "description": "Fit score 0-100."},
    {"name": "applied_at", "type": "date", "core": True,
     "description": "Date the application was submitted."},
    {"name": "responded_at", "type": "date", "core": False,
     "description": "Date of first employer response."},
    {"name": "followups_sent", "type": "list", "core": False,
     "description": "Heartbeat stages already sent by the user."},
    {"name": "notes", "type": "text", "core": True,
     "description": "User notes."},
    {"name": "location", "type": "text", "core": True,
     "description": "Role location as posted."},
    {"name": "work_mode", "type": "text", "core": False,
     "description": "Remote, hybrid, or on-site, when known."},
    {"name": "date_posted", "type": "date", "core": True,
     "description": "Date the posting went live, when known."},
    {"name": "cover_letter", "type": "select", "core": False,
     "description": "Cover letter: yes | no | website | no option | "
                    "unknown."},
    {"name": "cover_letter_mode", "type": "select", "core": False,
     "description": "Stored form of cover_letter; same values."},
    {"name": "resume_variant", "type": "text", "core": False,
     "description": "Resume sent: light, simple, extended, or the "
                    "tailored packet version with its ATS label."},
    {"name": "resume_upload", "type": "select", "core": False,
     "description": "Resume file uploaded: yes | no | unknown."},
    {"name": "resume_form_filled", "type": "select", "core": False,
     "description": "Resume form filled in: yes | no | Indeed | "
                    "unknown."},
    {"name": "salary_range", "type": "text", "core": False,
     "description": "Salary range for display: stated text first, "
                    "benchmark only when labelled as benchmark."},
    {"name": "display_status", "type": "select", "core": False,
     "description": "Short status pill: rejection | sent | phone "
                    "call | pending | interview | offer."},
    {"name": "latest_word", "type": "text", "core": False,
     "description": "Latest word from the employer, in plain words."},
    {"name": "latest_word_date", "type": "date", "core": False,
     "description": "Date of the latest word."},
    {"name": "contact_name", "type": "text", "core": False,
     "description": "Contact 1: the named person at the company."},
    {"name": "contact_email", "type": "text", "core": False,
     "description": "Contact 1 email. Verified or user-entered only, "
                    "never guessed; blank when neither."},
    {"name": "shade", "type": "text", "core": False,
     "description": "SHADE: the real story behind the outcome, "
                    "written and edited by the user."},
    {"name": "ring", "type": "select", "core": True,
     "description": "Freshness ring: ring1 | ring2 | ring3 | unknown "
                    "| stale."},
    {"name": "eligibility", "type": "text", "core": False,
     "description": "Country eligibility tag, or unknown."},
    {"name": "ats_score", "type": "number", "core": False,
     "description": "Packet ATS keyword score, when scored."},
    {"name": "follow_up_date", "type": "date", "core": False,
     "description": "Next follow-up date."},
    {"name": "application_method", "type": "text", "core": False,
     "description": "How the application was sent, when recorded."},
)
TRACKER_FIELD_NAMES = tuple(f["name"] for f in TRACKER_FIELDS)

STATUS_VOCABULARY = (
    "discovered", "filtered", "pending_review", "approved", "tailoring",
    "packet_ready", "awaiting_approval", "queued", "submitting",
    "blocked_needs_user", "applied", "awaiting_response", "responded",
    "screening", "interview", "take_home", "final_interview", "offer",
    "accepted", "rejected", "withdrawn", "ghosted_presumed_closed",
    "skipped", "discarded",
)
TERMINAL_STATUSES = {"accepted", "rejected", "withdrawn", "skipped",
                     "filtered", "discarded"}
# Legacy state-store statuses mapped onto the vocabulary.
LEGACY_STATUS_MAP = {"pending": "pending_review", "approved": "approved",
                     "skipped": "skipped", "filtered": "filtered",
                     "applied": "applied", "discarded": "discarded",
                     "needs_handoff": "discarded"}


# Select values for the human-detail columns. Stored values are these
# exact strings; the board shows them as written.
COVER_LETTER_MODES = ("yes", "no", "website", "no option", "unknown")
RESUME_UPLOAD_VALUES = ("yes", "no", "unknown")
RESUME_FORM_VALUES = ("yes", "no", "Indeed", "unknown")
PRIORITY_VALUES = ("high", "normal", "low")
# Suggested resume variants. Free text stays allowed so a tailored
# packet version label fits too.
RESUME_VARIANTS = ("light", "simple", "extended")

# Short status pills for the tracker table. Every pipeline status and
# every board stage maps to one pill; closed rows keep an honest word
# instead of pretending to be pending.
DISPLAY_STATUS = {
    "discovered": "pending",
    "pending": "pending",
    "pending_review": "pending",
    "manual_browse": "pending",
    "awaiting_approval": "pending",
    "approved": "pending",
    "tailoring": "pending",
    "packet_ready": "pending",
    "ready_to_submit": "pending",
    "queued": "pending",
    "submitting": "pending",
    "blocked": "pending",
    "discarded": "discarded",
    "needs_handoff": "discarded",
    "blocked_needs_user": "pending",
    "failed": "pending",
    "applied": "sent",
    "awaiting_response": "sent",
    "responded": "sent",
    "screening": "phone call",
    "phone_call": "phone call",
    "interview": "interview",
    "take_home": "interview",
    "assessment": "interview",
    "final": "interview",
    "final_interview": "interview",
    "offer": "offer",
    "accepted": "offer",
    "rejected": "rejection",
    "rejection": "rejection",
    "withdrawn": "withdrawn",
    "skipped": "skipped",
    "filtered": "filtered",
    "ghosted_presumed_closed": "presumed closed",
    "sent": "sent",
    "phone call": "phone call",
}
DISPLAY_STATUS_VALUES = ("rejection", "sent", "phone call", "pending",
                         "interview", "offer", "withdrawn", "skipped",
                         "filtered", "presumed closed", "discarded")


def display_status_for(status, workflow_stage=None) -> str:
    """Map a pipeline status or board stage to its tracker pill."""
    for value in (workflow_stage, status):
        key = str(value or "").strip().casefold()
        if key in DISPLAY_STATUS:
            return DISPLAY_STATUS[key]
        normalised = normalise_status(key)
        if normalised in DISPLAY_STATUS:
            return DISPLAY_STATUS[normalised]
    return "pending"


def _clean(value):
    text = str(value).strip() if value is not None else ""
    return text or None


def _names_from(value):
    """Names from a list, a separated string, or person dicts."""
    names = []
    if value is None:
        return names
    if isinstance(value, str):
        parts = [part.strip() for part in value.replace(",", ";").split(";")]
        return [part for part in parts if part]
    for entry in value or []:
        if isinstance(entry, dict):
            name = _clean(entry.get("person_name") or entry.get("name"))
        else:
            name = _clean(entry)
        if name:
            names.append(name)
    return names


def _money(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return f"{number:,.0f}" if number == int(number) else f"{number:,.2f}"


def _salary_range(job, benchmark=None):
    stated = _clean(job.get("salary_range")) or _clean(job.get("salary_text"))
    if stated:
        return stated
    low, high = _money(job.get("salary_min")), _money(job.get("salary_max"))
    currency = _clean(job.get("salary_currency")) or ""
    period = _clean(job.get("salary_period"))
    suffix = f" / {period}" if period else ""
    if low and high and low != high:
        return f"{currency} {low} to {high}{suffix}".strip()
    if low or high:
        return f"{currency} {low or high}{suffix}".strip()
    amount = _money(job.get("salary_normalised_amount"))
    if amount:
        cur = _clean(job.get("salary_normalised_currency")) or ""
        per = _clean(job.get("salary_normalised_period"))
        return f"{cur} {amount}" + (f" / {per}" if per else "")
    if benchmark:
        if isinstance(benchmark, dict):
            floor = _money(benchmark.get("floor"))
            target = _money(benchmark.get("target"))
            stretch = _money(benchmark.get("stretch"))
            cur = _clean(benchmark.get("currency")) or ""
            per = _clean(benchmark.get("period"))
            label = _clean(benchmark.get("label")) or "Benchmark"
            bits = [bit for bit in (floor, target, stretch) if bit]
            if bits:
                text = f"{label}: {cur} " + " to ".join(
                    (bits[0], bits[-1]) if len(bits) > 1 else bits)
                return text.strip() + (f" / {per}" if per else "")
        else:
            return f"Benchmark: {benchmark}"
    answer = _money(job.get("salary_answer"))
    if answer:
        cur = _clean(job.get("salary_answer_currency")) or ""
        source = _clean(job.get("salary_answer_source")) or ""
        label = "Benchmark" if "benchmark" in source.casefold() \
            else "Salary answer"
        return f"{label}: {cur} {answer}".strip()
    return "unknown"


def _cover_letter_mode(job, packet):
    explicit = _clean(job.get("cover_letter_mode")) \
        or _clean(job.get("cover_letter"))
    if explicit and explicit.casefold() in COVER_LETTER_MODES:
        return explicit.casefold()
    if packet is not None:
        mode = _clean(packet.get("cover_letter_mode"))
        if mode and mode.casefold() in COVER_LETTER_MODES:
            return mode.casefold()
        if _clean(packet.get("cover_letter") or packet.get("cover")):
            method = str(job.get("application_method") or "").casefold()
            if any(word in method for word in
                   ("website", "form", "ats", "indeed", "portal")):
                return "website"
            return "yes"
        return "no"
    if job.get("cover_letter_no_option") \
            or job.get("no_cover_letter_option"):
        return "no option"
    return "unknown"


def _resume_variant(job, packet):
    explicit = _clean(job.get("resume_variant"))
    if explicit:
        return explicit
    if packet is not None:
        variant = _clean(packet.get("resume_variant")
                         or packet.get("variant")
                         or packet.get("resume_label"))
        if variant:
            return variant
        if _clean(packet.get("tailored_resume") or packet.get("resume")):
            version = packet.get("packet_version") or packet.get("version") \
                or packet.get("id")
            label = f"tailored packet v{version}" if version \
                else "tailored packet"
            ats = packet.get("ats_score")
            if ats is not None:
                try:
                    label += f" (ATS {float(ats):g})"
                except (TypeError, ValueError):
                    pass
            return label
    return "unknown"


def _sent(job, status):
    return bool(job.get("applied_at")) or status in (
        "applied", "awaiting_response", "responded", "screening",
        "interview", "take_home", "final_interview", "offer",
        "accepted", "rejected")


def _resume_upload(job, status):
    explicit = _clean(job.get("resume_upload"))
    if explicit and explicit.casefold() in RESUME_UPLOAD_VALUES:
        return explicit.casefold()
    if isinstance(job.get("resume_uploaded"), bool):
        return "yes" if job["resume_uploaded"] else "no"
    if not _sent(job, status):
        return "unknown"
    method = str(job.get("application_method") or "").casefold()
    if any(word in method for word in
           ("email", "upload", "external", "ats", "website", "portal")):
        return "yes"
    if "indeed" in method or method == "form":
        return "no"
    return "unknown"


def _resume_form(job, status):
    explicit = _clean(job.get("resume_form_filled"))
    if explicit:
        for value in RESUME_FORM_VALUES:
            if explicit.casefold() == value.casefold():
                return value
    if isinstance(job.get("resume_form_filled"), bool):
        return "yes" if job["resume_form_filled"] else "no"
    if isinstance(job.get("form_filled"), bool):
        return "yes" if job["form_filled"] else "no"
    if not _sent(job, status):
        return "unknown"
    method = str(job.get("application_method") or "").casefold()
    if "indeed" in method:
        return "Indeed"
    if any(word in method for word in
           ("form", "external", "ats", "website", "portal")):
        return "yes"
    if "email" in method:
        return "no"
    return "unknown"


_LATEST_WORD_BY_STATUS = {
    "rejected": "Rejection received",
    "screening": "Screening call",
    "interview": "Interview invite",
    "take_home": "Take-home task",
    "final_interview": "Final interview invite",
    "offer": "Offer received",
    "accepted": "Offer accepted",
    "responded": "Employer responded",
    "ghosted_presumed_closed": "Presumed closed, no reply",
}


def build_display_row(job, packet=None, referrals=None, exec_contacts=None,
                      benchmark=None, response=None) -> dict:
    """One detailed tracker row from a job plus its packet and people.

    Nothing is invented: a missing industry, role family, or location
    reads "unknown", an unknown cover letter or resume step reads
    "unknown", and a contact email appears only when it is verified or
    the user entered it. SHADE passes through as the user wrote it.
    Approval stays with the user and LinkedIn stays hunt-only; this
    helper only describes a row, it never acts on one.
    """
    job = dict(job or {})
    row = expand_tracker_row(job)
    stage = _clean(job.get("workflow_stage"))
    status = normalise_status(stage if stage in STATUS_VOCABULARY
                              else job.get("status"))
    if status:
        row["status"] = status
    row["display_status"] = display_status_for(job.get("status"), stage)
    row["industry"] = _clean(job.get("industry")) or "unknown"
    row["role_family"] = _clean(job.get("role_family")) or "unknown"
    row["location"] = _clean(job.get("location")) or "unknown"
    row["work_mode"] = _clean(job.get("work_mode"))
    row["date_posted"] = _clean(job.get("date_posted")
                                or job.get("posted_at"))
    row["applied_at"] = _clean(job.get("applied_at"))
    row["eligibility"] = _clean(job.get("eligibility")) or "unknown"
    row["ring"] = _clean(job.get("ring")) or "unknown"
    row["follow_up_date"] = _clean(job.get("follow_up_date")
                                   or job.get("next_action_date"))
    row["priority"] = _clean(job.get("priority")) or "normal"
    row["flag"] = _clean(job.get("flag")) or ""
    row["notes"] = _clean(job.get("notes")) or ""
    row["shade"] = job.get("shade") or ""
    row["application_method"] = _clean(job.get("application_method"))

    connections = []
    for source in (job.get("connections"), referrals, exec_contacts):
        for name in _names_from(source):
            if name not in connections:
                connections.append(name)
    row["connections"] = connections

    cover = _cover_letter_mode(job, packet)
    row["cover_letter"] = cover
    row["cover_letter_mode"] = cover
    row["resume_variant"] = _resume_variant(job, packet)
    row["resume_upload"] = _resume_upload(job, status)
    row["resume_form_filled"] = _resume_form(job, status)
    row["salary_range"] = _salary_range(job, benchmark)
    if row.get("ats_score") is None and packet is not None:
        row["ats_score"] = packet.get("ats_score")

    response = dict(response or {})
    latest = _clean(job.get("latest_word")) \
        or _clean(response.get("latest_word") or response.get("word")
                  or response.get("subject") or response.get("snippet"))
    latest_date = _clean(job.get("latest_word_date")) \
        or _clean(response.get("latest_word_date")
                  or response.get("date") or response.get("responded_at")) \
        or _clean(job.get("responded_at"))
    if not latest and status in _LATEST_WORD_BY_STATUS \
            and (latest_date or status == "ghosted_presumed_closed"):
        latest = _LATEST_WORD_BY_STATUS[status]
    if not latest and _clean(job.get("confirmation_text")):
        latest = "Application confirmed"
        latest_date = latest_date or row["applied_at"]
    row["latest_word"] = latest or ""
    row["latest_word_date"] = latest_date

    contact_name = _clean(job.get("contact_name"))
    contact_email = _clean(job.get("contact_email"))
    people = [p for p in (list(referrals or []) + list(exec_contacts or []))
              if isinstance(p, dict)]
    if not contact_name and people:
        contact_name = _clean(people[0].get("person_name")
                              or people[0].get("name"))
    if not contact_email:
        for person in people:
            email = _clean(person.get("contact_email")
                           or person.get("email"))
            verified = bool(person.get("email_verified")
                            or person.get("contact_email_verified")
                            or person.get("user_entered"))
            if email and verified:
                contact_email = email
                if not _clean(job.get("contact_name")):
                    contact_name = _clean(person.get("person_name")
                                          or person.get("name")) \
                        or contact_name
                break
    row["contact_name"] = contact_name or ""
    row["contact_email"] = contact_email or ""
    return row


_TRANSITIONS = {
    "discovered": {"filtered", "pending_review", "skipped"},
    "pending_review": {"approved", "skipped", "filtered"},
    "approved": {"tailoring", "packet_ready", "withdrawn"},
    "tailoring": {"packet_ready", "blocked_needs_user", "withdrawn"},
    "packet_ready": {"awaiting_approval", "queued", "withdrawn"},
    "awaiting_approval": {"queued", "packet_ready", "withdrawn"},
    "queued": {"submitting", "blocked_needs_user", "withdrawn",
               "discarded"},
    "submitting": {"applied", "blocked_needs_user", "queued",
                   "discarded"},
    "blocked_needs_user": {"queued", "applied", "withdrawn", "skipped",
                           "discarded"},
    "applied": {"awaiting_response", "responded", "screening",
                "interview", "rejected", "ghosted_presumed_closed",
                "withdrawn"},
    "awaiting_response": {"responded", "screening", "interview",
                          "rejected", "ghosted_presumed_closed",
                          "withdrawn"},
    "responded": {"screening", "interview", "rejected", "withdrawn"},
    "screening": {"interview", "take_home", "rejected", "withdrawn"},
    "interview": {"take_home", "final_interview", "offer", "rejected",
                  "withdrawn"},
    "take_home": {"final_interview", "interview", "offer", "rejected",
                  "withdrawn"},
    "final_interview": {"offer", "rejected", "withdrawn"},
    "offer": {"accepted", "rejected", "withdrawn"},
    "ghosted_presumed_closed": {"responded", "interview", "rejected",
                                "withdrawn"},
}


def normalise_status(status) -> str:
    value = str(status or "").strip().casefold()
    return LEGACY_STATUS_MAP.get(value, value)


def is_valid_status(status) -> bool:
    return normalise_status(status) in STATUS_VOCABULARY


def can_transition(current, proposed) -> bool:
    current, proposed = normalise_status(current), normalise_status(proposed)
    if current == proposed:
        return True
    if current in TERMINAL_STATUSES:
        return False
    return proposed in _TRANSITIONS.get(current, set())


def expand_tracker_row(row: dict) -> dict:
    """Return a row with every tracker field present (None default),
    status normalised, unknown extra keys preserved."""
    expanded = {name: None for name in TRACKER_FIELD_NAMES}
    expanded.update(row or {})
    if expanded.get("status") is not None:
        expanded["status"] = normalise_status(expanded["status"])
    if expanded.get("connections") is None:
        expanded["connections"] = []
    if expanded.get("followups_sent") is None:
        expanded["followups_sent"] = []
    if expanded.get("cover_letter") is None:
        expanded["cover_letter"] = expanded.get("cover_letter_mode")
    if expanded.get("cover_letter_mode") is None:
        expanded["cover_letter_mode"] = expanded.get("cover_letter")
    if expanded.get("display_status") is None and expanded.get("status"):
        expanded["display_status"] = display_status_for(
            expanded["status"], expanded.get("workflow_stage"))
    return expanded


def validate_tracker_row(row: dict) -> list[str]:
    problems = []
    if row.get("status") is not None and not is_valid_status(row["status"]):
        problems.append(f"unknown status: {row['status']!r}")
    if row.get("ghost_risk") not in (None, "low", "medium", "high",
                                     "unknown"):
        problems.append(f"unknown ghost_risk: {row['ghost_risk']!r}")
    if row.get("priority") not in (None, "high", "normal", "low"):
        problems.append(f"unknown priority: {row['priority']!r}")
    for field, values in (("cover_letter", COVER_LETTER_MODES),
                          ("cover_letter_mode", COVER_LETTER_MODES),
                          ("resume_upload", RESUME_UPLOAD_VALUES),
                          ("resume_form_filled", RESUME_FORM_VALUES),
                          ("display_status", DISPLAY_STATUS_VALUES),
                          ("referral_status",
                           ("none", "identified", "asked", "agreed",
                            "submitted"))):
        value = row.get(field)
        if value is not None and value != "" and value not in values:
            problems.append(f"unknown {field}: {value!r}")
    email = row.get("contact_email")
    if email and ("@" not in str(email) or " " in str(email)
                  or "." not in str(email).split("@")[-1]):
        problems.append(f"contact_email does not look like an email: "
                        f"{email!r}")
    for field in ("date_posted", "latest_word_date", "follow_up_date"):
        value = row.get(field)
        if value and _to_date(value) is None:
            problems.append(f"{field} is not a date: {value!r}")
    fit = row.get("fit_score")
    if fit is not None and not 0 <= float(fit) <= 100:
        problems.append("fit_score outside 0-100")
    return problems


def _to_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def suggest_next_action(row: dict, today=None) -> dict:
    """One plain next action with a due date and the reason for it."""
    today_d = _to_date(today) or date.today()
    status = normalise_status(row.get("status"))
    applied = _to_date(row.get("applied_at"))

    def result(action, due, reason, requires_user=True):
        return {"next_action": action,
                "next_action_date": due.isoformat() if due else None,
                "reason": reason, "requires_user": requires_user}

    if row.get("next_action") and _to_date(row.get("next_action_date")) \
            and _to_date(row["next_action_date"]) <= today_d:
        return result(str(row["next_action"]),
                      _to_date(row["next_action_date"]),
                      "user-set next action is due")
    table = {
        "discovered": ("Review fit and approve or skip", today_d),
        "pending_review": ("Approve or skip this role", today_d),
        "approved": ("Tailor the packet", today_d),
        "tailoring": ("Finish the packet and run the checklist", today_d),
        "packet_ready": ("Review and approve the packet", today_d),
        "awaiting_approval": ("Approve the packet to queue the send",
                              today_d),
        "queued": ("Submit the approved application", today_d),
        "submitting": ("Check the submission outcome", today_d),
        "blocked_needs_user": ("Resolve the blocker named on the card",
                               today_d),
        "responded": ("Reply to the employer", today_d),
        "screening": ("Prepare for the screening call", today_d),
        "interview": ("Prepare the interview pack; send thank-you after",
                      today_d),
        "take_home": ("Review take-home guardrails before starting",
                      today_d),
        "final_interview": ("Prepare for the final interview", today_d),
        "offer": ("Review the offer terms before deciding", today_d),
        "ghosted_presumed_closed": ("Confirm closure or revive", today_d),
    }
    if status in ("applied", "awaiting_response") and applied:
        for days, label in ((7, "Send the day-7 follow-up draft"),
                            (14, "Send the day-14 follow-up draft"),
                            (21, "Decide: final nudge or presumed closed")):
            due = applied + timedelta(days=days)
            stage = {7: "day7_nudge", 14: "day14_nudge",
                     21: "day21_close_proposal"}[days]
            if stage not in (row.get("followups_sent") or []):
                return result(label, due,
                              f"heartbeat day {days} after applying")
        return result("No follow-up left; confirm closure", today_d,
                      "heartbeat complete")
    if status in table:
        action, due = table[status]
        return result(action, due, f"status is {status}")
    if status in TERMINAL_STATUSES:
        return result("None - closed", None, f"status is {status}",
                      requires_user=False)
    return result("Review this row", today_d, "status needs a human look")
