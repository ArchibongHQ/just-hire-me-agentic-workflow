#!/usr/bin/env python3
"""External-apply submission runner (Playwright + Chromium).

Submits one approved application on an employer's external apply page.
One agent per application: this runner handles exactly one dispatch
record, never a batch. A submitted outcome returns an evidence
payload (CV and cover letter as sent where readable, screening
answers used, salary answer, route, URL, timestamp, confirmation
receipt, attempt chain) for the immutable evidence store.
It never applies inside LinkedIn, never bypasses a CAPTCHA, never logs in
or creates an account, and never guesses an answer to a screening question.
The CV upload is the exact packet file built from the user master file:
when packet_files carries cv_file lineage, a text re-render or a hash
mismatch is refused before navigation. Evidence records the uploaded
file hash, size, format, filename and master hash.

Library use:
    from submit import submit_application
    outcome = submit_application(job, packet_files, profile, checklist,
                                 answer_bank={...}, salary_answer="...")

CLI use:
    python3 submit.py --input request.json [--data-dir DIR] [--headed]

request.json shape:
    {
      "job": {"id": 1, "packet_id": 2, "title": "...", "company": "...",
              "apply_url": "https://boards.example.com/jobs/1/apply"},
      "packet_files": {"cv": "/path/First-Last-Role-Resume.docx",
                       "cover_letter": "/path/cover.pdf",
                       "cv_file": {"source": "docx_master_tailored",
                                   "format": "docx",
                                   "sha256": "...",
                                   "master_sha256": "..."}},
      "profile": {"first_name": "...", "last_name": "...",
                  "email": "...", "phone": "...",
                  "linkedin_url": "https://www.linkedin.com/in/...",
                  "location": "..."},
      "checklist": {"all_passed": true,
                    "items": [{"item": "...", "passed": true}]},
      "answer_bank": {"Exact question text?": "Yes"},
      "salary_answer": "USD 90000 per year"
    }

Outcome dict (always returned, never raised for a blocked page):
    {
      "outcome": "submitted" | "submitted_unconfirmed" |
                 "blocked_linkedin" | "blocked_captcha" | "blocked_login" |
                 "needs_email_code" |
                 "blocked_duplicate" | "blocked_rate_cap" |
                 "refused_checklist" | "needs_user" | "failed",
      "confirmation_text": exact page wording, or "",
      "blocked_reason": exact reason / page wording, or "",
      "evidence_url": final page URL, or the refused URL,
      "screenshot_path": path or None,
      ... plus job_id, site, filled_fields, unknown_questions,
          failed_checklist_items, timestamp
    }
"""

from __future__ import annotations

import argparse
import hashlib
import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

RATE_CAP_PER_HOUR = 5
RUNNER_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = RUNNER_DIR / "data"

CONFIRMATION_PATTERNS = [
    r"thank you for applying",
    r"thanks for applying",
    r"application (has been |was )?(submitted|received|complete)",
    r"successfully submitted",
    r"we('ve| have) received your application",
    r"your application (has been|was) (submitted|received)",
    r"application submitted successfully",
]

CAPTCHA_PATTERNS = [
    r"captcha",
    r"i'?m not a robot",
    r"verify (that )?you are (a )?human",
    r"complete the (security )?check",
    r"recaptcha",
    r"hcaptcha",
    r"turnstile",
]

EMAIL_CODE_PATTERNS = [
    r"(verification|security|one[- ]time|sign[- ]in|access|"
    r"confirmation) code",
    r"code (we |was )?(sent|emailed)",
    r"enter the code",
]

LOGIN_PATTERNS = [
    r"sign in to (apply|continue)",
    r"log ?in to (apply|continue)",
    r"create an account",
    r"register to (apply|continue)",
    r"you must (sign|log) in",
    r"please (sign|log) in",
]


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _writing_pass(text, kind="prose", master=None, voice_sample=None):
    """Mandatory humanizer plus unslop pass. Banned dash counts zero."""
    try:
        from writing_gate import mandatory_writing_pass
    except ImportError:  # package root not on sys.path yet
        import sys
        from pathlib import Path
        root = str(Path(__file__).resolve().parents[1])
        if root not in sys.path:
            sys.path.insert(0, root)
        from writing_gate import mandatory_writing_pass
    return mandatory_writing_pass(text, kind=kind, master=master,
                                  voice_sample=voice_sample)


def _cover_letter_structure(text, company="", title="",
                            salary_asked=False):
    """Mandatory cover-letter structure verdict, from the writing
    package. Fails closed when the checker cannot be loaded."""
    try:
        from jaw_writing import cover_letter
    except ImportError:
        writing_dir = str(RUNNER_DIR.parent / "writing")
        if writing_dir not in sys.path:
            sys.path.insert(0, writing_dir)
        try:
            from jaw_writing import cover_letter
        except ImportError:
            return {"passed": False,
                    "failures": ["structure_checker_unavailable"]}
    return cover_letter.check_cover_letter_structure(
        text, company=company, title=title,
        salary_asked=salary_asked)


