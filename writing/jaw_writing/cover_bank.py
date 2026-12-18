"""Cover letter template bank, version 1.

Research basis: 20 reputable sources (Harvard, MIT, Yale, Indeed
updated 9 Nov 2026, LinkedIn News May and June 2026, SHRM, HBR,
US DOL, Oxford, Stanford, Princeton, UK National Careers Service,
Columbia, Cambridge, Prospects, Glassdoor, Purdue OWL, Penn,
Duke Sanford and NACE).

Consensus coded here: one page ceiling, 250 to 350 words, tailor
to role, company and why them, pass the swap test, prove 2 to 3
job description requirements with results, do not repeat the
resume, name the recipient where known, use true job keywords,
close short, match the resume format, proofread, check the
employer AI policy, and keep a human voice.

Templates are patterns, never fill-in prose. The master cover
design, tone and facts win. The mandatory humanizer plus unslop
pass runs after drafting. Agents browse this bank before
drafting, record the selected template ids and bank version on
the packet, and may not silently swap them. The checklist hard
fails a packet with no recorded id, an unknown id, or a stale
bank version.
"""
from __future__ import annotations

import re

COVER_BANK_VERSION = 1
COVER_BANK_SOURCES = (
    "Harvard", "MIT", "Yale", "Indeed updated 9 Nov 2026",
    "LinkedIn News May and June 2026", "SHRM", "HBR", "US DOL",
    "Oxford", "Stanford", "Princeton", "UK National Careers Service",
    "Columbia", "Cambridge", "Prospects", "Glassdoor", "Purdue OWL",
    "Penn", "Duke Sanford", "NACE",
)

BANNED_STOCK_PHRASES = (
    "I am writing to express my interest", "I was excited to see",
    "perfect fit", "proven track record", "team player",
    "fast-paced environment", "think outside the box",
    "results-driven professional", "to whom it may concern",
)

_DEFAULT_SLOTS = (
    "named recipient where known", "role, company and why them",
    "2 to 3 requirements with proof",
    "fit without repeating the resume", "short close",
)


def _template(tid, name, tone, taste, word_cap, when_to_use,
              opening, proof, close, slots=_DEFAULT_SLOTS):
    return {
        "id": tid, "name": name, "tone": tone, "taste": taste,
        "structure_slots": list(slots), "word_cap": word_cap,
        "when_to_use": when_to_use, "opening_pattern": opening,
        "proof_pattern": proof, "close_pattern": close,
        "banned_stock_phrases": list(BANNED_STOCK_PHRASES),
    }


COVER_TEMPLATE_BANK = (
    _template("core-us", "Core US", "Direct, warm, confident",
              "Plain American business English, claim first", 320,
              "Default private sector role with no stronger signal",
              "Name the role, company and one concrete reason this employer",
              "Two or three requirements, each with a result and number",
              "Thanks, interest, one invite to talk"),
    _template("uk-formal", "UK formal", "Measured, courteous, precise",
              "British spelling where the master allows, no sales push", 320,
              "UK employer, university, charity or formal institution",
              "Role and company first, then the service or mission link",
              "Evidence against the person specification, in order",
              "Quiet thanks and availability for interview"),
    _template("short-email", "Short email", "Brief, human, useful",
              "Two or three short paragraphs, no padding", 250,
              "Email application or a posting asking for a short note",
              "Role, company and strongest proof in two sentences",
              "One compact proof paragraph with two results",
              "One line thanks and contact"),
    _template("bullet-executive", "Bullet executive",
              "Senior, calm, decisive",
              "Scope, money, people and outcomes, no task list", 320,
              "Director, VP, head of product or executive scope",
              "The business problem and the scope already carried",
              "Three proof lines: scope, result, decision",
              "Board level close, short and specific",
              slots=("named recipient where known", "business problem",
                     "three proof lines", "leadership fit", "short close")),
    _template("government", "Government", "Formal, exact, public minded",
              "Criteria language, no hype, every claim checkable", 350,
              "Government, agency, public service or regulated public body",
              "Role, body and public purpose",
              "Each essential criterion with dated evidence",
              "Formal thanks, no pressure"),
    _template("career-change", "Career change", "Honest, grounded, forward",
              "Transfer proof, never apology or inflated equivalence", 320,
              "Function or sector change where the bridge needs naming",
              "The bridge in one sentence, with the employer reason",
              "Transferable results mapped to the new requirements",
              "Name the first useful contribution"),
    _template("speculative", "Speculative",
              "Curious, specific, low pressure",
              "A real observation, a small ask, no fake vacancy", 280,
              "No advertised role, or a referral led approach",
              "One observed company need and who suggested contact",
              "Two proofs that match that need",
              "Ask for a short conversation, easy to decline"),
    _template("product-leadership", "Product leadership",
              "Clear, commercial, user led",
              "Customers, trade-offs, metrics and team decisions", 320,
              "Senior, lead, group or principal product role",
              "The product problem in the posting and why this company",
              "Discovery, delivery and measured outcome proof",
              "Invite to discuss the first product questions"),
    _template("ai-product", "AI product", "Precise, practical, no magic",
              "Users, data, evaluation, risk and shipped value", 320,
              "AI, machine learning, data or automation product role",
              "The user job the AI must do at this company",
              "Shipped AI proof with evaluation, guardrails and results",
              "Short close on safe, useful delivery"),
    _template("fintech-product", "Fintech product",
              "Trust first, commercial, exact",
              "Money movement, risk, regulation and customer trust", 320,
              "Payments, banking, lending, insurance or finance product",
              "The customer money problem and why this firm",
              "Volume, conversion, risk or repayment proof with numbers",
              "Close on trust and measured growth"),
)


