"""Nightly local backup: keep 14, weekly vacuum, restore tested.

Backups are consistent SQLite copies (VACUUM INTO) in a backups folder
beside the database, owner-readable only. Nothing uploads anywhere:
local only, by design. Run nightly from cron, Task Scheduler or
launchd, or let the autostart supervisor run backup_if_due at start:

    python3 tools/backup.py            # backup if due, vacuum if due
    python3 tools/backup.py --force    # backup now
    python3 tools/backup.py --restore backups/jaw-backup-YYYY-MM-DD.db
"""
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

KEEP = 14
PACKAGE = Path(__file__).resolve().parent.parent


def make_backup(db_path, backup_dir, now=None):
    now = now or datetime.now(timezone.utc)
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    target = backup_dir / f"jaw-backup-{now.date().isoformat()}.db"
    if target.exists():
        target.unlink()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("VACUUM INTO ?", (str(target),))
    finally:
        conn.close()
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass  # Windows ACLs are handled by the install scripts
    return target


def rotate(backup_dir, keep=KEEP):
    files = sorted(Path(backup_dir).glob("jaw-backup-*.db"))
    removed = []
    for stale in files[:-keep] if keep else files:
        stale.unlink()
        removed.append(stale)
    return removed


def restore_backup(backup_path, dest_path):
    """Copy a backup into place after proving it is a sound database."""
    conn = sqlite3.connect(f"file:{backup_path}?mode=ro", uri=True)
    try:
        verdict = conn.execute("PRAGMA integrity_check").fetchone()[0]
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
    finally:
        conn.close()
    if verdict != "ok":
        return {"ok": False, "integrity": verdict}
    dest = Path(dest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(backup_path, dest)
    return {"ok": True, "integrity": verdict, "tables": tables,
            "restored_to": str(dest)}


def _due(store, key, now, days):
    last = store.get_setting(key, "") or ""
    try:
        last_at = datetime.fromisoformat(str(last))
    except ValueError:
        return True
    if last_at.tzinfo is None:
        last_at = last_at.replace(tzinfo=timezone.utc)
    return (now - last_at).days >= days


def backup_if_due(store, now=None, backup_dir=None):
    now = now or datetime.now(timezone.utc)
    if not _due(store, "last_backup_at", now, days=1):
        return {"ran": False, "reason": "not_due"}
    folder = Path(backup_dir) if backup_dir else \
        Path(store.path).expanduser().parent / "backups"
    target = make_backup(store.path, folder, now=now)
    removed = rotate(folder)
    store.set_setting("last_backup_at", now.isoformat())
    store.add_event("backup", f"Nightly backup written: {target.name} "
                              f"({len(removed)} old backup(s) rotated).")
    return {"ran": True, "path": str(target), "rotated": len(removed)}


def vacuum_if_due(store, now=None):
    now = now or datetime.now(timezone.utc)
    if not _due(store, "last_vacuum_at", now, days=7):
        return {"ran": False, "reason": "not_due"}
    conn = sqlite3.connect(str(store.path))
    try:
        conn.execute("VACUUM")
    finally:
        conn.close()
    store.set_setting("last_vacuum_at", now.isoformat())
    store.add_event("vacuum", "Weekly database vacuum done.")
    return {"ran": True}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sys.path.insert(0, str(PACKAGE / "state"))
    from jaw_state.store import Store
    db_path = os.environ.get("JAW_DB_PATH") or str(PACKAGE / "jaw.db")
    if "--restore" in argv:
        source = argv[argv.index("--restore") + 1]
        result = restore_backup(source, db_path)
        print(result)
        return 0 if result["ok"] else 1
    store = Store(db_path)
    if "--force" in argv:
        store.set_setting("last_backup_at", "")
    print(backup_if_due(store))
    print(vacuum_if_due(store))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
