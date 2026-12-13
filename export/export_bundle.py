#!/usr/bin/env python3
"""Export workflow state + settings to a secret-free JSON bundle.

  python3 export_bundle.py --db ../state/jaw.db --out my-bundle.json
  python3 export_bundle.py --from-json state.json --out my-bundle.json

The bundle holds your own data (profile, master resume, jobs). Keep it
private. Secrets are stripped by key name at any depth; the tool refuses
to write a bundle that still contains a secret-looking key.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bundle import export_state, validate  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", help="state store database path (jaw_state)")
    parser.add_argument("--from-json", help="plain JSON state file instead")
    parser.add_argument("--out", required=True, help="bundle file to write")
    args = parser.parse_args()

    bundle, source = export_state(db_path=args.db, from_json=args.from_json)
    problems = validate(bundle)
    if problems:
        raise SystemExit("Refusing to write invalid bundle:\n- "
                         + "\n- ".join(problems))
    Path(args.out).write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
    counts = {k: len(bundle[k]) for k in
              ("jobs", "packets", "referrals", "tracker",
               "whitelist", "blacklist")}
    print(f"Wrote {args.out} from {source}. Counts: {counts}. "
          "No secret keys present. Keep this file private.")


if __name__ == "__main__":
    main()
