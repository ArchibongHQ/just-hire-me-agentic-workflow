#!/usr/bin/env python3
"""Refresh docs/screenshots from the local UI on fictional demo data.

Needs Playwright (python) and Chromium:
    pip install playwright
    playwright install chromium

If Chromium is already on disk under ~/.cache/ms-playwright, the
newest build there is used through executable_path, so no download
is needed. The demo database is seeded fresh in a temp file; no
real person or application appears in any shot.

The demo seed is enlarged with extra fictional rows (23 more
Ring 1 roles, 12 referrals, 14 exec cards, one late applied role
for the tracker deep-link shot) so pagination controls
are visible in the shots and page height can be asserted bounded
even with a busy board. Every shot checks: no banned dash, no
horizontal page overflow, and list tabs carry pagination controls.
Heights are printed per shot. The tracker panel must report a
computed max-height and stay inside it.

Usage: python3 tools/capture_screenshots.py
"""

import glob
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
PORT = 8971
BASE = f"http://127.0.0.1:{PORT}"

PAGES = [
    ("review", "/review", 1440, 1000),
    ("review-page2", "/review?p_ring1=2", 1440, 1000),
    ("pipeline", "/pipeline", 1440, 1100),
    ("profile", "/profile", 1440, 1100),
    ("artifacts", "/artifacts", 1440, 1100),
    ("instrument", "/instrument", 1440, 1100),
    ("providers", "/providers", 1440, 1100),
    ("referrals", "/referrals", 1440, 1000),
    ("tracker", "/tracker", 1440, 1100),
    ("tracker-evidence", "/tracker", 1440, 1100),
    ("tracker-deeplink", "/tracker", 1440, 1100),
    ("settings", "/settings", 1440, 1200),
    ("settings-auto-apply", "/settings", 1440, 1200),
    ("settings-master-cv", "/settings", 1440, 1200),
    ("settings-master-cover", "/settings", 1440, 1200),
    ("settings-form-guide", "/settings", 1440, 1200),
    ("review-phone", "/review", 390, 844),
    ("tracker-phone", "/tracker", 390, 844),
    ("review-dark", "/review?theme=dark", 1440, 1000),
    ("review-closed", "/review#sec-closed", 1440, 1000),
    ("review-yc", "/review#sec-unknown", 1440, 1000),
]

# Tabs that must show pagination controls with the enlarged seed.
PAGED = {"review", "review-page2", "pipeline", "profile",
         "artifacts",
         "providers",
         "referrals", "tracker", "tracker-evidence",
         "tracker-deeplink", "review-phone",
         "tracker-phone", "review-dark", "review-yc"}

# Page height ceilings with the enlarged seed. Pagination bounds
# each list, so height grows with sections, never with row count.
MAX_HEIGHT = 9000