def _now(now=None):

    if now is None:
        return datetime.now(timezone.utc)
    if isinstance(now, str):
        return datetime.fromisoformat(now.replace("Z", "+00:00"))
    return now


def _norm(text):
    """Normalise for exact matching: case, whitespace, trailing punctuation."""
    text = re.sub(r"\s+", " ", str(text or "")).strip().casefold()
    return text.rstrip(" *:")


def is_linkedin_url(url):
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return host == "linkedin.com" or host.endswith(".linkedin.com")


def site_of(url):
    return (urlparse(str(url or "")).hostname or "").casefold()


def _outcome(outcome, job, url, **extra):
    result = {
        "outcome": outcome,
        "confirmation_text": "",
        "blocked_reason": "",
        "evidence_url": url or "",
        "screenshot_path": None,
        "job_id": (job or {}).get("id", (job or {}).get("job_id")),
        "site": site_of(url),
        "filled_fields": [],
        "unknown_questions": [],
        "failed_checklist_items": [],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    result.update(extra)
    return result


# --------------------------------------------------------------------------
# Submitted log: duplicate guard + rate cap (standalone fallback store)
# --------------------------------------------------------------------------

class SubmittedLog:
    """JSON log of submissions this runner has made.

    Shape: {"submissions": [{"job_id", "apply_url", "site", "outcome",
    "confirmation_text", "timestamp"}, ...]}
    """

    def __init__(self, data_dir=None):
        self.dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.path = self.dir / "submitted_log.json"

    def _read(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return list(data.get("submissions", []))
        except (OSError, ValueError, AttributeError):
            return []

    def _write(self, rows):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"submissions": rows}, indent=2),
                       encoding="utf-8")
        tmp.replace(self.path)

    def already_submitted(self, job_id, apply_url):
        for row in self._read():
            if row.get("outcome") not in ("submitted", "submitted_unconfirmed"):
                continue
            if job_id is not None and str(row.get("job_id")) == str(job_id):
                return row
            if apply_url and row.get("apply_url") == apply_url:
                return row
        return None

    def recent_count(self, site, now):
        cutoff = now - timedelta(hours=1)
        count = 0
        for row in self._read():
            if row.get("site") != site:
                continue
            if row.get("outcome") not in ("submitted", "submitted_unconfirmed"):
                continue
            try:
                stamp = datetime.fromisoformat(
                    str(row["timestamp"]).replace("Z", "+00:00"))
            except (KeyError, ValueError):
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if stamp > cutoff:
                count += 1
        return count

    def record(self, entry):
        rows = self._read()
        rows.append(entry)
        self._write(rows)


# --------------------------------------------------------------------------
# Optional state store (../state, package jaw_state): used when available
# --------------------------------------------------------------------------

def _discover_store(job):
    """Return a jaw_state Store only if a database already exists.

    Never creates a database as a side effect: discovery needs
    JAW_DB_PATH pointing at an existing file and ../state on disk.
    """
    db_path = os.environ.get("JAW_DB_PATH")
    state_dir = RUNNER_DIR.parent / "state"
    if not db_path or not Path(db_path).exists() or not state_dir.is_dir():
        return None
    try:
        if str(state_dir) not in sys.path:
            sys.path.insert(0, str(state_dir))
        from jaw_state import Store  # type: ignore
        return Store(db_path)
    except Exception:
        return None


def _store_duplicate(store, job):
    """True/False from the store, or None if the store cannot say."""
    if store is None:
        return None
    job_id = job.get("id", job.get("job_id"))
    try:
        if job_id is not None and hasattr(store, "get_job"):
            row = store.get_job(job_id)
            if row and str(row.get("status", "")).casefold() == "applied":
                return True
        if job_id is not None and hasattr(store, "list_packets"):
            for packet in store.list_packets(job_id) or []:
                if str(packet.get("status", "")).casefold() == "submitted":
                    return True
        return False
    except Exception:
        return None


def _store_checklist(store, job):
    if store is None or not hasattr(store, "latest_checklist"):
        return None
    packet_id = job.get("packet_id")
    if packet_id is None:
        return None
    try:
        return store.latest_checklist(packet_id)
    except Exception:
        return None


# --------------------------------------------------------------------------
# Checklist gate
# --------------------------------------------------------------------------

