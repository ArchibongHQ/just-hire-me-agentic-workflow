#!/usr/bin/env python3
"""Doctor: is this install healthy, in plain language?

Checks Python, the database (integrity, schema version, proof
ledger FTS, immutable transition log triggers), provider routing
against the allowlist, alert backlog and disk space. Environment
secrets are reported as present or absent only; a secret value is
never printed, logged or included in the JSON report.

Usage: python3 tools/doctor.py [--json] [--db PATH]
Exit code 0 when no check fails (warnings allowed), 1 on a failure.
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "state"))


def run_doctor(db_path=None, env=None):
    env = os.environ if env is None else env
    checks = []

    def add(name, status, detail):
        checks.append({"name": name, "status": status,
                       "detail": detail})

    version = sys.version_info
    add("python",
        "pass" if version >= (3, 11) else "fail",
        f"Python {version.major}.{version.minor}.{version.micro}"
        + ("" if version >= (3, 11)
           else "; 3.11 or newer is required"))

    store = None
    try:
        from jaw_state import Store
        store = Store(db_path or env.get("JAW_DB_PATH") or None)
        schema = store.init_db()
        conn = sqlite3.connect(store.path)
        try:
            integrity = conn.execute(
                "PRAGMA integrity_check").fetchone()[0]
            tables = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            triggers = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'")}
        finally:
            conn.close()
        add("database",
            "pass" if integrity == "ok" else "fail",
            f"integrity {integrity}, schema version {schema}, "
            f"{len(tables)} tables")
        add("transition_log",
            "pass" if {"transition_log_no_update",
                       "transition_log_no_delete"} <= triggers
            and "transition_log" in tables else "fail",
            "immutable transition log present with update and "
            "delete refused"
            if "transition_log" in tables else
            "transition_log table missing; run any command once to "
            "apply migrations")
        add("proof_ledger_fts",
            "pass" if "claim_fts" in tables else "warn",
            "claim full-text index present"
            if "claim_fts" in tables else
            "claim_fts missing; ledger search falls back to scans")
    except Exception as exc:  # doctor reports, never crashes
        add("database", "fail", f"could not open database: {exc}")
        add("transition_log", "fail", "not checked; database failed")
        add("proof_ledger_fts", "warn", "not checked; database failed")

    try:
        from jaw_platform import instrument
        config = {}
        if store is not None:
            config = store.get_setting("provider_routing", {}) or {}
        view = instrument.provider_routing_view(
            config=config,
            configured={"ollama": bool(env.get("OLLAMA_HOST"))})
        add("provider_routing",
            "pass" if not view["errors"] else "warn",
            view["banner"]
            + ((" " + " ".join(view["errors"]))
               if view["errors"] else ""))
    except Exception as exc:
        add("provider_routing", "fail", f"routing check failed: {exc}")

    # Presence booleans only. Values never enter the report.
    add("user_token",
        "pass" if env.get("JAW_USER_TOKEN") else "warn",
        "JAW_USER_TOKEN is set (value not shown); changes and the "
        "live stream can unlock"
        if env.get("JAW_USER_TOKEN") else
        "JAW_USER_TOKEN is not set; pages are read-only and the "
        "live stream stays off")

    if store is not None:
        try:
            report = store.notification_report()
            pending = report.get("pending_due", 0)
            add("alert_backlog",
                "pass" if not pending else "warn",
                f"{pending} submission alert(s) due; "
                f"{report.get('sent', 0)} sent, "
                f"{report.get('suppressed', 0)} suppressed")
        except Exception as exc:
            add("alert_backlog", "warn", f"not checked: {exc}")
        store.close()

    try:
        free = shutil.disk_usage(str(ROOT)).free
        add("disk_space",
            "pass" if free > 200 * 1024 * 1024 else "warn",
            f"{free // (1024 * 1024)} MB free where the app lives")
    except Exception as exc:
        add("disk_space", "warn", f"not checked: {exc}")

    ok = all(check["status"] != "fail" for check in checks)
    return {"ok": ok, "checks": checks,
            "secrets_rendered": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON")
    parser.add_argument("--db", default=None,
                        help="database path (default JAW_DB_PATH)")
    args = parser.parse_args(argv)
    report = run_doctor(db_path=args.db)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for check in report["checks"]:
            mark = {"pass": "OK  ", "warn": "WARN",
                    "fail": "FAIL"}[check["status"]]
            print(f"[{mark}] {check['name']}: {check['detail']}")
        print("Doctor: " + ("healthy." if report["ok"]
                            else "problems above need fixing."))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
