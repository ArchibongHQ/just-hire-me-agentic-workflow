"""Release checksums and manifest generation/verification.

Adapted release machine: a manifest (JSON) plus a ``checksums.txt`` in
``sha256sum`` format, so anyone can verify a downloaded archive with
standard tools. No signed auto-update: updating stays a manual,
user-chosen download.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

EXCLUDE_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
EXCLUDE_FILES = {"manifest.json", "checksums.txt"}


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_files(root):
    root = Path(root)
    files = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in EXCLUDE_DIRS for part in rel.parts):
            continue
        if rel.name in EXCLUDE_FILES and len(rel.parts) == 1:
            continue
        if rel.suffix in (".pyc", ".pyo"):
            continue
        files.append(rel)
    return files


def build_manifest(root, version, generated_at=None):
    root = Path(root)
    entries = []
    for rel in collect_files(root):
        path = root / rel
        entries.append({"path": rel.as_posix(), "sha256": sha256_file(path),
                        "size": path.stat().st_size})
    return {"name": "just-hire-me-agentic-workflow", "version": version,
            "generated_at": generated_at
            or datetime.now(timezone.utc).isoformat(),
            "algorithm": "sha256", "file_count": len(entries),
            "files": entries}


def write_release_files(root, version, out_dir=None, generated_at=None):
    """Write manifest.json + checksums.txt; returns their paths."""
    root = Path(root)
    out = Path(out_dir) if out_dir else root
    out.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(root, version, generated_at)
    manifest_path = out / "manifest.json"
    checksums_path = out / "checksums.txt"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n",
                             encoding="utf-8", newline="\n")
    checksums_path.write_text(
        "".join(f"{e['sha256']}  {e['path']}\n" for e in manifest["files"]),
        encoding="utf-8", newline="\n")
    return {"manifest": str(manifest_path),
            "checksums": str(checksums_path),
            "file_count": manifest["file_count"], "version": version}


def verify_manifest(root, manifest):
    """Compare a manifest against files on disk. Never raises on drift."""
    root = Path(root)
    problems = []
    listed = set()
    for entry in manifest.get("files", []):
        rel = entry["path"]
        listed.add(rel)
        path = root / rel
        if not path.is_file():
            problems.append({"path": rel, "problem": "missing"})
        elif sha256_file(path) != entry["sha256"]:
            problems.append({"path": rel, "problem": "checksum_mismatch"})
        elif path.stat().st_size != entry["size"]:
            problems.append({"path": rel, "problem": "size_mismatch"})
    for rel in collect_files(root):
        if rel.as_posix() not in listed:
            problems.append({"path": rel.as_posix(),
                             "problem": "not_in_manifest"})
    return {"ok": not problems, "problems": problems,
            "checked": len(listed)}
