"""Visa evidence checklist: locations and status only.

No document copies live in the workflow. Each item records where the
original sits and whether it is ready, so an offer does not start a
three-week document hunt.
"""

DOCUMENTS = [
    ("passport", "Passport, valid 6+ months"),
    ("degree", "Degree certificate"),
    ("transcript", "Transcript"),
    ("nysc", "NYSC certificate or exemption"),
    ("police_report", "Police character report"),
    ("bank_statements", "Bank statements, 6 months"),
    ("employment_letters", "Employment and reference letters"),
    ("cv", "Master CV, PDF and DOCX twins"),
]


def visa_checklist(statuses=None):
    statuses = statuses or {}
    items = []
    for key, label in DOCUMENTS:
        entry = statuses.get(key) or {}
        items.append({
            "document": key, "label": label,
            "status": entry.get("status") or "not_recorded",
            "location": entry.get("location") or "not recorded",
            "expires": entry.get("expires"),
        })
    return items


def visa_ready_count(statuses=None):
    items = visa_checklist(statuses)
    ready = sum(1 for i in items if i["status"] == "ready")
    return {"ready": ready, "total": len(items),
            "missing": [i["document"] for i in items
                        if i["status"] != "ready"]}
