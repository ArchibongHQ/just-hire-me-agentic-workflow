"""Fail when banned dash characters appear in README or prose files.

The check counts the actual U+2014 and U+2013 characters in Python.
It never uses a shell pattern, because a shell unicode escape can
report a false zero on a file that holds the real character.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BANNED = {
    chr(0x2014): "U+2014",
    chr(0x2013): "U+2013",
}
PROSE_SUFFIXES = {".md", ".txt"}
SKIP_DIRS = {".git", "__pycache__", "screenshots"}


def prose_files(paths):
    """Yield prose files from file or directory paths, sorted."""
    seen = set()
    for raw in paths:
        path = Path(raw)
        candidates = [path] if path.is_file() else sorted(path.rglob("*"))
        for candidate in candidates:
            if not candidate.is_file():
                continue
            if any(part in SKIP_DIRS for part in candidate.parts):
                continue
            if candidate.suffix.lower() not in PROSE_SUFFIXES:
                continue
            resolved = candidate.resolve()
            if resolved not in seen:
                seen.add(resolved)
                yield candidate


def check_file(path):
    """Return one finding per banned character found in a file."""
    text = Path(path).read_text(encoding="utf-8", errors="strict")
    findings = []
    for char, label in BANNED.items():
        count = text.count(char)
        if count:
            lines = [
                str(number)
                for number, line in enumerate(text.splitlines(), 1)
                if char in line
            ]
            findings.append(
                f"{path}: {label} count {count} on line(s) "
                f"{', '.join(lines)}"
            )
    return findings


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Count actual U+2014 and U+2013 characters in prose."
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=["."],
        help="Files or directories to check. Default: repo root.",
    )
    args = parser.parse_args(argv)

    files = list(prose_files(args.paths))
    findings = []
    for path in files:
        findings.extend(check_file(path))

    if findings:
        print("Writing check failed. Banned dash characters found:")
        for finding in findings:
            print(f"  {finding}")
        return 1

    print(
        f"Writing check passed: {len(files)} prose file(s), "
        "U+2014 count 0, U+2013 count 0."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