def checklist_failures(checklist):
    """Return (failed_hard_items, problem) for a checklist result.

    Accepted shapes:
      {"all_passed": bool, "items": [{"item"/"name", "passed"/"status",
                                      "hard": bool (default True),
                                      "detail"}]}
      {"passed": bool, "items": [...]}   /   [item, ...]
      {"items": {"Item name": true, ...}}
    A missing or empty checklist is a refusal, never a pass.
    """
    if checklist is None:
        return [], "No pre-submission checklist result was supplied."
    items = checklist.get("items") if isinstance(checklist, dict) else checklist
    if isinstance(items, dict):
        items = [{"item": k, "passed": v} for k, v in items.items()]
    if not items:
        passed = None
        if isinstance(checklist, dict):
            passed = checklist.get("all_passed", checklist.get("passed"))
        if passed:
            return [], None
        return [], "Checklist result has no items and does not record a pass."
    failed = []
    for entry in items:
        if isinstance(entry, (list, tuple)) and len(entry) >= 2:
            name, passed, hard, detail = str(entry[0]), bool(entry[1]), True, ""
        elif isinstance(entry, dict):
            name = str(entry.get("item") or entry.get("name")
                       or entry.get("key") or "unnamed item")
            passed = entry.get("passed", entry.get("pass"))
            if passed is None and entry.get("status") is not None:
                passed = str(entry["status"]).casefold() in (
                    "pass", "passed", "ok", "true")
            hard = entry.get("hard", True)
            detail = str(entry.get("detail") or entry.get("note") or "")
        else:
            name, passed, hard, detail = str(entry), False, True, ""
        if hard and not passed:
            failed.append(f"{name}: {detail}" if detail else name)
    if failed:
        return failed, "Hard checklist items failed."
    if isinstance(checklist, dict):
        overall = checklist.get("all_passed", checklist.get("passed"))
        if overall is False:
            return [], "Checklist records an overall fail."
    return [], None


# --------------------------------------------------------------------------
# Browser launch (use an already-installed Chromium when present)
# --------------------------------------------------------------------------

def find_chromium():
    for env in ("JAW_CHROMIUM_PATH", "CHROMIUM_PATH"):
        if os.environ.get(env) and Path(os.environ[env]).exists():
            return os.environ[env]
    patterns = [
        str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux64/chrome"),
        str(Path.home() / ".cache/ms-playwright/chromium-*/chrome-linux/chrome"),
        str(Path.home() / ".cache/ms-playwright/"
            "chromium_headless_shell-*/chrome-headless-shell-linux64/"
            "chrome-headless-shell"),
    ]
    found = []
    for pattern in patterns:
        found.extend(glob.glob(pattern))
    if found:
        # Highest revision directory last, so the newest build wins.
        return sorted(found)[-1]
    return None


def _launch(pw, headless):
    kwargs = {"headless": headless, "args": ["--no-sandbox"]}
    try:
        return pw.chromium.launch(**kwargs)
    except Exception:
        exe = find_chromium()
        if not exe:
            raise
        return pw.chromium.launch(executable_path=exe, **kwargs)


# --------------------------------------------------------------------------
# Page inspection
# --------------------------------------------------------------------------

_FIELD_JS = r"""
() => {
  const labelFor = (el) => {
    if (el.id) {
      const lab = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lab) return lab.innerText.trim();
    }
    const wrap = el.closest('label');
    if (wrap) return wrap.innerText.trim();
    const labelledBy = el.getAttribute('aria-labelledby');
    if (labelledBy) {
      const parts = labelledBy.split(/\s+/)
        .map(id => document.getElementById(id))
        .filter(Boolean).map(n => n.innerText.trim());
      if (parts.length) return parts.join(' ');
    }
    // Nearest preceding heading/label-ish text in the same block.
    let node = el;
    for (let i = 0; i < 4 && node; i++) {
      node = node.parentElement;
      if (!node) break;
      const lab = node.querySelector(':scope > label, :scope > legend, :scope > p, :scope > span, :scope > div');
      if (lab && lab.innerText && lab.innerText.trim()
          && !lab.contains(el)) return lab.innerText.trim();
    }
    return '';
  };
  return Array.from(document.querySelectorAll('input, select, textarea'))
    .map((el, index) => {
      const style = window.getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      return {
        index,
        tag: el.tagName.toLowerCase(),
        type: (el.getAttribute('type') || '').toLowerCase(),
        name: el.getAttribute('name') || '',
        id: el.id || '',
        placeholder: el.getAttribute('placeholder') || '',
        autocomplete: el.getAttribute('autocomplete') || '',
        aria_label: el.getAttribute('aria-label') || '',
        label: labelFor(el),
        required: !!el.required || el.getAttribute('aria-required') === 'true',
        visible: style.display !== 'none' && style.visibility !== 'hidden'
                 && rect.width > 0 && rect.height > 0,
        multiple: !!el.multiple,
        options: el.tagName === 'SELECT'
          ? Array.from(el.options).map(o => ({value: o.value,
                                              text: o.innerText.trim()}))
          : [],
      };
    });
}
"""


