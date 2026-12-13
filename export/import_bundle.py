#!/usr/bin/env python3
"""Import a JSON bundle into workflow state.

  python3 import_bundle.py --bundle my-bundle.json --db ../state/jaw.db
  python3 import_bundle.py --bundle my-bundle.json --to-json state.json

Validates first, strips any secret-looking keys, and refuses an invalid
bundle. Importing replaces/merges according to the state store's own
import_json semantics, check its docs before importing over live data.
Take an export of the target first if it holds anything you care about.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bundle import import_state, strip_secrets, validate  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, help="bundle file to import")
    parser.add_argument("--db", help="state store database path (jaw_state)")
    parser.add_argument("--to-json", help="plain JSON state file instead")
    args = parser.parse_args()

    bundle = strip_secrets(json.loads(Path(args.bundle).read_text(encoding="utf-8")))
    problems = validate(bundle)
    if problems:
        raise SystemExit("Refusing to import invalid bundle:\n- "
                         + "\n- ".join(problems))
    target = import_state(bundle, db_path=args.db, to_json=args.to_json)
    counts = {k: len(bundle[k]) for k in
              ("jobs", "packets", "referrals", "tracker",
               "whitelist", "blacklist")}
    print(f"Imported {args.bundle} into {target}. Counts: {counts}.")


if __name__ == "__main__":
    main()