def enlarge_demo(db):
    """Add fictional rows so every pager has more than one page."""
    sys.path.insert(0, str(ROOT / "state"))
    from jaw_state import Store
    store = Store(db)
    for i in range(23):
        store.save_job({
            "company": f"Example Pager {i:02d}",
            "title": f"Paged Role {i:02d}",
            "location": "Remote, worldwide", "work_mode": "Remote",
            "industry": "Healthcare", "role_family": "Nursing",
            "source": "Example board",
            "job_url": f"https://example.com/jobs/paged-{i}",
            "apply_url": f"https://example.com/jobs/paged-{i}/apply",
            "fit_score": 55 + i,
            "fit_reason": "Demo row added so pagination is visible.",
            "eligibility": "worldwide", "status": "pending",
            "workflow_stage": "awaiting_approval", "ring": "ring1"})
    for i in range(12):
        store.add_referral({
            "person_name": f"Example Contact {i:02d}",
            "company": "Example Health Network", "role": "Nurse Manager",
            "status": "draft",
            "draft_message": "Hello, would you be open to a short chat?"})
    # Late applied role past the first tracker page, so the deep
    # link shot proves pagination jumps to the row. Source demo
    # seed keeps its submission alert suppressed, never pending.
    late = store.save_job({
        "company": "Example Late Care Group",
        "title": "Charge Nurse (deep link demo)",
        "location": "Lagos, Nigeria", "work_mode": "On-site",
        "industry": "Healthcare", "role_family": "Nursing",
        "source": "Example ATS",
        "job_url": "https://example.com/jobs/late-nurse",
        "apply_url": "https://example.com/jobs/late-nurse/apply",
        "fit_score": 91, "eligibility": "home_country",
        "status": "pending", "workflow_stage": "awaiting_approval",
        "ring": "ring1"})
    result = store.record_submission(int(late), {
        "cv_as_sent": "Demo Candidate\nRegistered nurse, 6 years "
                      "in acute care. Charge nurse duties on a "
                      "40-bed unit.",
        "cover_letter_as_sent": "Dear Hiring Manager,\n\nI lead "
                                "triage for a 40-bed unit.\n\n"
                                "Sincerely,\nDemo Candidate",
        "cover_letter_mode": "yes",
        "screening_qa": [{"question": "Authorised to work?",
                          "answer": "Yes"}],
        "salary_answer": {"value": 108000, "currency": "CAD",
                          "source": "Posting range"},
        "apply_route": "external ATS form",
        "apply_url": "https://example.com/jobs/late-nurse/apply",
        "submitted_at": (datetime.now(timezone.utc)
                             - timedelta(days=2)).isoformat(),
        "confirmation_receipt": "Thank you. Your application has "
                                "been received.",
        "attempt_chain": [{"attempt": 1, "outcome": "submitted"}],
        "source": "demo seed"})
    closed_id = store.save_job({
        "company": "Example Closed Care Group",
        "title": "Charge Nurse (closed demo)",
        "location": "Lagos, Nigeria", "work_mode": "On-site",
        "industry": "Healthcare", "role_family": "Nursing",
        "source": "Example ATS",
        "job_url": "https://example.com/jobs/closed-nurse",
        "apply_url": "https://example.com/jobs/closed-nurse/apply",
        "fit_score": 88, "eligibility": "home_country",
        "status": "pending", "workflow_stage": "awaiting_approval",
        "ring": "ring1"})
    store.update_job(int(closed_id),
                     closed_at=(datetime.now(timezone.utc)
                        - timedelta(days=1)).strftime(
                            "%Y-%m-%dT%H:%M:%SZ"),
                     closed_evidence="positive evidence: the page "
                                     "answered HTTP 404")
    store.set_setting("exec_cards", [
        {"name": f"Example Manager {i:02d}", "title": "Nurse Manager",
         "company": "Example Health Network",
         "role_kind": "hiring_manager", "ownership_confidence": 0.8,
         "ownership_reasons": ["same function as the role (nursing)"],
         "email": None, "email_verified": False,
         "do_not_contact": False, "outreach_allowed": True,
         "provider": "demo", "tier": "stored_board"}
        for i in range(14)])
    store.close()
    return {"job_id": int(late),
            "evidence_id": result["evidence"]["id"]}



def chromium_path():
    hits = sorted(glob.glob(os.path.expanduser(
        "~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome")))
    return hits[-1] if hits else None


