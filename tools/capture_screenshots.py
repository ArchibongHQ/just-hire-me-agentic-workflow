#!/usr/bin/env python3
"""Refresh docs/screenshots from the local UI on fictional demo data.

Needs Playwright (python) and Chromium:
    pip install playwright
    playwright install chromium

If Chromium is already on disk under ~/.cache/ms-playwright, the
newest build there is used through executable_path, so no download
is needed. The demo database is seeded fresh in a temp file; no
real person or application appears in any shot.

Usage: python3 tools/capture_screenshots.py
"""

import glob
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "screenshots"
PORT = 8971
BASE = f"http://127.0.0.1:{PORT}"

PAGES = [
    ("review", "/review", 1440, 1000),
    ("pipeline", "/pipeline", 1440, 1100),
    ("providers", "/providers", 1440, 1100),
    ("referrals", "/referrals", 1440, 1000),
    ("tracker", "/tracker", 1440, 1100),
    ("tracker-evidence", "/tracker", 1440, 1100),
    ("settings", "/settings", 1440, 1200),
    ("settings-auto-apply", "/settings", 1440, 1200),
    ("review-phone", "/review", 390, 844),
]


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
                    page.goto(BASE + path, wait_until="networkidle")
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
                    if name == "settings-auto-apply":
                        page.evaluate(
                            "() => { for (const h of "
                            "document.querySelectorAll('h3')) { "
                            "if (h.textContent.includes("
                            "'Automatic applications')) { "
                            "h.scrollIntoView(); break; } } }")
                        page.wait_for_timeout(200)
                    text = page.inner_text("body")
                    for bad in ("\u2014", "\u2013"):
                        if bad in text:
                            raise SystemExit(
                                f"banned dash character visible on {name}")
                    page.screenshot(path=str(OUT / f"{name}.png"))
                    print("wrote", OUT / f"{name}.png")
                    page.close()
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
