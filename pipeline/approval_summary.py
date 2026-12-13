"""Six-line approval summary above the full 16-item checklist.

What changed, what is missing, salary number and source, eligibility
tag, knockout questions, checklist state. Hard fails are never folded
into a count: each failed item gets its own HARD FAIL line, so the
summary grows rather than hiding a failure. The checklist itself is
unchanged.
"""


def approval_summary(packet, job, checklist):
    packet = packet or {}
    job = job or {}
    matched = ", ".join(map(str, packet.get("keywords_matched") or []))
    removed = packet.get("diff_removed") or []
    changed = (f"Changed: keywords added ({matched or 'none'}); "
               + ("removed from master: nothing." if not removed
                  else f"REMOVED from master: {', '.join(map(str, removed))}"))
    missing = ", ".join(map(str, packet.get("keywords_missing") or []))
    missing_line = (f"Missing, not claimed: {missing}." if missing
                    else "Missing, not claimed: nothing recorded.")
    salary = job.get("salary_answer")
    salary_line = (
        f"Salary answer: {salary} {job.get('salary_answer_currency') or ''}"
        f" (source: {job.get('salary_answer_source') or 'not recorded'})."
        if salary is not None else
        "Salary answer: not recorded.")
    eligibility = job.get("eligibility_tag") or "not recorded"
    knockout = packet.get("knockout_answers") or []
    if knockout:
        knockout_line = "Knockout: " + "; ".join(
            f"{k.get('question')} {k.get('answer')}" for k in knockout)
    else:
        knockout_line = "Knockout: none recorded."
    lines = [changed, missing_line, salary_line,
             f"Eligibility: {eligibility}.", knockout_line]
    if not checklist:
        lines.append("Checklist: not run yet, not recorded.")
        return lines
    fails = [i for i in checklist.get("items") or []
             if not i.get("passed")]
    lines.append(
        f"Checklist: {checklist.get('passed_count')}/"
        f"{checklist.get('item_count')} passed"
        + ("." if not fails else f", {len(fails)} hard fail(s) below."))
    for fail in fails:
        lines.append(f"HARD FAIL: {fail.get('item')}: "
                     f"{fail.get('detail') or 'no detail recorded'}")
    return lines
