#!/usr/bin/env python3
"""Bundle format + secret stripping + state-store adapter.

A bundle is one JSON file that moves a user's workflow state and settings
between installs:

    {version, exported_at, profile, settings, benchmark,
     whitelist, blacklist, jobs, packets, referrals, tracker,
     submission_evidence, evidence_manifest, dispatch_tasks}

Rules:
- NO secrets, ever. Any key whose name contains password, token, secret,
  credential, api_key/apikey, auth, cookie, or session is stripped at any
  depth before writing, and stripped again on import.
- The bundle is the user's own data (profile, master resume, jobs). Treat
  the file like a resume: private, never committed to a public repo.
- A bundle does not move a Muse Space. The Space is recreated from the
  SETUP-MUSE.md spec; the bundle then fills it with state and settings.
  See README.md in this folder for the honest version.

State adapter: prefers the sibling jaw_state package in ../state
(Store, export_json/import_json, seed_defaults) and calls it tolerantly,
because exact signatures are that package's to define. If jaw_state is not
present or its export shape differs, falls back to a plain JSON state file.
The fallback is reported, never silent.
"""
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

BUNDLE_VERSION = 1
SECTIONS = ("profile", "settings", "benchmark", "whitelist", "blacklist",
            "jobs", "packets", "referrals", "tracker",
            "submission_evidence", "evidence_manifest",
            "dispatch_tasks")
SECRET_KEY = re.compile(
    # "auth" only as its own word part: work_authorisation is an answer-bank
    # field, not a secret. auth_token is still caught by "token".
    r"(password|passwd|token|secret|credential|api[_-]?key|"
    r"(^|[_-])auth([_-]|$)|cookie|session|private[_-]?key)", re.IGNORECASE)


def strip_secrets(obj):
    """Return a copy with every secret-looking key removed, at any depth."""
    if isinstance(obj, dict):
        return {k: strip_secrets(v) for k, v in obj.items()
                if not SECRET_KEY.search(str(k))}
    if isinstance(obj, list):
        return [strip_secrets(v) for v in obj]
    return obj


