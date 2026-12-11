"""Command line entry point. Prints JSON; never prints credentials.

Live mailbox (environment variables set, see README.md):
    python3 -m jaw_email scan --days 7
    python3 -m jaw_email confirmations --company "Example Fintech Ltd"

Offline, over fixture or exported mail:
    python3 -m jaw_email scan --mbox fixtures/alerts.mbox
    python3 -m jaw_email scan --eml fixtures/linkedin_alert.eml
"""

from __future__ import annotations

import argparse
import json
import sys

from .config import ConfigError
from .confirmations import check_confirmations_in_messages
from .imap_client import check_confirmations, scan_alerts
from .parse import load_eml_file, load_mbox, scan_messages


def _offline_messages(args):
    messages = []
    if args.mbox:
        messages.extend(load_mbox(args.mbox))
    for path in args.eml or []:
        messages.append(load_eml_file(path))
    return messages


def main(argv=None):
    parser = argparse.ArgumentParser(prog="jaw_email")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="scan job-alert emails")
    scan.add_argument("--days", type=int, default=7)
    scan.add_argument("--mbox")
    scan.add_argument("--eml", action="append")
    scan.add_argument("--include-stale", action="store_true")

    conf = sub.add_parser("confirmations",
                          help="check for application confirmations")
    conf.add_argument("--days", type=int, default=90)
    conf.add_argument("--mbox")
    conf.add_argument("--eml", action="append")
    conf.add_argument("--company", required=True)
    conf.add_argument("--title", default="")

    args = parser.parse_args(argv)
    try:
        if args.command == "scan":
            if args.mbox or args.eml:
                result = scan_messages(
                    _offline_messages(args),
                    include_stale=args.include_stale)
            else:
                result = scan_alerts(
                    days=args.days, include_stale=args.include_stale)
        else:
            query = [{"company": args.company, "title": args.title}]
            if args.mbox or args.eml:
                result = check_confirmations_in_messages(
                    _offline_messages(args), query)
            else:
                result = check_confirmations(query, days=args.days)
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
