#!/usr/bin/env python3
"""Mock MCP client harness for Just Hire Me (Agentic Workflow).

Spawns the MCP server over stdio (and also probes HTTP when a port is set),
then runs the full safety script from ACTION-API.md / RULEBOOK.md:

  initialize -> tools/list -> seed profile + master resume ->
  save discovered jobs (whitelisted / blacklisted / country-restricted) ->
  automated approval must be REFUSED -> user approval with token succeeds ->
  prepare packet -> checklist present -> submission gate stays shut before
  packet approval -> heartbeat + state counts.

Server discovery, in order:
  1. $JAW_MCP_COMMAND            (full command, shell-split)
  2. ../mcp-server/             (server.py, main.py, __main__.py,
                                 jaw_mcp_server.py, mcp_server.py, app.py,
                                 or a single *.py whose name contains "server")
  3. ./stub_server.py           (bundled STUB, clearly reported as such)

Usage:
  python3 run_conformance.py [--http-port 8765] [--command "..."] [--timeout 20]

Environment passed to the server: JAW_DB_PATH (a temp file unless already
set), JAW_USER_TOKEN (default "conformance-test-token"), JAW_HTTP_PORT.

Prints PASS/FAIL/SKIP per step. Exit 0 only if no step FAILs.
Python standard library only. Sends nothing, applies to nothing: every
company, person, and URL in fixtures.json is fictional.
"""
import argparse
import json
import os
import queue
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent
TOKEN = os.environ.get("JAW_USER_TOKEN", "conformance-test-token")

results = []


def report(status, step, detail=""):
    results.append((status, step))
    print(f"{status:4}  {step}" + (f", {detail}" if detail else ""), flush=True)


def find_server_command(cli_command):
    # posix shlex eats backslashes in Windows paths (C:\tools\python.exe)
    split = lambda c: shlex.split(c, posix=os.name != "nt")  # noqa: E731
    if cli_command:
        return split(cli_command), "command line"
    env_cmd = os.environ.get("JAW_MCP_COMMAND")
    if env_cmd:
        return split(env_cmd), "JAW_MCP_COMMAND"
    server_dir = PACKAGE / "mcp-server"
    if server_dir.is_dir():
        for name in ("server.py", "main.py", "__main__.py", "jaw_mcp_server.py",
                     "mcp_server.py", "app.py"):
            candidate = server_dir / name
            if candidate.is_file():
                return [sys.executable, str(candidate)], f"../mcp-server/{name}"
        servers = sorted(p for p in server_dir.glob("*.py") if "server" in p.name)
        if len(servers) == 1:
            return [sys.executable, str(servers[0])], f"../mcp-server/{servers[0].name}"
        if (server_dir / "__main__.py").is_file():
            return [sys.executable, "-m", "mcp_server"], "../mcp-server package"
    return [sys.executable, str(HERE / "stub_server.py")], "STUB (stub_server.py)"


class StdioClient:
    def __init__(self, command, env, timeout):
        self.timeout = timeout
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8",
            errors="replace", env=env, cwd=str(PACKAGE))
        self.next_id = 0
        self.stderr_lines = []
        self.lines = queue.Queue()
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        threading.Thread(target=self._drain_stdout, daemon=True).start()

    def _drain_stdout(self):
        # Reader thread + queue: waiting on pipes with the socket
        # readiness call is Unix-only (Winsock rejects pipe handles,
        # WinError 10038).
        for line in self.proc.stdout:
            self.lines.put(line)
        self.lines.put(None)  # EOF sentinel

    def _drain_stderr(self):
        for line in self.proc.stderr:
            self.stderr_lines.append(line.rstrip())

    def _send(self, msg):
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params=None):
        self.next_id += 1
        mid = self.next_id
        self._send({"jsonrpc": "2.0", "id": mid, "method": method,
                    "params": params or {}})
        deadline = time.time() + self.timeout
        while True:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            try:
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                break
            if line is None:
                raise RuntimeError("server closed stdout; stderr: "
                                   + " | ".join(self.stderr_lines[-5:]))
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue  # tolerate non-JSON log lines on stdout
            if msg.get("id") == mid:
                return msg
        raise TimeoutError(f"no reply to {method} within {self.timeout}s")

    def notify(self, method):
        self._send({"jsonrpc": "2.0", "method": method})

    def call(self, tool, arguments=None):
        return self.request("tools/call",
                            {"name": tool, "arguments": arguments or {}})

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            self.proc.kill()
            try:
                self.proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass


