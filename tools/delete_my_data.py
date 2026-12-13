"""Privacy delete path: erase local workflow data, typed confirmation.

Deletes the database and sidecars, backups, packet working files and
jaw.env beside the package or database. Nothing else is touched.
Requires the exact typed confirmation; anything else deletes
nothing. A report lists every path removed and bytes freed.

    python3 tools/delete_my_data.py --confirm "DELETE MY DATA"
"""
import shutil
import sys
from pathlib import Path

CONFIRMATION = "DELETE MY DATA"
PACKAGE = Path(__file__).resolve().parent.parent
_TARGETS = ("jaw.db", "jaw.db-wal", "jaw.db-shm", "jaw.env", ".env",
            "backups", "packet-files")


def _size(path):
    if path.is_dir():
        return sum(p.stat().st_size for p in path.rglob("*")
                   if p.is_file())
    return path.stat().st_size if path.exists() else 0


def delete_my_data(root, confirmation=""):
    root = Path(root)
    if confirmation != CONFIRMATION:
        return {"deleted": False, "removed": [], "bytes_freed": 0,
                "reason": f'type exactly "{CONFIRMATION}" to delete'}
    removed, freed = [], 0
    for name in _TARGETS:
        target = root / name
        if not target.exists():
            continue
        freed += _size(target)
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
        removed.append(str(target))
    # MCP packet-files live beside the server too.
    nested = root / "mcp-server" / "packet-files"
    if nested.exists():
        freed += _size(nested)
        shutil.rmtree(nested)
        removed.append(str(nested))
    return {"deleted": True, "removed": removed, "bytes_freed": freed,
            "note": "Local workflow data erased. Copies outside this "
                    "folder, if any, are yours to delete."}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    confirmation = ""
    if "--confirm" in argv:
        idx = argv.index("--confirm")
        confirmation = argv[idx + 1] if idx + 1 < len(argv) else ""
    report = delete_my_data(PACKAGE, confirmation=confirmation)
    print(report)
    return 0 if report["deleted"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