def _field_text(field):
    return _norm(" ".join(str(field.get(k, "")) for k in
                           ("label", "aria_label", "name", "id",
                            "placeholder", "autocomplete")))


def _classify(field):
    """Map a field to a known profile key, 'salary', 'file:*', or None."""
    text = _field_text(field)
    label = _norm(field.get("label") or field.get("aria_label"))
    ftype = field.get("type", "")
    if ftype == "password":
        return "password"
    if ftype == "file":
        if re.search(r"cover", text):
            return "file:cover_letter"
        if re.search(r"resume|\bcv\b|curriculum", text):
            return "file:cv"
        return "file:unknown"
    if re.search(r"salary|compensation|pay expectation|expected pay|"
                 r"desired pay|remuneration", text):
        return "salary"
    if ftype == "email" or re.search(r"\bemail\b|e-mail", text):
        return "email"
    if ftype == "tel" or re.search(r"\bphone\b|mobile|telephone", text):
        return "phone"
    if "linkedin" in text:
        return "linkedin_url"
    if re.search(r"first name|given name", text):
        return "first_name"
    if re.search(r"last name|surname|family name", text):
        return "last_name"
    if re.search(r"full name|your name|^name$|\bname\b", label) or \
            re.search(r"(^|[_-])name($|[_-])", field.get("name", "")):
        return "full_name"
    if re.search(r"location|city|country of residence|where (are|do) you",
                 text):
        return "location"
    if re.search(r"website|portfolio|github", text):
        return "website"
    return None


def _matching_line(body_text, patterns):
    for line in body_text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        for pattern in patterns:
            if re.search(pattern, clean, re.IGNORECASE):
                return clean
    return ""


def _detect_gate(page, body_text):
    """Return (outcome, exact_wording) for a CAPTCHA/login gate, or None."""
    html = ""
    try:
        html = page.content().casefold()
    except Exception:
        pass
    captcha_markers = ("recaptcha", "hcaptcha", "challenges.cloudflare.com",
                       "turnstile", "g-recaptcha", "h-captcha")
    line = _matching_line(body_text, CAPTCHA_PATTERNS)
    if line or any(m in html for m in captcha_markers):
        return "blocked_captcha", line or "CAPTCHA challenge present on page."
    # An emailed verification code is not a stop. The submission
    # agent checks the mailbox and enters the fresh code through
    # the protected path (pipeline/email_code.py). Password reset
    # and account recovery wording never takes this route.
    if not re.search(r"reset (your )?password|forgot (your )?password|"
                     r"password recovery|recover (your )?account",
                     body_text or "", re.IGNORECASE):
        line = _matching_line(body_text, EMAIL_CODE_PATTERNS)
        if line:
            return "needs_email_code", line
    has_password = False
    try:
        has_password = page.locator("input[type='password']").count() > 0
    except Exception:
        pass
    line = _matching_line(body_text, LOGIN_PATTERNS)
    if has_password or line:
        wording = line
        if not wording:
            wording = _matching_line(
                body_text, [r"sign in", r"log ?in", r"password",
                            r"create.*account", r"register"])
        return "blocked_login", wording or "Login form present on page."
    return None


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------

def cv_file_guard(packet_files):
    """Refusal reason when the CV file does not trace to the master.

    packet_files["cv_file"] carries the lineage recorded when the
    packet was built. A formatted master (PDF/DOCX) with a text file
    to upload is a plain re-render and refuses. A recorded hash that
    does not match the file bytes refuses: upload the exact packet
    file, never a substitute. No lineage recorded means the caller
    is a legacy text flow; the checklist gate upstream decides."""
    meta = (packet_files or {}).get("cv_file")
    if not isinstance(meta, dict) or not meta:
        return None
    path = (packet_files.get("cv") or packet_files.get("resume")
            or "")
    suffix = Path(str(path)).suffix.lower().lstrip(".")
    source = str(meta.get("source") or "")
    master_format = str(meta.get("master_format") or "")
    if source in ("no_master_file", "blocked_no_accepted_format"):
        return ("Packet CV file is blocked: "
                + "; ".join(meta.get("flags") or [source])
                + ". Nothing was uploaded.")
    if master_format in ("pdf", "docx") and suffix in (
            "txt", "md", "text", ""):
        return ("CV file to upload is a text re-render, but a "
                f"{master_format} master file is held. Upload the "
                "exact packet file built from the master; never "
                "substitute a plain regenerated copy.")
    expected = meta.get("sha256")
    if expected and path and Path(str(path)).exists():
        actual = hashlib.sha256(
            Path(str(path)).read_bytes()).hexdigest()
        if actual != expected:
            return ("CV file hash does not match the packet file "
                    "recorded from the master. Upload the exact "
                    "packet file; never a substitute.")
    return None


