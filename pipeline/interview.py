"""Interview pack generator and take-home guardrails.

The pack is built only from facts supplied by the caller. Missing
facts are marked "Not provided", never invented. Take-home assessment
requests are scored against plain guardrails and returned as a
recommendation for the user; nothing is accepted automatically.
"""

from __future__ import annotations

NOT_PROVIDED = "Not provided"

def _writing_pass(text, kind="prose", master=None):
    """Mandatory humanizer plus unslop pass. U+2014 count ends at zero."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master)



def generate_interview_pack(job: dict, *, evidence=None, requirements=None,
                            logistics=None, sources=None,
                            prepared_at=None) -> dict:
    """Return {"pack": dict, "markdown": str} for one interview."""
    job = job or {}
    evidence = list(evidence or [])
    requirements = list(requirements or job.get("requirements") or [])
    logistics = dict(logistics or {})
    title = job.get("title") or NOT_PROVIDED
    company = job.get("company") or NOT_PROVIDED

    requirement_rows = []
    for requirement in requirements:
        if isinstance(requirement, dict):
            name = requirement.get("requirement") or requirement.get("name")
            proof = requirement.get("evidence") or NOT_PROVIDED
        else:
            name, proof = str(requirement), NOT_PROVIDED
        requirement_rows.append({"requirement": name, "evidence": proof})

    questions = [f"Tell us about your experience with {row['requirement']}."
                 for row in requirement_rows]
    questions += [
        "Walk us through a hard problem you solved end to end.",
        "What would you do in your first 30 days in this role?",
        "Where do you want to grow next, and why here?",
    ]
    pack = {
        "title": title, "company": company,
        "job_url": job.get("job_url") or job.get("apply_url"),
        "requirement_evidence": requirement_rows,
        "evidence_stories": evidence,
        "likely_questions": questions,
        "questions_to_ask": [
            "What does success look like in the first six months?",
            "How is the team structured, and who would I work with daily?",
            "What is the hardest problem the team is working on now?",
            "What are the next steps and the timeline from here?",
        ],
        "sources": list(sources or []),
        "prepared_at": prepared_at or NOT_PROVIDED,
        "logistics": {
            "when": logistics.get("when") or NOT_PROVIDED,
            "where": logistics.get("where") or NOT_PROVIDED,
            "interviewers": logistics.get("interviewers") or NOT_PROVIDED,
            "format": logistics.get("format") or NOT_PROVIDED,
        },
    }
    lines = [f"# Interview pack: {title} at {company}", "",
             "## Logistics"]
    lines += [f"- {k}: {v}" for k, v in pack["logistics"].items()]
    lines += ["", "## Requirement evidence"]
    if requirement_rows:
        lines += [f"- {r['requirement']}: {r['evidence']}"
                  for r in requirement_rows]
    else:
        lines.append(f"- {NOT_PROVIDED}")
    lines += ["", "## Your evidence stories (use real numbers)"]
    lines += [f"- {story}" for story in evidence] or [f"- {NOT_PROVIDED}"]
    lines += ["", "## Likely questions"]
    lines += [f"- {q}" for q in questions]
    lines += ["", "## Questions to ask them"]
    lines += [f"- {q}" for q in pack["questions_to_ask"]]
    lines += ["", "## Sources"]
    if sources:
        lines += [f"- {src.get('label') or 'Source'}: "
                  f"{src.get('url') or NOT_PROVIDED} "
                  f"(checked {src.get('date') or NOT_PROVIDED})"
                  for src in sources]
    else:
        lines.append(f"- {NOT_PROVIDED}")
    lines += [f"Prepared: {prepared_at or NOT_PROVIDED}"]
    lines += ["", "After the interview, send a thank-you note the same "
                  "day (draft first, you approve the send)."]
    markdown = _writing_pass("\n".join(lines) + "\n",
                             kind="prose")["text"]
    return {"pack": pack, "markdown": markdown}


def evaluate_take_home(request: dict) -> dict:
    """Guardrails for a take-home assessment request.

    Request keys: estimated_hours, deadline_hours, unpaid (bool),
    production_work (bool: real product/commercial work),
    ip_assignment (bool), feedback_promised (bool),
    scope_defined (bool). Returns flags plus a recommendation the
    user decides on; ``auto_accept`` is always False.
    """
    request = request or {}
    flags: list[dict] = []

    def flag(code, severity, detail):
        flags.append({"code": code, "severity": severity,
                      "detail": detail})

    hours = request.get("estimated_hours")
    if hours is None:
        flag("hours_unknown", "caution",
             "No time estimate given; ask before starting.")
    elif float(hours) > 8:
        flag("excessive_hours", "high",
             f"Estimated {float(hours):g} hours of unpaid work.")
    elif float(hours) > 4:
        flag("long_assessment", "caution",
             f"Estimated {float(hours):g} hours; confirm scope is "
             "worth it for this stage.")
    deadline = request.get("deadline_hours")
    if deadline is not None and float(deadline) < 48:
        flag("tight_deadline", "caution",
             f"Deadline in {float(deadline):g} hours.")
    if request.get("production_work"):
        flag("production_work", "high",
             "Asks for real product/commercial work, not an exercise.")
    if request.get("ip_assignment"):
        flag("ip_assignment", "high",
             "Asks you to assign IP in the submission.")
    if request.get("scope_defined") is False:
        flag("undefined_scope", "caution",
             "Scope and success criteria are not defined.")
    if request.get("feedback_promised") is False:
        flag("no_feedback", "caution",
             "No feedback promised whatever the outcome.")
    if request.get("unpaid") and hours is not None and float(hours) > 4:
        flag("unpaid_long", "caution",
             "Long and unpaid; consider asking for a paid trial instead.")

    if any(f["severity"] == "high" for f in flags):
        recommendation = "clarify_or_decline"
    elif flags:
        recommendation = "clarify_then_decide"
    else:
        recommendation = "reasonable_to_proceed"
    return {
        "flags": flags,
        "recommendation": recommendation,
        "auto_accept": False,
        "requires_user_decision": True,
        "clarifying_questions": [
            "What is the expected time budget?",
            "How will the submission be evaluated, and by whom?",
            "Will I receive feedback either way?",
            "Who owns the work I submit?",
        ] if flags else [],
    }
