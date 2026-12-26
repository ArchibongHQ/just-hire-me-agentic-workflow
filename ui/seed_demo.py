#!/usr/bin/env python3
"""Seed a demo database with fictional data.

Used for screenshots and for trying the UI without real data.
Every company and person here is invented. Roles span more than one
field on purpose: the workflow is role- and location-agnostic.

Usage: JAW_DB_PATH=/tmp/demo.db python3 ui/seed_demo.py
Then:  JAW_DB_PATH=/tmp/demo.db JAW_USER_TOKEN=demo python3 ui/server.py
"""

import hashlib
import io
import os
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "state"))
from jaw_state import Store  # noqa: E402


def hours_ago(n):
    return (datetime.now(timezone.utc) - timedelta(hours=n)).isoformat()


def _demo_master_docx():
    """Fictional styled DOCX master for the demo board."""
    document = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Title"/></w:pPr><w:r>'
        '<w:t>Demo Candidate</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>demo@example.com | Toronto, Canada</w:t>'
        '</w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Experience</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>Registered nurse, 6 years in acute care. '
        'Triage lead for a 40-bed unit.</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Areas of Expertise</w:t></w:r></w:p>'
        '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>triage, patient '
        'assessment, IV therapy</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r>'
        '<w:t>Education</w:t></w:r></w:p>'
        '<w:p><w:r><w:t>BSc Nursing, Example University.</w:t>'
        '</w:r></w:p>'
        '<w:sectPr/></w:body></w:document>')
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/'
        'wordprocessingml/2006/main">'
        '<w:style w:styleId="Title"><w:name w:val="Title"/></w:style>'
        '<w:style w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '</w:style></w:styles>')
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", document)
        archive.writestr("word/styles.xml", styles)
        archive.writestr("docProps/app.xml",
                         "<Properties><Pages>2</Pages></Properties>")
    return buffer.getvalue()


def _demo_master_pdf():
    """Fictional 2-page PDF master twin for the demo board."""
    return (b"%PDF-1.4\n1 0 obj<</Type /Catalog>>endobj\n"
            b"2 0 obj<</Type /Page>>endobj\n"
            b"3 0 obj<</Type /Page>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF\n"
            + b"% demo padding " * 400)


def _seed_master_files(store):
    docx = _demo_master_docx()
    pdf = _demo_master_pdf()
    headings = ["Experience", "Areas of Expertise", "Education"]
    store.set_master_file(
        {"format": "docx", "filename": "Demo-Candidate-Resume.docx",
         "sha256": hashlib.sha256(docx).hexdigest(),
         "page_count": 2, "headings": headings}, docx)
    store.set_master_file(
        {"format": "pdf", "filename": "Demo-Candidate-Resume.pdf",
         "sha256": hashlib.sha256(pdf).hexdigest(),
         "page_count": 2, "headings": headings}, pdf)
    return docx, headings


