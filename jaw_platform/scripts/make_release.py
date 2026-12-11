#!/usr/bin/env python3
"""Generate release manifest.json + checksums.txt for a package tree.

Usage: python3 jaw_platform/scripts/make_release.py --root . --version 0.3.0
Verify: python3 jaw_platform/scripts/make_release.py --root . --verify
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from jaw_platform.release import verify_manifest, write_release_files  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    parser.add_argument("--version", default="")
    parser.add_argument("--out", default="")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root)
    if args.verify:
        manifest = json.loads(
            (root / "manifest.json").read_text(encoding="utf-8"))
        result = verify_manifest(root, manifest)
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if not args.version:
        parser.error("--version is required unless --verify")
    result = write_release_files(root, args.version,
                                 out_dir=args.out or None)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