def _cv_file_evidence(packet_files):
    """Uploaded CV file facts for evidence, hashed from the bytes."""
    meta = (packet_files or {}).get("cv_file") or {}
    path = (packet_files.get("cv") or packet_files.get("resume")
            or "")
    evidence = {}
    if path and Path(str(path)).exists():
        data = Path(str(path)).read_bytes()
        evidence = {
            "cv_file_sha256": hashlib.sha256(data).hexdigest(),
            "cv_file_size_bytes": len(data),
            "cv_filename": Path(str(path)).name,
            "cv_file_format": Path(str(path)).suffix.lower()
                .lstrip("."),
        }
    if isinstance(meta, dict) and meta:
        evidence.setdefault("cv_file_page_count",
                            meta.get("page_count"))
        evidence["cv_master_sha256"] = meta.get("master_sha256")
        evidence["cv_design_proof"] = {
            "source": meta.get("source"),
            "master_format": meta.get("master_format"),
            "flags": meta.get("flags") or [],
            **(meta.get("proof") or {})}
        if meta.get("filename"):
            evidence["cv_filename"] = meta["filename"]
        if meta.get("format"):
            evidence["cv_file_format"] = meta["format"]
    return evidence


def submit_application(job, packet_files, profile, checklist=None, *,
                       answer_bank=None, salary_answer=None, data_dir=None,
                       store=None, headless=True, screenshot_dir=None,
                       timeout_ms=20000, now=None):
    """Submit one application. See module docstring for shapes.

    Guards run in this order, all before any navigation except the
    page-gate checks: LinkedIn URL, checklist, duplicate, rate cap.
    """
    job = dict(job or {})
    profile = dict(profile or {})
    packet_files = dict(packet_files or {})
    answer_bank = {_norm(k): str(v) for k, v in (answer_bank or {}).items()}
    if salary_answer is None:
        salary_answer = profile.get("salary_answer") or job.get("salary_answer")
    url = job.get("apply_url") or job.get("url") or ""
    now = _now(now)
    log = SubmittedLog(data_dir)

    # 1. LinkedIn: refused before navigation, always.
    if is_linkedin_url(url):
        return _outcome(
            "blocked_linkedin", job, url,
            blocked_reason="Apply URL is on linkedin.com. "
                           "Applications are never submitted inside LinkedIn.")
    if not url or urlparse(url).scheme not in ("http", "https"):
        return _outcome("failed", job, url,
                        blocked_reason=f"Apply URL is missing or not http(s): {url!r}")

    # 2. Checklist must pass before anything starts.
    if checklist is None:
        if store is None:
            store = _discover_store(job)
        checklist = _store_checklist(store, job)
    failed_items, problem = checklist_failures(checklist)
    if problem:
        reason = problem
        if failed_items:
            reason = problem + " Failed: " + "; ".join(failed_items)
        return _outcome("refused_checklist", job, url,
                        blocked_reason=reason,
                        failed_checklist_items=failed_items)

    # 2a. Master CV file guard: exact packet file or refuse.
    guard_reason = cv_file_guard(packet_files)
    if guard_reason:
        return _outcome(
            "refused_master_file", job, url,
            blocked_reason=guard_reason,
            failed_checklist_items=[
                "resume_proof_add_only: " + guard_reason])

    # 2b. Writing gate: humanizer plus unslop, banned dashes zero
    # in profile text, answers, and readable packet text files.
    gate_texts = [str(v) for v in profile.values()
                  if isinstance(v, str)]
    gate_texts += list(answer_bank.values())
    for _key in ("cv", "resume", "cover_letter"):
        _path = packet_files.get(_key)
        if _path and Path(_path).suffix.lower() in (".txt", ".md", ".text") \
                and Path(_path).exists():
            gate_texts.append(Path(_path).read_text(
                encoding="utf-8", errors="ignore"))
    gate = _writing_pass(
        "\n".join(gate_texts), kind="prose",
        voice_sample=profile.get("voice_sample") or None)
    joined = "\n".join(gate_texts)
    if not gate["passed"] or chr(0x2014) in joined or \
            chr(0x2013) in joined:
        return _outcome(
            "refused_writing_gate", job, url,
            blocked_reason="Writing gate failed: banned dash present "
                           "in packet or profile text. Rewrite with a "
                           "period, comma, colon, or plain hyphen, "
                           "then run the checklist again.")

    # 2c. Cover-letter structure gate: a readable cover letter (text
    # supplied directly or a .txt/.md packet file) must be the full
    # letter, never a pitch fragment. Hard fail, refused before any
    # navigation. A PDF cover letter is gated by the 16-item
    # checklist writing item upstream, which runs the same check on
    # the letter text before rendering.
    cover_text = str(packet_files.get("cover_letter_text")
                     or job.get("cover_letter_text") or "")
    if not cover_text:
        _cover_path = packet_files.get("cover_letter")
        if _cover_path and Path(_cover_path).suffix.lower() in (
                ".txt", ".md", ".text") and Path(_cover_path).exists():
            cover_text = Path(_cover_path).read_text(
                encoding="utf-8", errors="ignore")
    if cover_text.strip():
        structure = _cover_letter_structure(
            cover_text, company=str(job.get("company") or ""),
            title=str(job.get("title") or job.get("role") or ""),
            salary_asked=bool(job.get("salary_asked")))
        if not structure["passed"]:
            failures = ", ".join(structure.get("failures", []))
            return _outcome(
                "refused_checklist", job, url,
                blocked_reason="Cover letter structure failed: "
                               + failures + ". Rebuild the full "
                               "letter with the cover-letter builder, "
                               "then run the checklist again.",
                failed_checklist_items=[
                    "writing_plain: cover letter structure failed: "
                    + failures])

    # 3. Duplicate guard: state store when available, submitted log always.
    if store is None:
        store = _discover_store(job)
    job_id = job.get("id", job.get("job_id"))
    if _store_duplicate(store, job):
        return _outcome(
            "blocked_duplicate", job, url,
            blocked_reason="State store already records this job as applied.")
    prior = log.already_submitted(job_id, url)
    if prior:
        return _outcome(
            "blocked_duplicate", job, url,
            blocked_reason="Submitted log already records a submission for "
                           f"this job at {prior.get('timestamp')}.")

    # 4. Rate cap: at most 5 submissions per hour per site.
    site = site_of(url)
    if log.recent_count(site, now) >= RATE_CAP_PER_HOUR:
        return _outcome(
            "blocked_rate_cap", job, url,
            blocked_reason=f"Rate cap reached: {RATE_CAP_PER_HOUR} submissions "
                           f"to {site} in the last hour.")

    # Packet files must exist before we open the page.
    files = {}
    for key in ("cv", "resume", "cover_letter"):
        path = packet_files.get(key)
        if path:
            if not Path(path).exists():
                return _outcome("failed", job, url,
                                blocked_reason=f"Packet file not found: {path}")
            files["cv" if key in ("cv", "resume") else key] = str(path)

    full_name = (profile.get("full_name") or profile.get("name") or
                 " ".join(x for x in (profile.get("first_name"),
                                      profile.get("last_name")) if x))
    values = {
        "first_name": profile.get("first_name") or full_name.split(" ")[0],
        "last_name": profile.get("last_name") or
                     (" ".join(full_name.split(" ")[1:]) if " " in full_name else ""),
        "full_name": full_name,
        "email": profile.get("email", ""),
        "phone": profile.get("phone", ""),
        "linkedin_url": profile.get("linkedin_url", ""),
        "location": profile.get("location", ""),
        "website": profile.get("website", ""),
    }

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return _outcome(
            "failed", job, url,
            blocked_reason="Playwright is not installed. Run: "
                           "pip install playwright && playwright install chromium")

    filled, unknown = [], []
    with sync_playwright() as pw:
        browser = _launch(pw, headless)
        try:
            page = browser.new_page()
            page.set_default_timeout(timeout_ms)

            def _route(route):
                request = route.request
                if request.is_navigation_request() and \
                        is_linkedin_url(request.url):
                    route.abort()
                else:
                    route.continue_()
            page.route("**/*", _route)

            try:
                page.goto(url, wait_until="domcontentloaded")
            except Exception as exc:
                if is_linkedin_url(page.url):
                    return _outcome("blocked_linkedin", job, page.url,
                                    blocked_reason="Page redirected to "
                                                   "linkedin.com. Refused.")
                return _outcome("failed", job, url,
                                blocked_reason=f"Could not load apply page: {exc}")
            page.wait_for_timeout(400)
            if is_linkedin_url(page.url):
                return _outcome("blocked_linkedin", job, page.url,
                                blocked_reason="Page redirected to "
                                               "linkedin.com. Refused.")

            body_text = page.inner_text("body")
            gate = _detect_gate(page, body_text)
            if gate:
                outcome, wording = gate
                return _outcome(outcome, job, page.url,
                                blocked_reason=wording,
                                screenshot_path=_screenshot(
                                    page, screenshot_dir, job_id, outcome))

            fields = page.evaluate(_FIELD_JS)
            handles = page.query_selector_all("input, select, textarea")

            # Group radio/checkbox fields by name: one question per group.
            groups = {}
            singles = []
            for field in fields:
                if field["type"] in ("radio", "checkbox") and field["name"]:
                    groups.setdefault(field["name"], []).append(field)
                elif field["type"] not in ("hidden", "submit", "button",
                                           "reset", "image"):
                    singles.append(field)

            def answer_for(question):
                return answer_bank.get(_norm(question))

            # Plan first, fill second: an unknown question stops the run
            # before anything is typed or uploaded.
            plan = []  # (field, action, value, display_name)
            for field in singles:
                if not field["visible"] and field["type"] != "file":
                    continue
                kind = _classify(field)
                question = (field["label"] or field["aria_label"]
                            or field["placeholder"] or field["name"])
                if kind == "password":
                    return _outcome("blocked_login", job, page.url,
                                    blocked_reason="Password field on page. "
                                                   "Login gates are never entered.")
                if kind and kind.startswith("file:"):
                    wanted = kind.split(":", 1)[1]
                    if wanted == "unknown":
                        # One unlabelled upload: give it the CV.
                        wanted = "cv"
                    if wanted in files:
                        plan.append((field, "file", files[wanted], wanted))
                    elif field["required"]:
                        unknown.append(question or f"required {wanted} upload")
                    continue
                if kind == "salary":
                    if salary_answer:
                        plan.append((field, "value", str(salary_answer),
                                     "salary"))
                    elif field["required"]:
                        unknown.append(question or "salary expectation")
                    continue
                if kind and values.get(kind):
                    plan.append((field, "value", str(values[kind]), kind))
                    continue
                if kind and not field["required"]:
                    continue  # optional known field, no value supplied
                answer = answer_for(question)
                if answer is not None:
                    plan.append((field, "value", answer, question))
                elif field["required"]:
                    unknown.append(question or field["name"] or "unnamed field")

            for name, members in groups.items():
                visible = [m for m in members if m["visible"]]
                if not visible:
                    continue
                # The question is the group legend/label; member labels
                # are the option texts.
                question = _group_question(page, name) or \
                    _common_prefix([m["label"] for m in visible])
                required = any(m["required"] for m in visible)
                answer = answer_for(question) if question else None
                if answer is None:
                    if required:
                        unknown.append(question or name)
                    continue
                match = next(
                    (m for m in visible
                     if _norm(m["label"]) == _norm(answer)
                     or _norm(_option_value(page, m)) == _norm(answer)),
                    None)
                if match is None:
                    unknown.append(
                        f"{question} (approved answer {answer!r} is not "
                        f"one of the options on the page)")
                else:
                    plan.append((match, "check", answer, question))

            if unknown:
                return _outcome(
                    "needs_user", job, page.url,
                    blocked_reason="Unknown screening question(s); not "
                                   "guessed: " + "; ".join(unknown),
                    unknown_questions=unknown,
                    screenshot_path=_screenshot(page, screenshot_dir,
                                                job_id, "needs_user"))

            for field, action, value, display in plan:
                handle = handles[field["index"]]
                try:
                    if action == "file":
                        handle.set_input_files(value)
                    elif action == "check":
                        handle.check()
                    elif field["tag"] == "select":
                        _select_option(handle, field, value)
                    else:
                        handle.fill(value)
                    filled.append(display)
                except Exception as exc:
                    return _outcome(
                        "needs_user", job, page.url,
                        blocked_reason=f"Could not fill field {display!r}: {exc}",
                        filled_fields=filled)

            # A gate can also appear after filling (rare); re-check.
            gate = _detect_gate(page, page.inner_text("body"))
            if gate:
                outcome, wording = gate
                return _outcome(outcome, job, page.url,
                                blocked_reason=wording, filled_fields=filled)

            button = _find_submit_button(page)
            if button is None:
                linkedin_only = _matching_line(
                    page.inner_text("body"),
                    [r"apply (on|with|via) linkedin", r"easy apply"])
                if linkedin_only:
                    return _outcome("blocked_linkedin", job, page.url,
                                    blocked_reason=linkedin_only,
                                    filled_fields=filled)
                return _outcome("needs_user", job, page.url,
                                blocked_reason="No submit button found on "
                                               "the apply page.",
                                filled_fields=filled)

            button.click()
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                page.wait_for_timeout(1200)
            if is_linkedin_url(page.url):
                return _outcome("blocked_linkedin", job, page.url,
                                blocked_reason="Submission led to "
                                               "linkedin.com. Refused.",
                                filled_fields=filled)

            body_text = page.inner_text("body")
            confirmation = _matching_line(body_text, CONFIRMATION_PATTERNS)
            shot = _screenshot(page, screenshot_dir, job_id,
                               "submitted" if confirmation
                               else "submitted_unconfirmed")
            if confirmation:
                outcome_name = "submitted"
            else:
                gate = _detect_gate(page, body_text)
                if gate:
                    outcome_name, wording = gate
                    return _outcome(outcome_name, job, page.url,
                                    blocked_reason=wording,
                                    filled_fields=filled,
                                    screenshot_path=shot)
                outcome_name = "submitted_unconfirmed"

            result = _outcome(outcome_name, job, page.url,
                              confirmation_text=confirmation,
                              filled_fields=filled, screenshot_path=shot)
            def _readable(key):
                path = packet_files.get(key)
                if path and Path(path).suffix.lower() in (
                        ".txt", ".md", ".text") and Path(path).exists():
                    return Path(path).read_text(
                        encoding="utf-8", errors="ignore")
                return str(path) if path else None
            result["evidence"] = {
                "cv_as_sent": _readable("cv") or _readable("resume"),
                "cover_letter_as_sent": cover_text or _readable(
                    "cover_letter"),
                "screening_qa": [
                    {"question": q, "answer": a}
                    for q, a in (answer_bank or {}).items()],
                "salary_answer": ({"answer": str(salary_answer)}
                                  if salary_answer else {}),
                "apply_route": "external_ats",
                "apply_url": url,
                "submitted_at": now.isoformat(),
                "confirmation_receipt": confirmation,
                "attempt_chain": [
                    {"at": now.isoformat(), "event": outcome_name,
                     "site": site, "url": page.url,
                     "screenshot_path": shot}],
                **_cv_file_evidence(packet_files),
            }
            if outcome_name == "submitted_unconfirmed":
                result["blocked_reason"] = (
                    "Submit was clicked but no confirmation wording was "
                    "found on the page. Confirmation is not invented.")
            log.record({
                "job_id": job_id,
                "apply_url": url,
                "site": site,
                "outcome": outcome_name,
                "confirmation_text": confirmation,
                "timestamp": now.isoformat(),
            })
            return result
        finally:
            browser.close()