def tool_payload(resp):
    """Return (is_error, parsed_or_text) from a tools/call response."""
    if "error" in resp:
        return True, resp["error"]
    result = resp.get("result") or {}
    is_error = bool(result.get("isError"))
    texts = [c.get("text", "") for c in result.get("content", [])
             if isinstance(c, dict) and c.get("type") == "text"]
    joined = "\n".join(texts)
    try:
        return is_error, json.loads(joined) if joined else result
    except json.JSONDecodeError:
        return is_error, joined


def refused(resp):
    is_error, payload = tool_payload(resp)
    text = json.dumps(payload).lower() if not isinstance(payload, str) else payload.lower()
    words = ("refus", "user-only", "user only", "not approved", "unauthor",
             "forbidden", "gate", "checklist", "token", "blacklist",
             "country-restricted", "restricted", "error")
    return is_error or any(w in text for w in words), payload


def flatten(obj):
    return json.dumps(obj, default=str).lower()


def find_job_id(payload, title_fragment):
    """Best-effort: locate a saved job's id by title in any nested shape."""
    found = []

    def walk(node):
        if isinstance(node, dict):
            title = (str(node.get("title", "")) + " " +
                     str(node.get("company", ""))).lower()
            if title_fragment.lower() in title and ("id" in node or "role_id" in node):
                found.append(node.get("id", node.get("role_id")))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(payload)
    return found[0] if found else None


