#!/usr/bin/env python3
"""Daily self-improvement loop from the command line.

Agent-agnostic: any agent, cron job or plain script can run this.
The loop measures the funnel, triages blockers by frequency times
impact, audits filter decisions against the user's own approvals
and skips, and proposes changes. Safe fixes (config thresholds
inside documented bounds, allow-listed parser rules) apply only
with --apply-fixes on the run command. Approval rules, the
automatic-applications toggle and the 16-item checklist are never
changed here. See ../SELF-IMPROVE.md.

Usage:
    python3 tools/self_improve.py report [--json]
    python3 tools/self_improve.py run [--apply-fixes] [--json]
    python3 tools/self_improve.py calibrate [--json]
    python3 tools/self_improve.py audit [--json]

report and audit change nothing except one outcomes-log line for
run. The database comes from --db or JAW_DB_PATH, like the rest of
the workflow. Exit code 0 means the pass ran; the one-line log says
whether anything needs the user.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "state"))

from jaw_state import Store  # noqa: E402
from self_improve import (audit_filter_decisions,  # noqa: E402
                          calibrate_fit_threshold, collect_metrics,
                          run_daily, triage_blockers)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass
    parser = argparse.ArgumentParser(
        description="Daily self-improvement loop.")
    parser.add_argument("--db", default=None,
                        help="database path (default JAW_DB_PATH)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("report", "calibrate", "audit"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--json", action="store_true")
    run = sub.add_parser("run")
    run.add_argument("--apply-fixes", action="store_true",
                     help="apply safe fixes inside documented bounds")
    run.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    store = Store(args.db or os.environ.get("JAW_DB_PATH") or None)
    try:
        if args.command == "report":
            metrics = collect_metrics(store)
            result = {"metrics": metrics,
                      "blocker_triage": triage_blockers(metrics)}
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"Roles: {metrics['discovery']['total_jobs']}, "
                      f"filtered: "
                      f"{metrics['filter_decisions']['filtered']}, "
                      f"applied: {metrics['submissions']['applied']}")
                for row in result["blocker_triage"]:
                    print(f"Blocker {row['blocker']}: "
                          f"{row['frequency']} x impact "
                          f"{row['impact']} = {row['score']}")
            return 0
        if args.command == "calibrate":
            result = calibrate_fit_threshold(store)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"Calibration: {result['status']}. "
                      f"{result.get('detail', '')}")
            return 0
        if args.command == "audit":
            result = audit_filter_decisions(store)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"False-filter labels: "
                      f"{result['false_filter_labels']}, skip-in-fit "
                      f"labels: {result['skip_in_fit_labels']}, "
                      f"filtered-unclear risks: "
                      f"{len(result['filtered_unclear_risks'])}")
            return 0
        report = run_daily(store, apply_fixes=args.apply_fixes)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            print(report["report_markdown"])
            print(report["one_line_log"])
        return 0
    finally:
        close = getattr(store, "close", None)
        if callable(close):
            close()


if __name__ == "__main__":
    raise SystemExit(main())
