#!/usr/bin/env python3
"""One-command local launcher (the desktop-binary substitute).

Usage:
  python3 jaw_platform/scripts/launch.py            # start the local UI
  python3 jaw_platform/scripts/launch.py --check    # readiness only
  python3 jaw_platform/scripts/launch.py --port 8765 --mcp

Starts the existing UI server (and optionally prints the MCP command).
Binds localhost through the UI's own defaults. It never sets, prints,
or stores the user token: it only reports whether one is present in
the environment. Ctrl-C stops the UI.
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]


def readiness(root=PACKAGE_ROOT, env=None):
    env = os.environ if env is None else env
    root = Path(root)
    checks = [
        {"name": "Python 3.10+", "ok": sys.version_info >= (3, 10),
         "blocking": True, "detail": sys.version.split()[0]},
        {"name": "UI server", "ok": (root / "ui" / "server.py").is_file(),
         "blocking": True, "detail": "ui/server.py"},
        {"name": "MCP server",
         "ok": (root / "mcp-server" / "server.py").is_file(),
         "blocking": False, "detail": "mcp-server/server.py"},
        {"name": "State store",
         "ok": (root / "state" / "jaw_state").is_dir(),
         "blocking": True, "detail": "state/jaw_state"},
        {"name": "User token", "ok": bool(env.get("JAW_USER_TOKEN")),
         "blocking": False,
         "detail": "present in environment" if env.get("JAW_USER_TOKEN")
         else "not set; UI will be read-only until you set "
              "JAW_USER_TOKEN and restart"},
    ]
    return {"ready": all(c["ok"] for c in checks if c["blocking"]),
            "checks": checks}


def ui_command(root=PACKAGE_ROOT, port=None):
    # The UI reads its port from JAW_UI_PORT; see ui_env().
    return [sys.executable, str(Path(root) / "ui" / "server.py")]


def ui_env(port=None, env=None):
    merged = dict(os.environ if env is None else env)
    # One board file for UI and MCP: package-root jaw.db unless set.
    merged.setdefault("JAW_DB_PATH", str(PACKAGE_ROOT / "jaw.db"))
    if port:
        merged["JAW_UI_PORT"] = str(port)
    return merged


def mcp_command(root=PACKAGE_ROOT):
    return [sys.executable, str(Path(root) / "mcp-server" / "server.py")]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true",
                        help="print readiness and exit")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--mcp", action="store_true",
                        help="also print the MCP server command for "
                             "your agent's config")
    args = parser.parse_args(argv)
    state = readiness()
    for check in state["checks"]:
        print(f"{'ok ' if check['ok'] else 'MISS'} {check['name']}: "
              f"{check['detail']}")
    if args.check:
        return 0 if state["ready"] else 1
    if not state["ready"]:
        print("Blocking checks failed; not starting.")
        return 1
    if args.mcp:
        print("MCP server command (add to your agent config):",
              " ".join(mcp_command()))
    print("Starting local UI. Ctrl-C to stop.")
    try:
        return subprocess.call(ui_command(port=args.port),
                               env=ui_env(port=args.port))
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
