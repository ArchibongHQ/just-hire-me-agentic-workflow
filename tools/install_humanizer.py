#!/usr/bin/env python3
"""Install the humanizer skill and verify it. Offline-safe.

Setup downloads SKILL.md from https://github.com/blader/humanizer
into the agent skills folder (default
~/workspace/custom-skills/humanizer/SKILL.md, override with
--target or JAW_SKILLS_DIR for another agent). Presence is verified
after install: file exists, is non-empty, and reads as a humanizer
skill. A manifest records source, hash and status.

Offline fallback, labelled: if the download fails and no skill is
present, a FALLBACK note is written naming the failure. The bundled
writing gate (writing/jaw_writing/style.py, 26-pattern coverage map)
still gates every writing path, so setup continues and nothing is
silently unguarded. The fallback is never presented as the skill.

No detector promise is made by the skill, this installer, or the
bundled gate. Humanizer removes AI writing patterns and matches a
user voice sample. That is all it claims.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SOURCE_REPO = "https://github.com/blader/humanizer"
SOURCE_URL = ("https://raw.githubusercontent.com/blader/humanizer/"
              "main/SKILL.md")
DEFAULT_TARGET = Path.home() / "workspace" / "custom-skills" / "humanizer"


def target_dir(raw=None):
    if raw:
        return Path(raw).expanduser()
    env = os.environ.get("JAW_SKILLS_DIR")
    if env:
        base = Path(env).expanduser()
        return base if base.name == "humanizer" else base / "humanizer"
    return DEFAULT_TARGET


def verify(skill_file):
    """Return (ok, detail). Presence plus a plain content check."""
    path = Path(skill_file)
    if not path.is_file():
        return False, f"missing: {path}"
    text = path.read_text(encoding="utf-8", errors="replace")
    if len(text.strip()) < 200:
        return False, f"too short to be the skill: {len(text)} chars"
    low = text.lower()
    if "humaniz" not in low:
        return False, "file does not read as a humanizer skill"
    markers = [m for m in ("pattern", "voice", "tell") if m in low]
    if not markers:
        return False, "no pattern, voice or tell markers found"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return True, (f"present: {path} ({len(text)} chars, "
                  f"markers {', '.join(markers)}, sha256 {digest[:12]})")


def fetch(url=SOURCE_URL, timeout=30):
    request = urllib.request.Request(
        url, headers={"User-Agent": "just-hire-me-setup"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def install(target=None, url=SOURCE_URL, timeout=30):
    folder = target_dir(target)
    folder.mkdir(parents=True, exist_ok=True)
    skill_file = folder / "SKILL.md"
    manifest = {"source_repo": SOURCE_REPO, "source_url": url,
                "target": str(skill_file),
                "checked_at": datetime.now(timezone.utc).isoformat()}
    try:
        text = fetch(url, timeout=timeout)
        if "humaniz" not in text.lower() or len(text.strip()) < 200:
            raise ValueError("downloaded file does not read as the "
                             "humanizer skill")
        skill_file.write_text(text, encoding="utf-8", newline="\n")
        ok, detail = verify(skill_file)
        manifest.update(status="installed" if ok else "verify_failed",
                        detail=detail,
                        sha256=hashlib.sha256(
                            text.encode("utf-8")).hexdigest())
    except Exception as exc:  # offline, proxy, DNS, HTTP: labelled
        ok, detail = verify(skill_file)
        if ok:
            manifest.update(
                status="already_present_offline",
                detail=f"download failed ({exc}); existing skill "
                       f"verified. {detail}")
        else:
            fallback = folder / "FALLBACK.md"
            fallback.write_text(
                "# Humanizer skill: offline fallback\n\n"
                f"Download from {SOURCE_REPO} failed: {exc}\n\n"
                "This file is not the skill. The bundled writing "
                "gate still runs on every writing path "
                "(writing/jaw_writing/style.py, humanizer plus "
                "unslop, banned dash counts zero). Re-run "
                "tools/install_humanizer.py when online, then "
                "verify SKILL.md is present.\n",
                encoding="utf-8")
            manifest.update(
                status="offline_fallback",
                detail=f"download failed ({exc}); fallback note at "
                       f"{fallback}; bundled gate still applies")
    (folder / ".installed.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", default=None,
                        help="skills folder for humanizer "
                             "(default ~/workspace/custom-skills/"
                             "humanizer, or JAW_SKILLS_DIR)")
    parser.add_argument("--url", default=SOURCE_URL)
    parser.add_argument("--timeout", type=int, default=30)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--require", action="store_true",
                        help="exit nonzero unless the skill itself "
                             "is present and verified")
    args = parser.parse_args(argv)
    folder = target_dir(args.target)
    if args.verify_only:
        ok, detail = verify(folder / "SKILL.md")
        print(json.dumps({"status": "verified" if ok else "missing",
                          "detail": detail}, indent=2))
        return 0 if ok else 1
    manifest = install(args.target, url=args.url, timeout=args.timeout)
    print(json.dumps(manifest, indent=2))
    if args.require and manifest["status"] not in (
            "installed", "already_present_offline"):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