def seed(store):
    store.seed_defaults()
    store.set_setting("profile", {
        "name": "Demo Candidate", "email": "demo@example.com",
        "preferred_title": "Registered Nurse",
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
    master_docx, master_headings = _seed_master_files(store)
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
        "company": "Example YC Health Ltd",
        "title": "Senior Registered Nurse",
        "location": "Remote, worldwide", "work_mode": "Remote",
        "industry": "Healthcare", "role_family": "Nursing",
        "source": "YC Work at a Startup",
        "job_url": "https://example.com/jobs/yc-nurse-1",
        "apply_url": "https://example.com/jobs/yc-nurse-1/apply",
        "fit_score": 86,
        "fit_reason": "Acute-care experience matches the posting.",
        "eligibility": "worldwide", "yc_badge": True,
        "whitelist_match": "Registered Nurse",
        "status": "pending", "workflow_stage": "awaiting_approval",
        "ring": "unknown",
        "yc_no_date_exception": {
            "applied": True, "label": "YC no-date exception",
            "source": "YC Work at a Startup",
            "title": "Senior Registered Nurse",
            "preferred_title": "Registered Nurse",
            "posting_date": None, "ring": "unknown",
            "duplicate_guard": "company+title+location and URL",
            "detail": "Demo exception evidence on fictional data."}})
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
            "Dialysis": "Not found, not claimed"}})
    store.save_checklist_result(packet, [
        {"item": "User approved the role", "passed": True, "detail": ""},
        {"item": "Removed from master: nothing", "passed": True,
         "detail": "1 addition, 0 removals"},
        {"item": "External apply page only", "passed": True, "detail": ""},
        {"item": "Salary answer from benchmark or posting range",
         "passed": True, "detail": "CAD 112,000 from posting range"}])
    store.save_packet_file(packet, approved, {
        "filename": "Demo-Candidate-Senior-Nurse-Resume.docx",
        "format": "docx", "source": "docx_master_tailored",
        "master_format": "docx",
        "master_sha256": hashlib.sha256(master_docx).hexdigest(),
        "page_count": 2, "headings": master_headings,
        "proof": {"method": "docx_words_only_tailoring",
                  "removed_from_master": "nothing",
                  "styles_xml_byte_identical": True},
        "flags": []}, master_docx)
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
    # Applied role with complete submission evidence, so the Tracker
    # screenshot shows the audit trail under the row.
    applied = store.save_job({
        "company": "Example Care Group", "title": "Charge Nurse",
        "location": "Toronto, Canada", "work_mode": "On-site",
        "industry": "Healthcare", "role_family": "Nursing",
        "source": "Example ATS",
        "job_url": "https://example.com/jobs/nurse-3",
        "apply_url": "https://example.com/jobs/nurse-3/apply",
        "date_posted": hours_ago(72), "fit_score": 92,
        "eligibility": "home_country",
        "salary_min": 98000, "salary_max": 118000,
        "salary_currency": "CAD", "salary_period": "year",
        "status": "pending", "workflow_stage": "awaiting_approval",
        "connections": "Example Nurse Manager (referral lane)",
        "cover_letter_mode": "yes", "resume_upload": "yes",
        "resume_variant": "tailored packet v1 (ATS label: example)",
        "resume_form": "yes",
        "shade": "Example only: a contact said the unit hires "
                 "internally first.",
        "latest_word": "Application received email",
        "contact_name": "Example Recruiter",
        "contact_email": "recruiter@example.com"})
    store.set_job_status(applied, "approved", decided_by="user")
    applied_packet = store.save_packet({
        "job_id": applied, "status": "ready", "ats_score": 89,
        "tailored_resume": "Demo Candidate\nRegistered nurse, 6 years "
                           "in acute care. Charge nurse duties on a "
                           "40-bed unit.\nSkills: triage, patient "
                           "assessment, IV therapy.",
        "cover_letter": "Dear Hiring Manager,\n\nI am applying for "
                        "the Charge Nurse role. I lead triage for a "
                        "40-bed acute-care unit and cut handover time "
                        "from 40 minutes to 12.\n\nThank you for "
                        "considering my application. I would welcome "
                        "an interview.\n\nSincerely,\nDemo Candidate\n"
                        "Resume enclosed.",
        "keywords_matched": ["triage", "charge nurse"],
        "keywords_missing": [], "diff_additions": ["charge nurse"],
        "diff_rewordings": [], "diff_removed": []})
    store.save_packet_file(applied_packet, applied, {
        "filename": "Demo-Candidate-Charge-Nurse-Resume.docx",
        "format": "docx", "source": "docx_master_tailored",
        "master_format": "docx",
        "master_sha256": hashlib.sha256(master_docx).hexdigest(),
        "page_count": 2, "headings": master_headings,
        "proof": {"method": "docx_words_only_tailoring",
                  "removed_from_master": "nothing",
                  "styles_xml_byte_identical": True},
        "flags": []}, master_docx)
    store.record_submission(applied, {
        "packet_id": applied_packet,
        "cv_as_sent": "Demo Candidate\nRegistered nurse, 6 years in "
                      "acute care. Charge nurse duties on a 40-bed "
                      "unit.\nSkills: triage, patient assessment, "
                      "IV therapy.",
        "cover_letter_as_sent": "Dear Hiring Manager,\n\nI am "
                                "applying for the Charge Nurse role. "
                                "I lead triage for a 40-bed acute-care "
                                "unit.\n\nSincerely,\nDemo Candidate\n"
                                "Resume enclosed.",
        "cover_letter_mode": "yes",
        "screening_qa": [
            {"question": "Are you authorised to work in Canada?",
             "answer": "Yes"},
            {"question": "Years of acute-care experience?",
             "answer": "6"}],
        "salary_answer": {"value": 108000, "currency": "CAD",
                          "source": "Posting range, closest to target"},
        "apply_route": "external ATS form",
        "apply_url": "https://example.com/jobs/nurse-3/apply",
        "submitted_at": hours_ago(2),
        "confirmation_receipt": "Thank you. Your application has "
                                "been received.",
        "attempt_chain": [{"attempt": 1, "outcome": "submitted",
                           "at": hours_ago(2)}],
        "source": "demo seed"})
    # One agent per approved application: dispatch records for the
    # ready role (running) and a queued example with a wait reason.
    store.create_dispatch(approved, packet_id=packet)
    store.update_dispatch(approved, "running",
                          wait_reason="agent submitting now")
    queued_job = store.save_job({
        "company": "Acme Example Ltd", "title": "Product Manager",
        "location": "Remote, worldwide", "work_mode": "Remote",
        "industry": "Software", "role_family": "Product",
        "source": "Example ATS",
        "job_url": "https://example.com/jobs/pm-2",
        "apply_url": "https://example.com/jobs/pm-2/apply",
        "date_posted": hours_ago(20), "fit_score": 84,
        "eligibility": "worldwide",
        "status": "pending", "workflow_stage": "awaiting_approval"})
    store.set_job_status(queued_job, "approved", decided_by="user")
    store.update_job(queued_job, workflow_stage="ready_to_submit")
    store.create_dispatch(queued_job)
    store.update_dispatch(
        queued_job, "queued",
        wait_reason="per-site cap: 5 starts per hour on example.com")
    # Proof ledger demo claims: fictional, one source, reviewed
    # and unreviewed apart so the Profile tab shows both states.
    if hasattr(store, "upsert_profile_source"):
        source, _created = store.upsert_profile_source(
            kind="manual", label="Demo CV notes", filename=None,
            content_hash="demo-ledger-seed-v1",
            location="Toronto, Canada", location_status="detected",
            metadata={"demo": True})
        for kind, text, section, reviewed in (
                ("experience",
                 "Triage lead for a 40-bed acute-care unit",
                 "Clinical Experience", True),
                ("achievement",
                 "Cut patient handover time from 40 minutes to 12",
                 "Clinical Experience", True),
                ("certification",
                 "Registered Nurse licence, renewed 2025",
                 "Qualifications", True),
                ("skill", "Patient assessment", "Skills", False),
                ("skill", "IV therapy", "Skills", False)):
            store.upsert_claim(source["id"], kind=kind, text=text,
                               section=section, reviewed=reviewed)
    # Artifact suite demo rows for the approved packet: outreach
    # drafts ready, PDF kinds still missing because the demo
    # packet file is DOCX, so the Artifacts tab shows the
    # interlock naming the tailored resume PDF as next blocker.
    if hasattr(store, "save_artifact"):
        demo_coverage = {"matched": ["triage", "patient assessment"],
                         "missing": ["dialysis"], "injected": [],
                         "target_count": 3, "coverage_percent": 67}
        for kind, text, draft_only in (
                ("cold_email",
                 "Subject: Senior Nurse at Example Health Network\n\n"
                 "Hello,\n\nI lead triage for a 40-bed acute-care "
                 "unit and cut handover time from 40 minutes to 12. "
                 "My tailored resume is ready to share.\n\n"
                 "Demo Candidate", False),
                ("linkedin_note",
                 "Draft only. Copy and send this yourself; it is "
                 "never sent in LinkedIn.\n\nHello, I saw the "
                 "Senior Nurse role. I lead triage for a 40-bed "
                 "acute-care unit. I would value a short chat.\n\n"
                 "Demo Candidate", True),
                ("founder_three_liner",
                 "I am applying for Senior Nurse at Example Health "
                 "Network. I lead triage for a 40-bed unit.\n"
                 "I cut handover time from 40 minutes to 12.\n"
                 "Happy to share my resume and evidence map.",
                 False)):
            store.save_artifact({
                "job_id": approved, "packet_id": packet,
                "kind": kind, "status": "ready",
                "content_text": text, "format": "txt",
                "model_or_rules": "rules_only_no_model_v1",
                "input_claim_ids": [1, 2],
                "coverage": demo_coverage,
                "writing": {"humanizer_plus_unslop": "ran",
                            "voice_sample_used": True},
                "draft_only": draft_only})
    store.set_master_cover_letter(
        "Dear Hiring Manager,\n\nI lead triage for a 40-bed unit. "
        "Clear handovers cut our missed-dose rate, and I train new "
        "nurses on the same routine.\n\nSincerely,\nDemo Candidate",
        filename="Demo-Candidate-Cover-Letter.docx")
    import sys as _sys
    _sys.path.insert(0, "pipeline")
    from form_guide import DEFAULT_FORM_FILLING_GUIDE
    store.set_form_filling_guide(DEFAULT_FORM_FILLING_GUIDE)
    store.set_voice_sample(
        "I write short sentences. I say what happened, then what it "
        "changed. Numbers first, adjectives last.\n\n"
        "On the ward, a clear handover saves the next shift. I keep "
        "that habit in every note I write.")
    return {"nurse": int(nurse), "pm": int(pm), "approved": int(approved),
            "packet": packet, "applied": int(applied)}


if __name__ == "__main__":
    db = Store(os.environ.get("JAW_DB_PATH") or None)
    print("Seeded demo data:", seed(db), "into", db.path)
