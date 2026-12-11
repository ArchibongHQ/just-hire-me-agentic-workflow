# Export and import

Move your workflow state and settings between installs as one JSON file.

```bash
# Export from the state store:
python3 export/export_bundle.py --db state/jaw.db --out my-bundle.json

# Import into another install:
python3 export/import_bundle.py --bundle my-bundle.json --db state/jaw.db

# Plain JSON state files work too (--from-json / --to-json).
# Round-trip test with fixtures:
python3 export/test_roundtrip.py
```

## Bundle format

```json
{
  "version": 1,
  "exported_at": "ISO timestamp",
  "profile":    { "name": "", "email": "", "master_resume": "", "...": "" },
  "settings":   { "hunt_times": [], "timezone": "", "...": "" },
  "benchmark":  { "region": { "level": { "floor": 0, "target": 0 } } },
  "whitelist":  ["Associate Product Manager"],
  "blacklist":  [],
  "jobs":       [],
  "packets":    [],
  "referrals":  [],
  "tracker":    [],
  "state_extras": { }
}
```

- `benchmark` may also be a list of rows (region, level, currency,
  period, floor, target, stretch), that is the state store's shape.
- `state_extras` preserves state-store sections the bundle does not name
  (events, cursors, checklist results, scan runs), so a re-import into
  the state store loses nothing.
- `template-bundle.json` is the same shape with empty personal fields.
  Start from it, or diff against it to see the format.

## No secrets, ever

Any key whose name contains password, token, secret, credential,
api_key, cookie, session, or private_key, or `auth` as its own word
part, is stripped at any depth, on export and again on import.
The tools refuse to write or import a bundle that still contains a
secret-looking key. Email app passwords, user tokens, and API keys
never travel in a bundle. The receiving install sets its own, through
its own secure path.

The bundle still holds your own data: profile, master resume, jobs,
packets. Treat the file like your resume. Keep it private.
Never commit it to a public repo.

## Honest limit: Spaces do not move

A bundle moves state and settings. It does not move a Muse Space.
There is no mechanism that lifts one user's Space into another user's
Muse as a finished install. The receiving side recreates the Space
from the SETUP-MUSE.md spec, tabs, actions, rules in code, schedules:
and then imports the bundle to fill it. That is a rebuild plus a data
move, not a one-click install. Anyone who tells you otherwise is
selling something.

The same honesty applies in reverse: exporting from a Space means
reading its board through the action contract into this bundle shape.
Where a field cannot be read, it exports empty and is named as missing,
never invented.

## Evidence manifest (v0.4.7)

Bundles carry `submission_evidence`, an `evidence_manifest`
(counts, completeness, missing fields, content hashes) and
`dispatch_tasks`. Import restores evidence and dispatch records
keyed to their jobs, skipping any job that already holds evidence.
Evidence is immutable, so a replace import refuses while evidence
exists; merge import is the path.
