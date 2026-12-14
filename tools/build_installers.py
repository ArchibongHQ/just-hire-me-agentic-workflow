#!/usr/bin/env python3
"""Build installers for Windows, macOS and Linux, honestly labelled.

The host platform gets a real built bundle. The other platforms get
their installer script, labelled script-only-unverified in the
manifest, because claiming a Windows or macOS build from a Linux
host would be a lie. CI proves the test suite on Windows and Ubuntu;
a person still runs each installer once on its own platform before
that label comes off.

Usage: python3 tools/build_installers.py [--out dist] [--version X]
"""
import argparse
import hashlib
import json
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = (
    "ui", "mcp-server", "state", "pipeline", "discovery", "scoring",
    "writing", "providers", "jaw_platform", "tools", "export",
    "conformance", "skills", "autostart", "packaging", "docs",
    "README.md", "LICENSE", "RULEBOOK.md", "AGENT-MANUAL.md",
    "ACTION-API.md", "PACKAGING-PLAN.md", "writing_gate.py",
)
EXCLUDE_PARTS = {".git", "__pycache__", "dist", "node_modules"}
EXCLUDE_SUFFIXES = (".db", ".sqlite", ".pyc")


def _host_platform():
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "macos"
    if sys.platform.startswith("win"):
        return "windows"
    return sys.platform


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _bundle_filter(info):
    parts = set(Path(info.name).parts)
    if parts & EXCLUDE_PARTS:
        return None
    if info.name.endswith(EXCLUDE_SUFFIXES):
        return None
    if Path(info.name).name.startswith(".env"):
        return None
    return info


def build(out_dir, version="dev", root=None):
    root = Path(root or ROOT)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    host = _host_platform()
    scripts = {
        "linux": "install-linux.sh",
        "macos": "install-macos.sh",
        "windows": "install-windows.ps1",
    }
    artifacts = []
    for platform_name, script in scripts.items():
        source = root / "packaging" / script
        text = source.read_text(encoding="utf-8").replace(
            "__VERSION__", version)
        if platform_name == host and platform_name == "linux":
            name = f"just-hire-me-{version}-linux.tar.gz"
            target = out_dir / name
            staged = out_dir / "install-linux.sh"
            staged.write_text(text, encoding="utf-8")
            with tarfile.open(target, "w:gz") as bundle:
                for item in INCLUDE:
                    path = root / item
                    if path.exists():
                        bundle.add(path, arcname=item,
                                   filter=_bundle_filter)
                bundle.add(staged, arcname="install-linux.sh")
            staged.unlink()
            status = "built"
            note = ("Built and checksummed on a Linux host. "
                    "Extract, then run ./install-linux.sh")
        elif platform_name == host:
            # A native bundle builder for this host is not wired yet;
            # ship the script and say so.
            name = f"just-hire-me-{version}-{script}"
            target = out_dir / name
            target.write_text(text, encoding="utf-8")
            status = "script-only-unverified"
            note = ("Installer script only. Run it once on this "
                    "platform and record the result before calling "
                    "it proven.")
        else:
            name = f"just-hire-me-{version}-{script}"
            target = out_dir / name
            target.write_text(text, encoding="utf-8")
            status = "script-only-unverified"
            note = (f"Built on a {host} host, so this "
                    f"{platform_name} installer is script-only and "
                    "unverified until run on "
                    f"{platform_name}.")
        artifacts.append({
            "platform": platform_name, "file": name,
            "status": status, "sha256": _sha256(target),
            "size_bytes": target.stat().st_size, "note": note,
        })
    manifest = {"version": version, "built_on": host,
                "artifacts": artifacts}
    (out_dir / "installers-manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")
    sums = "\n".join(
        f"{row['sha256']}  {row['file']}  # {row['platform']} "
        f"{row['status']}" for row in artifacts) + "\n"
    (out_dir / "SHA256SUMS.txt").write_text(sums, encoding="utf-8")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--version", default="dev")
    args = parser.parse_args(argv)
    manifest = build(Path(args.out), version=args.version)
    for row in manifest["artifacts"]:
        print(f"{row['platform']}: {row['file']} "
              f"[{row['status']}] sha256 {row['sha256'][:12]}...")
    print(f"Manifest: {Path(args.out) / 'installers-manifest.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