def main():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("Playwright is not importable. Run: "
                 "pip install playwright && playwright install chromium")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "demo.db")
        env = dict(os.environ, JAW_DB_PATH=db, JAW_UI_PORT=str(PORT),
                   JAW_USER_TOKEN="demo-token-for-screenshots")
        subprocess.run([sys.executable, str(ROOT / "ui" / "seed_demo.py")],
                       env=env, check=True, capture_output=True)
        deeplink = enlarge_demo(db)
        server = subprocess.Popen(
            [sys.executable, str(ROOT / "ui" / "server.py")],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            for _ in range(50):
                try:
                    urllib.request.urlopen(BASE + "/review", timeout=2)
                    break
                except Exception:
                    time.sleep(0.2)
            exe = chromium_path()
            with sync_playwright() as pw:
                launch = {"executable_path": exe} if exe else {}
                browser = pw.chromium.launch(**launch)
                print("Chromium:", browser.version,
                      "| executable:", exe or "playwright default")
                for name, path, width, height in PAGES:
                    page = browser.new_page(
                        viewport={"width": width, "height": height})
                    if name == "tracker-deeplink":
                        path = (f"/tracker?job={deeplink['job_id']}"
                                f"#evidence-{deeplink['evidence_id']}")
                    page.goto(BASE + path, wait_until="networkidle")
                    if name == "tracker-deeplink":
                        opened = page.evaluate(
                            "() => { const d = document.querySelector("
                            "'details[id^=\"evidence-\"][open]'); "
                            "const row = document.querySelector("
                            "'tr.highlight'); const card = "
                            "document.querySelector('.card.highlight');"
                            " return {evidenceOpen: !!d, "
                            "rowHighlighted: !!row, "
                            "cardHighlighted: !!card}; }")
                        if not all(opened.values()):
                            raise SystemExit(
                                f"deep link did not open: {opened}")
                        page.evaluate(
                            "() => document.querySelector("
                            "'.card.highlight').scrollIntoView()")
                        page.wait_for_timeout(300)
                    if name == "tracker-evidence":
                        # Open the submission evidence panel so the
                        # audit trail shows in the shot.
                        page.evaluate(
                            "() => { for (const d of "
                            "document.querySelectorAll('details')) { "
                            "const s = d.querySelector(':scope > summary'); "
                            "if (s && s.textContent.toLowerCase()"
                            ".includes('submission evidence: complete')) { "
                            "d.open = true; d.scrollIntoView(); break; } } }")
                        page.wait_for_timeout(300)
                    if name == "review-yc":
                        page.evaluate(
                            "() => { for (const c of "
                            "document.querySelectorAll('.card')) { "
                            "if (c.textContent.includes("
                            "'YC no-date exception')) { "
                            "c.scrollIntoView(); break; } } }")
                        page.wait_for_timeout(300)
                    if name == "settings-master-cv":
                        page.evaluate(
                            "() => { for (const h of "
                            "document.querySelectorAll('h3')) { "
                            "if (h.textContent.includes("
                            "'Master CV file')) { "
                            "h.scrollIntoView(); break; } } }")
                        page.wait_for_timeout(200)
                    if name in ("settings-master-cover",
                                "settings-form-guide"):
                        target = ("Master cover letter"
                                  if name == "settings-master-cover"
                                  else "Application Form Filling Guide")
                        page.evaluate(
                            "() => { for (const h of "
                            "document.querySelectorAll('h3')) { "
                            "if (h.textContent.includes("
                            + repr(target) + ")) { "
                            "h.scrollIntoView(); break; } } }")
                        page.wait_for_timeout(200)
                    if name == "settings-auto-apply":
                        page.evaluate(
                            "() => { for (const h of "
                            "document.querySelectorAll('h3')) { "
                            "if (h.textContent.includes("
                            "'Automatic applications')) { "
                            "h.scrollIntoView(); break; } } }")
                        page.wait_for_timeout(200)
                    text = page.inner_text("body")
                    if name == "review-yc" and (
                            "YC no-date exception" not in text
                            or "preferred title family "
                            "(Registered Nurse)" not in text):
                        raise SystemExit(
                            "YC no-date exception card missing "
                            "from review-yc shot")
                    if name == "settings" and (
                            "Preferred title" not in text
                            or page.locator(
                                "input[name=preferred_title]"
                            ).input_value() != "Registered Nurse"):
                        raise SystemExit(
                            "preferred title field missing or "
                            "unset on settings shot")
                    if name == "settings-master-cv" and (
                            "both PDF and DOCX twins held" not in text
                            or "Allow labelled text fallback"
                            not in text):
                        raise SystemExit(
                            "master CV card missing twin status "
                            "or consent control")
                    if name == "pipeline" and (
                            "Packet CV file:" not in page.content()):
                        raise SystemExit(
                            "packet CV file line missing on pipeline")
                    for bad in ("\u2014", "\u2013"):
                        if bad in text:
                            raise SystemExit(
                                f"banned dash character visible on {name}")
                    metrics = page.evaluate(
                        "() => ({height: document.documentElement"
                        ".scrollHeight, scrollWidth: document"
                        ".documentElement.scrollWidth, innerWidth: "
                        "window.innerWidth, pagers: document"
                        ".querySelectorAll('.pager').length, "
                        "showing: [...document.querySelectorAll("
                        "'.pager .showing')].map(e => e.textContent)})")
                    if metrics["scrollWidth"] > metrics["innerWidth"] + 1:
                        raise SystemExit(
                            f"horizontal page overflow on {name}: "
                            f"{metrics}")
                    if metrics["height"] > MAX_HEIGHT:
                        raise SystemExit(
                            f"page height not bounded on {name}: "
                            f"{metrics['height']}px")
                    if name in PAGED and metrics["pagers"] == 0:
                        raise SystemExit(
                            f"no pagination controls on {name}")
                    if name.startswith("tracker"):
                        panel = page.evaluate(
                            "() => { const el = document.querySelector("
                            "'.tracker-panel'); if (!el) return null; "
                            "const cs = getComputedStyle(el); return "
                            "{maxHeight: cs.maxHeight, clientHeight: "
                            "el.clientHeight, scrollHeight: "
                            "el.scrollHeight}; }")
                        if not panel or panel["maxHeight"] == "none":
                            raise SystemExit(
                                f"tracker panel unbounded: {panel}")
                        if panel["clientHeight"] > \
                                float(panel["maxHeight"][:-2]) + 1:
                            raise SystemExit(
                                f"tracker panel over max-height: {panel}")
                        print(" tracker panel:", panel)
                    print(f" {name}: height {metrics['height']}px, "
                          f"width {metrics['scrollWidth']}/"
                          f"{metrics['innerWidth']}, "
                          f"pagers {metrics['pagers']}, "
                          f"{metrics['showing'][:2]}")
                    page.screenshot(path=str(OUT / f"{name}.png"))
                    print("wrote", OUT / f"{name}.png")
                    page.close()
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
