"""Prune packet working files older than 90 days. Evidence permanent.

Working files (the CV copy and cover letter written for the runner)
live in packet-files/job-<id>-packet-<id>/. After 90 days they are
deleted. Submission evidence rows in the database are never touched:
they are the permanent record. Every prune is logged as an event,
and a size warning fires past the threshold (500 MB default).

    python3 tools/prune_packets.py            # prune when due paths
    python3 tools/prune_packets.py --dry-run  # report only
"""
import os
import re
import shutil
import sys
import time
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
MAX_AGE_DAYS = 90
SIZE_WARN_BYTES = 500 * 1024 * 1024
_PACKET_FOLDER = re.compile(r"^job-\d+-packet-\d+$")


def default_packet_dir():
    return Path(os.environ.get("JAW_PACKET_DIR")
                or PACKAGE / "mcp-server" / "packet-files")


def packet_dir_size(base):
    base = Path(base)
    if not base.exists():
        return 0
    return sum(p.stat().st_size for p in base.rglob("*") if p.is_file())


def prune_packet_files(base, store=None, max_age_days=MAX_AGE_DAYS,
                       size_warn_bytes=SIZE_WARN_BYTES, dry_run=False,
                       now=None):
    base = Path(base)
    now = now or time.time()
    cutoff = now - max_age_days * 86400
    pruned, freed = [], 0
    if base.exists():
        for folder in sorted(base.iterdir()):
            if not folder.is_dir() or not _PACKET_FOLDER.match(folder.name):
                continue
            newest = max([folder.stat().st_mtime]
                         + [p.stat().st_mtime for p in folder.rglob("*")])
            if newest < cutoff:
                freed += packet_dir_size(folder)
                pruned.append(folder.name)
                if not dry_run:
                    shutil.rmtree(folder)
    size = packet_dir_size(base)
    result = {"pruned": pruned, "freed_bytes": freed,
              "size_bytes": size,
              "size_warning": size > size_warn_bytes,
              "dry_run": dry_run}
    if store is not None and not dry_run:
        store.add_event(
            "packet_prune",
            f"Pruned {len(pruned)} packet working folder(s) older "
            f"than {max_age_days} days, freed {freed} bytes. "
            f"Evidence rows untouched. Packet folder now {size} bytes"
            + (" (size warning: past threshold)." 
               if result["size_warning"] else "."))
    return result


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sys.path.insert(0, str(PACKAGE / "state"))
    from jaw_state.store import Store
    db_path = os.environ.get("JAW_DB_PATH") or str(PACKAGE / "jaw.db")
    store = Store(db_path)
    result = prune_packet_files(default_packet_dir(), store=store,
                                dry_run="--dry-run" in argv)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
