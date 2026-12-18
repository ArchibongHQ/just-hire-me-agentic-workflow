#!/usr/bin/env python3
"""Build and validate an employer seed list (row 14).

Offline by design. Building merges one or more JSON or CSV seed
files into one sorted, de-duplicated JSON list. Validating parses
the list, expands it to fetchable sources, and reports counts by
ATS. Neither command touches the network and neither guesses a
board token: a seed without its explicit token fails validation
with the entry named.

Usage:
    python3 tools/seed_list.py build in.csv more.json -o seeds.json
    python3 tools/seed_list.py validate seeds.json
    python3 tools/seed_list.py validate seeds.json --json
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from discovery.seeds import SeedError, expand_to_sources, load_seeds


def _report(seeds):
    sources = expand_to_sources(seeds)
    return {
        "seeds": len(seeds),
        "fetchable": len(sources),
        "manual": len(seeds) - len(sources),
        "by_ats": dict(sorted(Counter(s.ats for s in seeds).items())),
        "instance_ids": [s["instance_id"] for s in sources],
    }


def build(inputs, output):
    """Merge seed files into one validated JSON list. Returns report."""
    merged = []
    for path in inputs:
        merged.extend(seed.to_dict() for seed in load_seeds(path))
    # Re-parse the merged list so duplicates across files fail here,
    # before anything is written.
    from discovery.seeds import parse_seeds
    seeds = parse_seeds(merged)
    payload = [seed.to_dict() for seed in seeds]
    Path(output).write_text(
        json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return _report(seeds)


def validate(path):
    """Validate one seed file offline. Returns the report dict."""
    return _report(load_seeds(path))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build", help="merge seed files")
    build_parser.add_argument("inputs", nargs="+")
    build_parser.add_argument("-o", "--output", required=True)
    validate_parser = sub.add_parser("validate", help="validate offline")
    validate_parser.add_argument("input")
    validate_parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            report = build(args.inputs, args.output)
            print(f"built {args.output}: {report['seeds']} seeds, "
                  f"{report['fetchable']} fetchable, "
                  f"{report['manual']} manual")
        else:
            report = validate(args.input)
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                print(f"valid: {report['seeds']} seeds, "
                      f"{report['fetchable']} fetchable, "
                      f"{report['manual']} manual, "
                      f"by ATS {report['by_ats']}")
    except (SeedError, OSError, ValueError) as exc:
        print(f"seed list error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