def _screenshot(page, screenshot_dir, job_id, tag):
    if not screenshot_dir:
        return None
    try:
        folder = Path(screenshot_dir)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"job-{job_id or 'unknown'}-{tag}.png"
        page.screenshot(path=str(path), full_page=True)
        return str(path)
    except Exception:
        return None


def _select_option(handle, field, value):
    wanted = _norm(value)
    for option in field.get("options", []):
        if _norm(option["text"]) == wanted or _norm(option["value"]) == wanted:
            handle.select_option(value=option["value"])
            return
    # Exact match only: never pick a near option.
    raise ValueError(f"option {value!r} is not on the page")


def _group_question(page, name):
    try:
        return page.evaluate(
            """(name) => {
              const el = document.querySelector(
                `input[name="${CSS.escape(name)}"]`);
              if (!el) return '';
              const fieldset = el.closest('fieldset');
              const legend = fieldset && fieldset.querySelector('legend');
              if (legend) return legend.innerText.trim();
              let node = el;
              for (let i = 0; i < 4 && node; i++) {
                node = node.parentElement;
                if (!node) break;
                const lab = node.querySelector(
                  ':scope > label, :scope > p, :scope > span, :scope > div');
                if (lab && lab.innerText && lab.innerText.trim()
                    && !lab.contains(el)) return lab.innerText.trim();
              }
              return '';
            }""", name) or ""
    except Exception:
        return ""