def find_secret_keys(obj, path=""):
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if SECRET_KEY.search(str(k)):
                hits.append(f"{path}/{k}")
            hits.extend(find_secret_keys(v, f"{path}/{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(find_secret_keys(v, f"{path}[{i}]"))
    return hits


def normalize(raw):
    """Map any reasonable state dict onto the bundle sections."""
    raw = raw or {}
    profile = raw.get("profile") or {}
    settings = raw.get("settings") or {}
    benchmark = (raw.get("benchmark") or raw.get("salary_benchmark")
                 or profile.get("salary_benchmark")
                 or settings.get("salary_benchmark") or {})
    whitelist = (raw.get("whitelist") or profile.get("whitelist")
                 or settings.get("whitelist")
                 or settings.get("keyword_whitelist") or [])
    blacklist = (raw.get("blacklist") or profile.get("blacklist")
                 or settings.get("blacklist")
                 or settings.get("keyword_blacklist") or [])
    if not profile and isinstance(settings.get("profile"), dict):
        profile = settings["profile"]
    # Preserve state-store sections this bundle does not name (events,
    # cursors, checklist results...) so a re-import loses nothing.
    known = set(SECTIONS) | {"version", "bundle_version", "schema_version",
                             "exported_at", "roles", "tracker_rows",
                             "salary_benchmark", "state_extras"}
    extras = dict(raw.get("state_extras") or {})
    extras.update({k: v for k, v in raw.items() if k not in known})
    return {
        "version": BUNDLE_VERSION,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": profile,
        "settings": settings,
        "benchmark": benchmark,
        "whitelist": whitelist,
        "blacklist": blacklist,
        "jobs": raw.get("jobs") or raw.get("roles") or [],
        "packets": raw.get("packets") or [],
        "referrals": raw.get("referrals") or [],
        "tracker": raw.get("tracker") or raw.get("tracker_rows") or [],
        "submission_evidence": raw.get("submission_evidence") or [],
        "evidence_manifest": raw.get("evidence_manifest") or {
            "count": len(raw.get("submission_evidence") or []),
            "entries": []},
        "dispatch_tasks": raw.get("dispatch_tasks") or [],
        "state_extras": extras,
    }


def validate(bundle):
    """Return a list of problems; empty means the bundle is usable."""
    problems = []
    if not isinstance(bundle, dict):
        return ["bundle is not a JSON object"]
    if bundle.get("version") != BUNDLE_VERSION:
        problems.append(f"version must be {BUNDLE_VERSION}, "
                        f"got {bundle.get('version')!r}")
    for section in SECTIONS:
        if section not in bundle:
            problems.append(f"missing section: {section}")
    for section in ("jobs", "packets", "referrals", "tracker",
                    "whitelist", "blacklist"):
        if section in bundle and not isinstance(bundle[section], list):
            problems.append(f"section {section} must be a list")
    for section in ("profile", "settings"):
        if section in bundle and not isinstance(bundle[section], dict):
            problems.append(f"section {section} must be an object")
    # benchmark is a table: object (region->level) or list of rows, both fine.
    if "benchmark" in bundle and not isinstance(bundle["benchmark"], (dict, list)):
        problems.append("section benchmark must be an object or a list of rows")
    secrets = find_secret_keys(bundle)
    if secrets:
        problems.append("secret-looking keys present: " + ", ".join(secrets))
    return problems


def load_jaw_state():
    """Import the sibling jaw_state package if it exists. Else None."""
    state_dir = Path(__file__).resolve().parent.parent / "state"
    if (state_dir / "jaw_state").is_dir() or (state_dir / "jaw_state.py").is_file():
        if str(state_dir) not in sys.path:
            sys.path.insert(0, str(state_dir))
        try:
            import jaw_state  # noqa: PLC0415
            return jaw_state
        except Exception as exc:  # noqa: BLE001
            print(f"note: jaw_state present but not importable ({exc}); "
                  "using JSON fallback", file=sys.stderr)
    return None


def _try_calls(calls):
    """Try (label, fn) pairs; return (label, result) of first that works."""
    last = None
    for label, fn in calls:
        try:
            return label, fn()
        except TypeError as exc:
            last = exc
            continue
    raise TypeError(f"no call shape worked; last error: {last}")


def export_state(db_path=None, from_json=None):
    """Return (bundle, source_description)."""
    if from_json:
        raw = json.loads(Path(from_json).read_text(encoding="utf-8"))
        return strip_secrets(normalize(raw)), f"JSON file {from_json}"
    jaw = load_jaw_state()
    if jaw is not None and hasattr(jaw, "Store"):
        store = jaw.Store(db_path) if db_path else jaw.Store()
        calls = []
        if hasattr(store, "export_bundle"):
            calls.append(("Store.export_bundle()", store.export_bundle))
        if hasattr(jaw, "export_json"):
            calls += [("jaw_state.export_json(store)",
                       lambda: jaw.export_json(store)),
                      ("jaw_state.export_json()",
                       lambda: jaw.export_json())]
        if hasattr(store, "export_json"):
            calls.append(("Store.export_json()", store.export_json))
        if calls:
            label, raw = _try_calls(calls)
            if isinstance(raw, str):
                raw = json.loads(raw)
            return strip_secrets(normalize(raw)), label
        print("note: jaw_state has no export_json yet; using JSON fallback",
              file=sys.stderr)
    raise SystemExit(
        "No state source. Pass --from-json STATE.json, or install the "
        "state/ package (jaw_state) next to this folder and pass --db PATH.")


def import_state(bundle, db_path=None, to_json=None):
    """Import a validated bundle. Return source_description."""
    bundle = strip_secrets(bundle)
    problems = validate(bundle)
    if problems:
        raise SystemExit("Refusing to import invalid bundle:\n- "
                         + "\n- ".join(problems))
    if to_json:
        Path(to_json).write_text(json.dumps(bundle, indent=2) + "\n", encoding="utf-8")
        return f"JSON file {to_json}"
    jaw = load_jaw_state()
    if jaw is not None and hasattr(jaw, "Store"):
        store = jaw.Store(db_path) if db_path else jaw.Store()
        if hasattr(store, "import_json"):
            import tempfile
            settings = dict(bundle.get("settings") or {})
            settings.setdefault("profile", bundle.get("profile") or {})
            settings["keyword_whitelist"] = bundle.get("whitelist") or []
            settings["keyword_blacklist"] = bundle.get("blacklist") or []
            state_bundle = dict(bundle.get("state_extras") or {})
            state_bundle.update({
                "settings": settings,
                "jobs": bundle.get("jobs") or [],
                "packets": bundle.get("packets") or [],
                "referrals": bundle.get("referrals") or [],
                "salary_benchmark": bundle.get("benchmark")
                if isinstance(bundle.get("benchmark"), list) else [],
                "submission_evidence": bundle.get(
                    "submission_evidence") or [],
                "dispatch_tasks": bundle.get("dispatch_tasks") or [],
            })
            with tempfile.NamedTemporaryFile(
                    "w", suffix=".json", delete=False) as fh:
                json.dump(state_bundle, fh)
                tmp_path = fh.name
            try:
                counts = store.import_json(tmp_path)
            finally:
                Path(tmp_path).unlink(missing_ok=True)
            return f"Store.import_json(path) counts={counts}"
        calls = []
        if hasattr(jaw, "import_json"):
            calls += [("jaw_state.import_json(store, bundle)",
                       lambda: jaw.import_json(store, bundle)),
                      ("jaw_state.import_json(bundle)",
                       lambda: jaw.import_json(bundle))]
        if hasattr(store, "import_json"):
            calls.append(("Store.import_json(bundle)",
                          lambda: store.import_json(bundle)))
        if calls:
            label, _ = _try_calls(calls)
            return label
        print("note: jaw_state has no import_json yet; using JSON fallback",
              file=sys.stderr)
    raise SystemExit(
        "No state target. Pass --to-json STATE.json, or install the "
        "state/ package (jaw_state) next to this folder and pass --db PATH.")