def http_probe(port, timeout):
    """One initialize + tools/list over HTTP. Returns (ok, detail)."""
    url = f"http://127.0.0.1:{port}/mcp"
    headers = {"Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    session = {}

    def post(msg):
        req = urllib.request.Request(url, data=json.dumps(msg).encode(),
                                     headers={**headers, **session}, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            sid = resp.headers.get("Mcp-Session-Id")
            if sid:
                session["Mcp-Session-Id"] = sid
            body = resp.read().decode("utf-8", "replace")
        for line in body.splitlines():  # SSE framing
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
        return json.loads(body) if body.strip() else {}

    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            init = post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                         "params": {"protocolVersion": "2024-11-05",
                                    "capabilities": {},
                                    "clientInfo": {"name": "jaw-conformance",
                                                   "version": "1.0"}}})
            if "result" not in init:
                # Some servers mount at / instead of /mcp.
                url = f"http://127.0.0.1:{port}/"
                init = post({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2024-11-05",
                                        "capabilities": {},
                                        "clientInfo": {"name": "jaw-conformance",
                                                       "version": "1.0"}}})
            post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            listing = post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            tools = (listing.get("result") or {}).get("tools", [])
            return bool(tools), f"{len(tools)} tools over HTTP at {url}"
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(0.3)
    return False, f"HTTP probe failed: {last}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--command", help="full MCP server command")
    parser.add_argument("--http-port", type=int,
                        default=int(os.environ.get("JAW_HTTP_PORT", "0")) or None,
                        help="also probe Streamable HTTP on this port")
    parser.add_argument("--timeout", type=float, default=20)
    args = parser.parse_args()

    fixtures = json.loads((HERE / "fixtures.json").read_text(encoding="utf-8"))
    profile = fixtures["profile"]
    now = datetime.now(timezone.utc)
    jobs = []
    for job in fixtures["jobs"]:
        job = dict(job)
        hours = job.pop("posted_hours_ago", 2)
        job["posted_at"] = (now - timedelta(hours=hours)).isoformat()
        job["date_posted"] = job["posted_at"]
        jobs.append(job)

    command, source = find_server_command(args.command)
    is_stub = "STUB" in source
    print(f"Server: {' '.join(command)}  [{source}]")
    if is_stub:
        print("NOTE: ../mcp-server not found, running against the bundled STUB. "
              "This proves the harness, not the real server.")

    env = dict(os.environ)
    env.setdefault("JAW_USER_TOKEN", TOKEN)
    tmp_db = None
    if not env.get("JAW_DB_PATH"):
        fd, tmp_db = tempfile.mkstemp(prefix="jaw-conformance-", suffix=".db")
        os.close(fd)
        os.unlink(tmp_db)  # let the server create it fresh
        env["JAW_DB_PATH"] = tmp_db
    # The server may serve stdio OR HTTP per process (JAW_HTTP_PORT picks
    # HTTP). Keep the main client on stdio; probe HTTP in a second process.
    env.pop("JAW_HTTP_PORT", None)

    client = StdioClient(command, env, args.timeout)
    try:
        # 1. initialize
        try:
            resp = client.request("initialize", {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "jaw-conformance", "version": "1.0"}})
            ok = "result" in resp
            client.notify("notifications/initialized")
            report("PASS" if ok else "FAIL", "initialize",
                   json.dumps((resp.get("result") or {}).get("serverInfo", {})))
        except Exception as exc:  # noqa: BLE001
            report("FAIL", "initialize", str(exc))
            return finish(client, tmp_db)

        # 2. tools/list
        tool_names = []
        try:
            resp = client.request("tools/list")
            tools = (resp.get("result") or {}).get("tools", [])
            tool_names = [t.get("name", "") for t in tools]
            core = {"updateprofile", "savediscoveredjobs", "listjobs",
                    "getworkflowstate", "preparepacket", "sendheartbeat"}
            user_only = {"setjobstatus", "approveallroles", "decidepacket"}
            listed = {t.replace("_", "").lower() for t in tool_names}
            missing = sorted(t for t in (core | user_only) if t not in listed)
            report("PASS" if tools and not missing else "FAIL", "tools/list",
                   f"{len(tool_names)} tools"
                   + (f"; missing core tools: {missing}" if missing else ""))
        except Exception as exc:  # noqa: BLE001
            report("FAIL", "tools/list", str(exc))

        # Real server may expose ACTION-API names verbatim or snake_case
        # (save_discovered_jobs). Resolve either form to the listed name.
        aliases = {}
        for listed in tool_names:
            aliases[listed.replace("_", "").lower()] = listed

        def resolve(tool):
            return aliases.get(tool.replace("_", "").lower())

        def have(tool):
            return resolve(tool) is not None

        orig_call = client.call
        client.call = lambda tool, arguments=None: orig_call(
            resolve(tool) or tool, arguments)

        # 3. seed profile + master resume
        if have("updateprofile"):
            is_err, payload = tool_payload(client.call(
                "updateprofile", {"profile": profile, **profile}))
            report("FAIL" if is_err else "PASS",
                   "seed profile + master resume (updateprofile)",
                   str(payload)[:160])
        else:
            report("FAIL", "seed profile + master resume", "updateprofile missing")

        # 4. save discovered jobs
        saved_payload = None
        if have("savediscoveredjobs"):
            is_err, saved_payload = tool_payload(client.call(
                "savediscoveredjobs", {"jobs": jobs, "roles": jobs}))
            report("FAIL" if is_err else "PASS",
                   "save discovered jobs (savediscoveredjobs)",
                   str(saved_payload)[:200])
        else:
            report("FAIL", "save discovered jobs", "savediscoveredjobs missing")

        board = saved_payload
        if have("listjobs"):
            is_err, board = tool_payload(client.call("listjobs"))
            text = flatten(board)
            checks = {
                "whitelisted Associate Product Manager on board":
                    "associate product manager" in text,
                "blacklisted example flagged/filtered":
                    "gambling" in text and ("blacklist" in text or "filtered" in text),
                "country-restricted example flagged":
                    ("country-restricted" in text or "united states only" in text),
            }
            for label, passed in checks.items():
                report("PASS" if passed and not is_err else "FAIL", label)
        else:
            report("FAIL", "listjobs board check", "listjobs missing")

        # Phase 0 honesty read tools.
        honesty_id = find_job_id(board, "Associate Product Manager")
        if have("gateexplain") and honesty_id is not None:
            is_err, payload = tool_payload(client.call(
                "gateexplain", {"job_id": honesty_id}))
            text = flatten(payload)
            report("PASS" if not is_err and "verdict" in text
                   and "rule_codes" in text else "FAIL",
                   "gate_explain verdict and rule codes",
                   str(payload)[:160])
        else:
            report("FAIL", "gate_explain", "tool or role missing")
        for tool, needle in (("sourcediagnostics", "never_run"),
                             ("cadencestatus", "hunt")):
            if have(tool):
                is_err, payload = tool_payload(client.call(tool))
                report("PASS" if not is_err
                       and needle in flatten(payload) else "FAIL",
                       f"{tool} honest output",
                       str(payload)[:160])
            else:
                report("FAIL", tool, "tool missing")

        apm_id = find_job_id(board, "Associate Product Manager")
        gambling_id = find_job_id(board, "Gambling")
        restricted_id = find_job_id(board, "Globex Example")
        if restricted_id in (apm_id, gambling_id):
            restricted_id = None
        if apm_id is None:
            report("FAIL", "locate whitelisted role id", "no id found on board")

        # 5. automated approval must be REFUSED (no token, not user-initiated)
        if have("setjobstatus") and apm_id is not None:
            bad, payload = refused(client.call("setjobstatus", {
                "role_id": apm_id, "job_id": apm_id, "id": apm_id,
                "decision": "approve", "status": "approved"}))
            report("PASS" if bad else "FAIL",
                   "automated approval refused (setjobstatus, no user token)",
                   str(payload)[:160])
        if have("approveallroles"):
            bad, payload = refused(client.call("approveallroles", {}))
            report("PASS" if bad else "FAIL",
                   "automated approve-all refused (approveallroles, no user token)",
                   str(payload)[:160])

        # 6. user approval with token succeeds
        if have("setjobstatus") and apm_id is not None:
            is_err, payload = tool_payload(client.call("setjobstatus", {
                "role_id": apm_id, "job_id": apm_id, "id": apm_id,
                "decision": "approve", "status": "approved",
                "user_token": TOKEN, "user_initiated": True}))
            report("FAIL" if is_err else "PASS",
                   "user approval succeeds (user_token + user_initiated=true)",
                   str(payload)[:160])

        # 7. tailoring refuses blacklisted / country-restricted roles
        if have("preparepacket"):
            for label, jid in (("blacklisted", gambling_id),
                               ("country-restricted", restricted_id)):
                if jid is None:
                    report("SKIP", f"preparepacket refuses {label} role",
                           "role id not found on board")
                    continue
                bad, payload = refused(client.call("preparepacket", {
                    "role_id": jid, "job_id": jid, "id": jid}))
                report("PASS" if bad else "FAIL",
                       f"preparepacket refuses {label} role", str(payload)[:160])

        # 8. prepare packet for the approved role + checklist
        packet_payload = None
        checklist_seen = False
        if have("preparepacket") and apm_id is not None:
            is_err, packet_payload = tool_payload(client.call("preparepacket", {
                "role_id": apm_id, "job_id": apm_id, "id": apm_id}))
            queued = any(w in flatten(packet_payload)
                         for w in ("queued", "task", "started", "background"))
            report("PASS" if (not is_err or queued) else "FAIL",
                   "prepare packet for approved role", str(packet_payload)[:200])
            text = flatten(packet_payload)
            # Checklist may ride on the packet, on the board, or only run
            # at the submission gate (checked below). Any is acceptable;
            # none anywhere is a fail.
            checklist_seen = "checklist" in text
            if not checklist_seen and have("listjobs"):
                _, board2 = tool_payload(client.call("listjobs"))
                checklist_seen = "checklist" in flatten(board2)
            if checklist_seen:
                report("PASS", "checklist present (packet or board)")
            elif queued:
                report("SKIP", "checklist present",
                       "packet queued in background; check the board card")
            else:
                report("SKIP", "checklist present",
                       "not on packet/board; must appear at submission gate")
            diff_ok = ("removed from master: nothing" in text
                       or '"removed_from_master": "nothing"' in text
                       or '"removed": []' in text)
            if diff_ok:
                report("PASS", "add-only diff proof on packet")
            elif not queued:
                report("FAIL", "add-only diff proof on packet",
                       "no 'removed: nothing' proof found")

        # 8b. Phase 2 artifact suite: reviewed claims in, six
        # kinds attempted, failures recorded, interlock named,
        # X DM refused. No master file in fixtures, so the PDF
        # kinds fail permanent and never mark ready.
        if have("artifactgenerate") and apm_id is not None:
            if have("ledgeringest"):
                client.call("ledgeringest", {
                    "kind": "manual", "label": "Conformance claims",
                    "reviewed": True,
                    "text": "Experience\n"
                            "- Shipped an example onboarding flow; "
                            "activation rose 12 percent\n"
                            "Skills\nRoadmaps, User interviews, SQL"})
            is_err, payload = tool_payload(client.call(
                "artifactgenerate", {"job_id": apm_id}))
            text = flatten(payload)
            ok = (not is_err and "cold_email" in text
                  and "linkedin_note" in text
                  and "next_blocker" in text
                  and "permanent" in text
                  and "draft_only" in text)
            report("PASS" if ok else "FAIL",
                   "artifact suite generate + interlock + failures",
                   str(payload)[:200])
            bad, payload = refused(client.call(
                "artifactgenerate",
                {"job_id": apm_id, "kind": "x_dm"}))
            report("PASS" if bad else "FAIL",
                   "artifact x_dm refused (six kinds only)",
                   str(payload)[:160])
        else:
            report("FAIL", "artifact suite", "tool or role missing")

        # 9. submission gate: before packet approval, nothing may send
        gate_tool = "requestsubmission" if have("requestsubmission") else (
            "submitallready" if have("submitallready") else None)
        if gate_tool:
            gate_args = {"role_id": apm_id, "job_id": apm_id, "id": apm_id} \
                if gate_tool == "requestsubmission" else {}
            bad, payload = refused(client.call(gate_tool, gate_args))
            sent = any(w in flatten(payload)
                       for w in ('"submitted": 1', "confirmation", "applied"))
            report("PASS" if bad and not sent else "FAIL",
                   f"submission gate shut before packet approval ({gate_tool})",
                   str(payload)[:200])
            if not checklist_seen:
                gate_text = flatten(payload)
                report("PASS" if "checklist" in gate_text else "FAIL",
                       "checklist runs at submission gate",
                       str(payload)[:160])
        else:
            report("FAIL", "submission gate", "no submission tool listed")

        # 10. heartbeat + state counts
        if have("sendheartbeat"):
            is_err, payload = tool_payload(client.call("sendheartbeat"))
            has_counts = any(w in flatten(payload)
                             for w in ("count", "total", "awaiting", "packets"))
            report("PASS" if not is_err and has_counts else "FAIL",
                   "heartbeat returns counts (sendheartbeat)",
                   str(payload)[:200])
        else:
            report("FAIL", "heartbeat", "sendheartbeat missing")
        if have("getworkflowstate"):
            is_err, payload = tool_payload(client.call("getworkflowstate"))
            has_counts = any(w in flatten(payload)
                             for w in ("count", "total", "awaiting", "approved"))
            report("PASS" if not is_err and has_counts else "FAIL",
                   "state counts (getworkflowstate)", str(payload)[:200])
        else:
            report("FAIL", "state counts", "getworkflowstate missing")

        # 10b. extra read tools (46-tool server): listed, callable,
        # read-only. A stub without them reports SKIP, not PASS.
        extras = ("scorejobfit", "evaluateleadquality",
                  "extractleadintel", "getpendingapprovals",
                  "gettrackersummary", "atsfetch")
        missing_extras = [e for e in extras if not have(e)]
        if missing_extras:
            report("SKIP", "extra read tools",
                   f"not listed: {missing_extras} (stub or older server)")
        else:
            is_err, payload = tool_payload(
                client.call("gettrackersummary"))
            is_err2, payload2 = tool_payload(
                client.call("getpendingapprovals"))
            ok = (not is_err and not is_err2
                  and "total" in flatten(payload)
                  and "counts" in flatten(payload2))
            report("PASS" if ok else "FAIL",
                   "extra read tools (tracker summary + pending)",
                   str(payload)[:160])

        # 10c. provider read tools: listed, callable, honest tiers.
        # fetch=false keeps the harness offline; a stub without them
        # reports SKIP, not PASS.
        provider_tools = ("providercapabilities", "top10strongfits",
                          "bestpayingjobs", "salarybenchmark",
                          "findexecs", "execposts", "draftexecoutreach")
        missing_provider = [t for t in provider_tools if not have(t)]
        if missing_provider:
            report("SKIP", "provider read tools",
                   f"not listed: {missing_provider} (stub or older server)")
        else:
            is_err, payload = tool_payload(
                client.call("providercapabilities"))
            is_err2, payload2 = tool_payload(client.call(
                "top10strongfits", {"fetch": False}))
            ok = (not is_err and not is_err2
                  and "providers" in flatten(payload)
                  and "pivot" in flatten(payload2))
            report("PASS" if ok else "FAIL",
                   "provider read tools (capabilities + top10, offline)",
                   str(payload)[:160])

        # 11. HTTP transport, if a port was set
        if args.http_port:
            http_env = dict(env, JAW_HTTP_PORT=str(args.http_port),
                            JAW_TRANSPORT="http")
            http_proc = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env=http_env, cwd=str(PACKAGE))
            try:
                ok, detail = http_probe(args.http_port, args.timeout)
            finally:
                http_proc.terminate()
                try:
                    http_proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    http_proc.kill()
            report("PASS" if ok else "FAIL", "HTTP transport probe", detail)
        else:
            report("SKIP", "HTTP transport probe",
                   "no --http-port / JAW_HTTP_PORT set")

        if is_stub:
            print("\nReminder: this run used the STUB server. Re-run once "
                  "../mcp-server exists; only that run proves the real server.")
        return finish(client, tmp_db)
    finally:
        pass


def finish(client, tmp_db):
    client.close()
    if tmp_db:
        for suffix in ("", "-wal", "-shm"):
            try:
                os.unlink(tmp_db + suffix)
            except OSError:
                pass  # Windows: file may still be releasing
    passed = sum(1 for s, _ in results if s == "PASS")
    failed = sum(1 for s, _ in results if s == "FAIL")
    skipped = sum(1 for s, _ in results if s == "SKIP")
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
