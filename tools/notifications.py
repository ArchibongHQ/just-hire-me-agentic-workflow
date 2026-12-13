#!/usr/bin/env python3
"""Drain the submission-alert outbox from the command line.

Agent-agnostic: any agent, cron job or plain script can run this.
Every successful submission queues one alert. The agent sends each
alert promptly in chat, one message per submission with its tracker
link, then marks it sent. This tool is the same drain without MCP.

Usage:
    python3 tools/notifications.py list [--include-deferred] [--json]
    python3 tools/notifications.py drain [--json]
    python3 tools/notifications.py mark-sent <notification_id>
    python3 tools/notifications.py send-webhook [--timeout 10]
    python3 tools/notifications.py settings [--json]

list and drain print the alerts due now, oldest first. drain is the
after-every-submission-batch step: it prints each formatted alert
ready to send, and the mark-sent command to run once the user has
it. Nothing is marked sent by listing or draining; only mark-sent
(or a webhook the receiver accepted) clears a row, so an alert is
never lost between printing and sending. Quiet hours defer alerts
until the window ends. A failed webhook stays pending with its
attempt counted, ready for the next run.

The database comes from --db or JAW_DB_PATH, like the rest of the
workflow.
"""

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "state"))

from jaw_state import Store  # noqa: E402


def _summary(row):
    payload = row.get("payload") or {}
    return {
        "id": row["id"], "evidence_id": row.get("evidence_id"),
        "job_id": row.get("job_id"), "status": row["status"],
        "channel": row["channel"],
        "tracker_url": payload.get("tracker_url"),
        "message": payload.get("message"),
        "deferred_until": row.get("deferred_until"),
        "attempts": row.get("attempts"),
        "last_error": row.get("last_error"),
    }


def _print_alerts(rows, as_json):
    if as_json:
        print(json.dumps([_summary(row) for row in rows], indent=2))
        return
    if not rows:
        print("No submission alerts are waiting.")
        return
    for row in rows:
        print(f"--- notification {row['id']} "
              f"(job {row['job_id']}, evidence {row['evidence_id']})")
        print((row.get("payload") or {}).get("message") or "")
        print(f"After sending, run: python3 tools/notifications.py "
              f"mark-sent {row['id']}")
        print()


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError, OSError):
        pass
    parser = argparse.ArgumentParser(
        description="Drain the submission-alert outbox.")
    parser.add_argument("--db", default=None,
                        help="database path (default JAW_DB_PATH)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("list", "drain"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--include-deferred", action="store_true",
                         help="also show alerts held by quiet hours")
        cmd.add_argument("--json", action="store_true")
    mark = sub.add_parser("mark-sent")
    mark.add_argument("notification_id", type=int)
    mark.add_argument("--channel", choices=("agent_chat", "webhook"),
                      default=None)
    hook = sub.add_parser("send-webhook")
    hook.add_argument("--timeout", type=float, default=10)
    hook.add_argument("--json", action="store_true")
    settings = sub.add_parser("settings")
    settings.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    store = Store(args.db or os.environ.get("JAW_DB_PATH") or None)
    try:
        if args.command in ("list", "drain"):
            rows = store.list_pending_notifications(
                include_deferred=args.include_deferred)
            _print_alerts(rows, args.json)
            return 0
        if args.command == "mark-sent":
            try:
                row = store.mark_notification_sent(
                    args.notification_id, channel=args.channel)
            except (KeyError, ValueError) as exc:
                print(f"Refused: {exc}", file=sys.stderr)
                return 1
            print(f"Notification {row['id']} marked sent "
                  f"({row['channel']}).")
            return 0
        if args.command == "send-webhook":
            rows = store.list_pending_notifications()
            results = []
            failed = 0
            for row in rows:
                result = store.attempt_webhook_delivery(
                    row["id"], timeout=args.timeout)
                results.append({
                    "id": row["id"], "ok": result["ok"],
                    "error": result.get("error")})
                if not result["ok"]:
                    failed += 1
            if args.json:
                print(json.dumps(results, indent=2))
            elif not rows:
                print("No submission alerts are waiting.")
            else:
                for entry in results:
                    state = "sent" if entry["ok"] else \
                        f"still pending ({entry['error']})"
                    print(f"Notification {entry['id']}: {state}.")
            return 1 if failed else 0
        if args.command == "settings":
            report = store.notification_report()
            if args.json:
                print(json.dumps(report, indent=2))
            else:
                saved = report["settings"]
                print(f"Submission alerts: "
                      f"{'ON' if saved['enabled'] else 'OFF'}, "
                      f"channel {saved['channel']}, timezone "
                      f"{saved['timezone']}, tracker "
                      f"{saved['tracker_base_url']}.")
                print(f"Outbox: {report['counts']}; "
                      f"{report['pending_due']} due now.")
            return 0
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
