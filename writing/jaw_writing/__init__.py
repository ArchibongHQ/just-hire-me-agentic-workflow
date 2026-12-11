"""Writing, tailoring and rendering checks for job-application packets.

Python standard library only. External renderers (pdflatex, tectonic,
typst, pdftotext) are used only when installed; HTML/text fallback
always works. Agent-neutral: any coding agent or plain script can
import this package. MIT licence; see the package root LICENSE.

Binding rules: add-only resume (master lines never removed or
rewritten), never invent (gaps are questions for the user), over-length
flagged never cut, and no detector or ATS-score promise is ever made.
"""

from ._common import master_headings
from .cover_letter import (
    COVER_LETTER_MAX_WORDS,
    build_cover_letter,
    check_cover_letter_spelling,
    check_cover_letter_structure,
    cover_letter_body_paragraphs,
    cover_letter_subject,
    render_cover_letter,
)
from .import_cv import build_cv, detect_sections, import_cv_report
from .packet import (
    add_portfolio_proof,
    audit_metrics,
    check_cover_length,
    check_first_15_seconds,
    check_over_length,
    check_specificity,
    eor_one_liner,
    estimate_pages,
    guard_jd_integrity,
    logistics_paragraph,
    master_fingerprint,
    portfolio_proof_field,
    reviewer_checks,
    verify_add_only,
    why_us_answers,
)
from .rendering import (
    ATS_TEMPLATE_SPEC,
    available_tools,
    check_master_structure,
    extract_pdf_text,
    parse_test,
    pdf_page_count,
    render_html,
    render_latex,
    render_resume,
    render_text,
    render_typst,
    verify_pdf,
    verify_rendered_text,
)
from .style import (
    BANNED_DASH_CHAR,
    DETECTOR_DISCLAIMER,
    PATTERN_GROUPS,
    check_keyword_synonym_cap,
    check_no_detector_promise,
    check_banned_dash,
    check_ste,
    humanize,
    mandatory_writing_pass,
    rewrite_banned_dash,
    unslop_copy,
    pick_variant,
    variation_plan,
    variation_seed,
    voice_profile,
)

__all__ = [
    "ATS_TEMPLATE_SPEC",
    "BANNED_DASH_CHAR",
    "COVER_LETTER_MAX_WORDS",
    "DETECTOR_DISCLAIMER",
    "PATTERN_GROUPS",
    "add_portfolio_proof",
    "audit_metrics",
    "available_tools",
    "check_master_structure",
    "build_cover_letter",
    "build_cv",
    "check_banned_dash",
    "check_cover_length",
    "check_cover_letter_spelling",
    "check_cover_letter_structure",
    "cover_letter_body_paragraphs",
    "cover_letter_subject",
    "check_first_15_seconds",
    "check_keyword_synonym_cap",
    "check_no_detector_promise",
    "check_over_length",
    "check_specificity",
    "check_ste",
    "detect_sections",
    "eor_one_liner",
    "estimate_pages",
    "extract_pdf_text",
    "guard_jd_integrity",
    "humanize",
    "mandatory_writing_pass",
    "master_headings",
    "import_cv_report",
    "logistics_paragraph",
    "master_fingerprint",
    "parse_test",
    "pdf_page_count",
    "pick_variant",
    "portfolio_proof_field",
    "render_cover_letter",
    "render_html",
    "render_latex",
    "render_resume",
    "render_text",
    "render_typst",
    "reviewer_checks",
    "rewrite_banned_dash",
    "variation_plan",
    "variation_seed",
    "verify_add_only",
    "verify_pdf",
    "verify_rendered_text",
    "voice_profile",
    "unslop_copy",
    "why_us_answers",
]

__version__ = "0.1.0"