def cover_template_by_id(template_id):
    for template in COVER_TEMPLATE_BANK:
        if template["id"] == template_id:
            return template
    return None


def select_cover_templates(job):
    """Deterministic selection before drafting. One primary
    template, plus core-us as the structure check when the primary
    is a specialist."""
    job = job or {}
    title = str(job.get("title") or "")
    company = str(job.get("company") or "")
    text = " ".join(str(job.get(k) or "") for k in (
        "title", "company", "location", "job_description",
        "jobDescription", "description", "snippet")).lower()
    title_low = title.lower()
    if re.search(r"apply by email|email your|short cover|brief cover", text):
        tid = "short-email"
    elif re.search(r"government|ministry|civil service|public sector|"
                   r"federal agency|state agency", text):
        tid = "government"
    elif re.search(r"speculative|expression of interest|"
                   r"no current vacancy", text):
        tid = "speculative"
    elif re.search(r"career change|career changer|transition into", text):
        tid = "career-change"
    elif re.search(r"\b(ai|artificial intelligence|machine learning|"
                   r"llm|generative)\b", f"{title_low} {company.lower()}"):
        tid = "ai-product"
    elif re.search(r"fintech|payments|banking|lending|insurance|"
                   r"wallet|trading|crypto", text):
        tid = "fintech-product"
    elif re.search(r"director|vp |vice president|head of|chief", title_low):
        tid = "bullet-executive"
    elif re.search(r"senior|lead|principal|group|staff", title_low) \
            and "product" in title_low:
        tid = "product-leadership"
    elif re.search(r"united kingdom|\buk\b|london|manchester|"
                   r"edinburgh|oxford|cambridge", text):
        tid = "uk-formal"
    else:
        tid = "core-us"
    primary = cover_template_by_id(tid) or COVER_TEMPLATE_BANK[0]
    if primary["id"] == "core-us":
        return [primary]
    return [primary, cover_template_by_id("core-us")]


def cover_bank_instruction(job):
    """The instruction block every drafting agent reads first."""
    selected = select_cover_templates(job)
    lines = [
        f"COVER LETTER TEMPLATE BANK version {COVER_BANK_VERSION}. "
        "Browse the bank before drafting: " + "; ".join(
            f"{t['id']} ({t['when_to_use']})"
            for t in COVER_TEMPLATE_BANK) + ".",
        "Selected for this role, and recorded on the packet: "
        + ", ".join(t["id"] for t in selected)
        + ". Adopt the tone and taste. Do not silently swap templates.",
    ]
    for t in selected:
        lines.append(
            f"{t['id']}: tone {t['tone']}. Taste {t['taste']}. "
            f"Word cap {t['word_cap']} body words. "
            f"Slots: {'; '.join(t['structure_slots'])}. "
            f"Opening: {t['opening_pattern']}. "
            f"Proof: {t['proof_pattern']}. Close: {t['close_pattern']}. "
            f"Banned stock phrases: {'; '.join(t['banned_stock_phrases'])}.")
    lines.append(
        "Consensus rules: one page ceiling, 250 to 350 words, tailor "
        "role, company and why them, pass the swap test so the letter "
        "could not go to another employer unchanged, prove 2 to 3 job "
        "description requirements with results, do not repeat the "
        "resume, name the recipient where known, use true job keywords "
        "only, close short, match the resume format inside the master "
        "cover design, proofread, check the employer AI policy in the "
        "posting and obey it, and keep a human voice. If the posting "
        "bans AI written letters, stop and say so in the diff summary "
        "instead of drafting around it. The mandatory humanizer plus "
        "unslop pass runs on the draft before the checklist, and the "
        "rendered cover PDF must be exactly one page.")
    return "\n".join(lines)


def cover_template_problems(template_ids, bank_version):
    """Checklist problems for the recorded bank selection. Empty
    list means the packet recorded a current, known selection."""
    problems = []
    ids = [str(i) for i in (template_ids or []) if str(i).strip()]
    if not ids:
        problems.append(
            "no cover letter template id is recorded from the template bank")
    unknown = [i for i in ids if cover_template_by_id(i) is None]
    if unknown:
        problems.append("unknown cover template id(s): " + ", ".join(unknown))
    if bank_version != COVER_BANK_VERSION:
        problems.append(
            f"cover template bank version is {bank_version!r}, "
            f"not {COVER_BANK_VERSION}")
    return problems


def cover_page_problem(rendered_pages):
    """Exactly one rendered page is required, whatever the master
    page count is. None means the page count could not be read,
    which fails closed. Self-heal tightens wording and readable
    spacing, never tiny type and never a truncated sign-off."""
    if rendered_pages == 1:
        return None
    shown = ("an unreadable number of" if rendered_pages is None
             else str(rendered_pages))
    return (f"cover letter PDF is {shown} pages, not exactly 1 page. "
            "One page is required whatever the master page count is. "
            "Self-heal tightens wording and readable spacing, never "
            "tiny type and never a truncated sign-off")
