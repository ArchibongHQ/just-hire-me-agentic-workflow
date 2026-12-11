#!/usr/bin/env python3
"""Seed a demo database with fictional data.

Used for screenshots and for trying the UI without real data.
Every company and person here is invented. Roles span more than one
field on purpose: the workflow is role- and location-agnostic.

Usage: JAW_DB_PATH=/tmp/demo.db python3 ui/seed_demo.py
Then:  JAW_DB_PATH=/tmp/demo.db JAW_USER_TOKEN=demo python3 ui/server.py
"""

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "state"))
from jaw_state import Store  # noqa: E402


def hours_ago(n):
    return (datetime.now(timezone.utc) - timedelta(hours=n)).isoformat()


def seed(store):
    store.seed_defaults()
    store.set_setting("profile", {
        "name": "Demo Candidate", "email": "demo@example.com",
        "target_titles": ["Registered Nurse", "Associate Product Manager"],
        "experience_bullets": [
            "Triage lead for a 40-bed acute-care unit",
            "Cut patient handover time from 40 minutes to 12"],
        "answer_bank": {
            "work authorisation": "Authorised in my home country.",
            "relocation": "Yes, willing to relocate.",
        }})
    store.set_setting("home_country", "Canada")
    store.set_setting("master_resume",
                      "Demo Candidate\nRegistered nurse, 6 years in "
                      "acute care. Triage lead for a 40-bed unit.\n"
                      "Skills: triage, patient assessment, IV therapy.")
    store.set_whitelist(["Registered Nurse", "Associate Product Manager"])
    store.set_blacklist(["gambling"])

    nurse = store.save_job({
        "company": "Example Health Network", "title": "Registered Nurse",
        "location": "Toronto, Canada", "work_mode": "On-site",
        "industry": "Healthcare", "role_family": "Nursing",
        "source": "Example board",
        "job_url": "https://example.com/jobs/nurse-1",
        "apply_url": "https://example.com/jobs/nurse-1/apply",
        "date_posted": hours_ago(3), "fit_score": 88,
        "fit_reason": "Acute-care experience matches the posting.",
        "eligibility": "home_country",
        "salary_min": 88000, "salary_max": 104000,
        "salary_currency": "CAD", "salary_period": "year",
        "whitelist_match": "Registered Nurse",
        "status": "pending", "workflow_stage": "awaiting_approval",
        "salary_answer": 95000, "salary_answer_currency": "CAD",
        "salary_answer_source": "Benchmark: Canada / Mid (example)"})
    pm = store.save_job({
        "company": "Acme Example Ltd", "title": "Associate Product Manager",
        "location": "Remote, worldwide", "work_mode": "Remote",
        "industry": "Software", "role_family": "Product",
        "source": "Example ATS",
        "job_url": "https://example.com/jobs/apm-1",
        "apply_url": "https://example.com/jobs/apm-1/apply",
        "date_posted": hours_ago(5), "fit_score": 81,
        "eligibility": "worldwide", "yc_badge": True,
        "salary_min": 110000, "salary_max": 150000,
        "salary_currency": "USD", "salary_period": "year",
        "whitelist_match": "Associate Product Manager",
        "status": "pending", "workflow_stage": "awaiting_approval"})
    store.save_job({
        "company": "Northwind Example Ltd", "title": "Sales Executive",
        "location": "Remote, EMEA", "work_mode": "Remote",
        "industry": "Retail", "role_family": "Sales",
        "source": "Example feed",
        "job_url": "https://example.com/jobs/sales-1",
        "apply_url": "https://example.com/jobs/sales-1/apply",
        "date_posted": hours_ago(50), "fit_score": 64,
        "salary_min": 70000, "salary_max": 90000,
        "salary_currency": "EUR", "salary_period": "year",
        "eligibility": "region",
        "status": "pending", "workflow_stage": "awaiting_approval"})
    store.save_job({
        "company": "Globex Example Ltd", "title": "Operations Manager",
        "location": "Hybrid, Berlin", "work_mode": "Hybrid",
        "industry": "Logistics", "role_family": "Operations",
        "source": "Example board",
        "job_url": "https://example.com/jobs/ops-1",
        "date_posted": hours_ago(24 * 12), "fit_score": 72,
        "eligibility": "unclear",
        "status": "pending", "workflow_stage": "manual_browse"})

    approved = store.save_job({
        "company": "Example Health Network", "title": "Senior Nurse",
        "location": "Toronto, Canada", "work_mode": "On-site",
        "role_family": "Nursing", "source": "Example board",
        "job_url": "https://example.com/jobs/nurse-2",
        "apply_url": "https://example.com/jobs/nurse-2/apply",
        "date_posted": hours_ago(30), "fit_score": 90,
        "eligibility": "home_country",
        "status": "pending", "workflow_stage": "awaiting_approval"})
    store.set_job_status(approved, "approved", decided_by="user")
    store.update_job(approved, workflow_stage="ready_to_submit",
                     salary_answer=112000, salary_answer_currency="CAD",
                     salary_answer_source="Posting range, closest to target")
    packet = store.save_packet({
        "job_id": approved, "status": "ready", "ats_score": 86,
        "tailored_resume": "Demo Candidate\nRegistered nurse, 6 years "
                           "in acute care. Triage lead for a 40-bed "
                           "unit. Patient assessment and IV therapy "
                           "in a high-acuity ward.\nSkills: triage, "
                           "patient assessment, IV therapy.",
        "cover_letter": "I have spent six years in acute care and "
                        "lead triage for a 40-bed unit. Your posting "
                        "asks for high-acuity assessment. That is the "
                        "work I do every shift.",
        "keywords_matched": ["triage", "patient assessment", "IV therapy"],
        "keywords_missing": ["dialysis"],
        "diff_additions": ["high-acuity ward"],
        "diff_rewordings": [], "diff_removed": [],
        "requirement_evidence_map": {
            "Acute-care experience": "Evidence found: 6 years in acute care",
            "Triage": "Evidence found: triage lead, 40-bed unit",
            "Dialysis": "Not found — not claimed"}})
    store.save_checklist_result(packet, [
        {"item": "User approved the role", "passed": True, "detail": ""},
        {"item": "Removed from master: nothing", "passed": True,
         "detail": "1 addition, 0 removals"},
        {"item": "External apply page only", "passed": True, "detail": ""},
        {"item": "Salary answer from benchmark or posting range",
         "passed": True, "detail": "CAD 112,000 from posting range"}])
    store.set_setting("exec_cards", [
        {"name": "Example Nurse Manager", "title": "Nurse Manager",
         "company": "Example Health Network",
         "role_kind": "hiring_manager", "ownership_confidence": 0.85,
         "ownership_reasons": ["same function as the role (nursing)",
                               "manager level: likeliest direct "
                               "hiring manager"],
         "email": "nurse.manager@example.com", "email_verified": True,
         "do_not_contact": False, "outreach_allowed": True,
         "provider": "demo", "tier": "stored_board"},
        {"name": "Example VP Nursing", "title": "VP of Nursing",
         "company": "Example Health Network",
         "role_kind": "vp_clevel", "ownership_confidence": 0.7,
         "ownership_reasons": ["VP/C-level: budget owner for the team"],
         "email": None, "email_verified": False,
         "do_not_contact": True, "outreach_allowed": False,
         "provider": "demo", "tier": "stored_board"},
    ])
    store.set_setting("outreach_drafts", [{
        "subject": "Your 1 December 2026 post: Triage",
        "body": "Hi Example,\n\nOn 1 December 2026, you wrote: "
                "\"Triage fails when handovers skip the basics.\"\n\n"
                "That point matches work I have done:\n"
                "- Triage lead for a 40-bed acute-care unit.\n\n"
                "Source: https://example.com/triage-post\n\n"
                "Thanks,\nDemo Candidate",
        "person_name": "Example Nurse Manager",
        "company": "Example Health Network",
        "role_title": "Registered Nurse", "status": "draft",
        "evidence": {"quote": "Triage fails when handovers skip "
                              "the basics.",
                     "date": "2026-12-01",
                     "url": "https://example.com/triage-post",
                     "kind": "blog", "provider": "demo",
                     "tier": "stored_board"},
        "checklist": [
            {"item": "quote_verified", "passed": True},
            {"item": "do_not_contact_clear", "passed": True},
            {"item": "email_verified", "passed": True},
            {"item": "drafts_only", "passed": True},
            {"item": "budget_zero_paid", "passed": True}],
    }])
    store.add_referral({
        "job_id": nurse, "person_name": "Example Nurse Manager",
        "company": "Example Health Network", "role": "Nurse Manager",
        "status": "draft",
        "draft_message": "Hello, I am applying for the Registered Nurse "
                         "role. I have six years in acute care. Would "
                         "you be open to a 15-minute chat this week?"})
    return {"nurse": int(nurse), "pm": int(pm), "approved": int(approved),
            "packet": packet}


if __name__ == "__main__":
    db = Store(os.environ.get("JAW_DB_PATH") or None)
    print("Seeded demo data:", seed(db), "into", db.path)