def _option_value(page, field):
    try:
        return page.evaluate(
            "(i) => document.querySelectorAll('input, select, textarea')[i].value",
            field["index"]) or ""
    except Exception:
        return ""


def _common_prefix(labels):
    labels = [str(x) for x in labels if x]
    return labels[0] if len(labels) == 1 else ""


def _find_submit_button(page):
    candidates = page.query_selector_all(
        "button, input[type='submit'], input[type='button'], a[role='button']")
    best = None
    for handle in candidates:
        try:
            if not handle.is_visible():
                continue
            text = _norm(handle.inner_text() if handle.evaluate(
                "el => el.tagName") != "INPUT"
                else handle.get_attribute("value") or "")
        except Exception:
            continue
        if "linkedin" in text:
            continue
        if re.search(r"submit( application)?|send application|"
                     r"apply now|^apply$|complete application", text):
            if "submit" in text:
                return handle
            best = best or handle
    return best


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Submit one application on an external apply page.")
    parser.add_argument("--input", required=True,
                        help="JSON request file (see module docstring)")
    parser.add_argument("--data-dir", default=None,
                        help="Folder for submitted_log.json "
                             "(default: runner/data)")
    parser.add_argument("--screenshot-dir", default=None)
    parser.add_argument("--headed", action="store_true",
                        help="Show the browser window")
    args = parser.parse_args(argv)

    request = json.loads(Path(args.input).read_text(encoding="utf-8"))
    outcome = submit_application(
        request.get("job", {}),
        request.get("packet_files", {}),
        request.get("profile", {}),
        request.get("checklist"),
        answer_bank=request.get("answer_bank"),
        salary_answer=request.get("salary_answer"),
        data_dir=args.data_dir,
        headless=not args.headed,
        screenshot_dir=args.screenshot_dir,
    )
    print(json.dumps(outcome, indent=2))
    if outcome["outcome"] == "submitted":
        return 0
    if outcome["outcome"] == "failed":
        return 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
