"""Lock secret files to the current user only (option A).

jaw.env and .env can hold the approval token. On POSIX that means
mode 600. On Windows it means an ACL with inheritance removed and
full control for the current user only, applied with icacls. The
installers run this; run it by hand any time:

    python3 tools/lock_secrets.py            # lock known secret files
    python3 tools/lock_secrets.py --check    # report only

Token rotation procedure lives in Settings on the board. Never paste
a token into chat, a commit, or a screenshot.
"""
import os
import stat
import subprocess
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
SECRET_NAMES = ("jaw.env", ".env")


def windows_acl_command(path, username):
    return (f'icacls "{path}" /inheritance:r '
            f'/grant:r "{username}:F"')


def lock_secret_file(path):
    path = Path(path)
    if not path.exists():
        return {"path": str(path), "exists": False, "locked": False}
    if os.name == "nt":
        username = os.environ.get("USERNAME", "")
        result = subprocess.run(
            windows_acl_command(str(path), username),
            shell=True, capture_output=True, text=True)
        return {"path": str(path), "exists": True,
                "locked": result.returncode == 0,
                "detail": (result.stdout or result.stderr).strip()}
    os.chmod(path, 0o600)
    return {"path": str(path), "exists": True, "locked": True,
            "mode": oct(stat.S_IMODE(path.stat().st_mode))}


def check_secret_files(paths):
    report = []
    for path in paths:
        path = Path(path)
        if not path.exists():
            report.append({"path": str(path), "exists": False,
                           "owner_only": False})
            continue
        if os.name == "nt":
            # ACL inspection needs icacls output parsing per locale;
            # report existence and let lock verify by applying.
            report.append({"path": str(path), "exists": True,
                           "owner_only": None})
        else:
            mode = stat.S_IMODE(path.stat().st_mode)
            report.append({"path": str(path), "exists": True,
                           "owner_only": mode & 0o077 == 0,
                           "mode": oct(mode)})
    return report


def known_secret_files():
    folders = [PACKAGE, Path.home()]
    db = os.environ.get("JAW_DB_PATH")
    if db:
        folders.append(Path(db).expanduser().parent)
    found = []
    for folder in folders:
        for name in SECRET_NAMES:
            candidate = folder / name
            if candidate.exists() and candidate not in found:
                found.append(candidate)
    return found


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    files = known_secret_files()
    if not files:
        print("No jaw.env or .env found beside the package, home or "
              "database. Nothing to lock.")
        return 0
    if "--check" in argv:
        for row in check_secret_files(files):
            print(row)
        return 0
    for path in files:
        print(lock_secret_file(path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
