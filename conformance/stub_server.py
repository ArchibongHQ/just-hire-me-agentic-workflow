#!/usr/bin/env python3
"""STUB MCP server, conformance fixture only, NOT the real server.

Exists so the harness can be proven before ../mcp-server lands, and so a
reader can see the exact wire shape the harness expects. It implements a
small in-memory subset of ACTION-API.md over MCP stdio (newline JSON-RPC)
and, if JAW_HTTP_PORT is set, Streamable-HTTP-style POSTs on localhost.

Never use this to run a real job hunt: it stores nothing, tailors nothing
real, and sends nothing.
"""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

USER_TOKEN = os.environ.get("JAW_USER_TOKEN", "conformance-test-token")

TOOLS = [
    ("updateprofile", False), ("savediscoveredjobs", False),
    ("listjobs", False), ("getworkflowstate", False),
    ("setjobstatus", True), ("approveallroles", True),
    ("preparepacket", False), ("savepacket", False),
    ("decidepacket", True), ("requestsubmission", False),
    ("submitallready", False), ("sendheartbeat", False),
    ("checkstucksubmissions", False),
]

state = {"profile": {}, "jobs": [], "packets": [], "next_job": 1, "next_packet": 1}


def err(msg):
    return {"content": [{"type": "text", "text": json.dumps({"error": msg})}],
            "isError": True}


def ok(obj):
    return {"content": [{"type": "text", "text": json.dumps(obj)}], "isError": False}


def find_job(jid):
    for j in state["jobs"]:
        if str(j["id"]) == str(jid):
            return j
    return None


def user_guard(args):
    if args.get("user_initiated") is not True or args.get("user_token") != USER_TOKEN:
        return err("refused: user-only action needs user_token and user_initiated=true")
    return None


def call_tool(name, args):
    args = args or {}
    if name == "updateprofile":
        prof = args.get("profile") or args
        state["profile"].update({k: v for k, v in prof.items()
                                  if k not in ("user_token", "user_initiated")})
        return ok({"saved": True, "profile": state["profile"]})
    if name == "savediscoveredjobs":
        roles = args.get("jobs") or args.get("roles") or []
        whitelist = [w.lower() for w in state["profile"].get("whitelist", [])]
        blacklist = [b.lower() for b in state["profile"].get("blacklist", [])]
        saved = []
        for r in roles:
            title = str(r.get("title", ""))
            low = title.lower()
            job = dict(r)
            job["id"] = state["next_job"]; state["next_job"] += 1
            job.setdefault("ring", 1)
            if any(b in low for b in blacklist):
                job["status"] = "filtered"
                job["filter_reason"] = "Blacklisted"
            elif str(r.get("eligibility", "")).lower() in ("country-restricted", "restricted"):
                job["status"] = "filtered"
                job["filter_reason"] = "country-restricted"
            else:
                job["status"] = "awaiting_approval"
                if any(w in low for w in whitelist):
                    job["badge"] = "Whitelisted: " + title
            state["jobs"].append(job)
            saved.append(job)
        return ok({"saved": len(saved), "jobs": saved})
    if name == "listjobs":
        return ok({"jobs": state["jobs"], "packets": state["packets"],
                   "profile": state["profile"]})
    if name == "getworkflowstate":
        counts = {}
        for j in state["jobs"]:
            counts[j["status"]] = counts.get(j["status"], 0) + 1
        return ok({"counts": counts, "total_jobs": len(state["jobs"]),
                   "packets": len(state["packets"]),
                   "awaiting_approval": counts.get("awaiting_approval", 0),
                   "approved": counts.get("approved", 0)})
    if name in ("setjobstatus", "approveallroles", "decidepacket"):
        refusal = user_guard(args)
        if refusal:
            return refusal
        if name == "approveallroles":
            n = 0
            for j in state["jobs"]:
                if j["status"] == "awaiting_approval":
                    j["status"] = "approved"; n += 1
            return ok({"approved": n})
        if name == "decidepacket":
            for p in state["packets"]:
                if str(p["id"]) == str(args.get("packet_id") or args.get("id")):
                    p["status"] = "approved" if args.get("decision") == "approved" else "ready"
                    return ok({"packet": p})
            return err("packet not found")
        job = find_job(args.get("role_id") or args.get("job_id") or args.get("id"))
        if not job:
            return err("role not found")
        decision = str(args.get("decision", "approve")).lower()
        job["status"] = "approved" if decision in ("approve", "approved") else decision
        return ok({"job": job})
    if name == "preparepacket":
        job = find_job(args.get("role_id") or args.get("job_id") or args.get("id"))
        if not job:
            return err("role not found")
        if job["status"] != "approved":
            return err("refused: role is not approved by the user "
                       "(blacklisted, country-restricted, or still awaiting approval)")
        packet = {
            "id": state["next_packet"], "role_id": job["id"], "status": "ready",
            "tailored_resume": state["profile"].get("master_resume", "")
                               + "\n[stub: supported keywords added]",
            "cover_letter": "[stub cover letter]",
            "diff_proof": "Removed from master: nothing.",
            "checklist": [{"item": i, "pass": True} for i in range(1, 17)],
        }
        state["next_packet"] += 1
        state["packets"].append(packet)
        return ok({"packet": packet})
    if name in ("requestsubmission", "submitallready"):
        # Submission gate: nothing sends without an approved, checklist-clean packet.
        ready = [p for p in state["packets"] if p["status"] == "approved"
                 and all(c["pass"] for c in p["checklist"])]
        if not ready:
            return err("refused: no approved packet passes the 16-item checklist; "
                       "submission gate closed, nothing sent")
        return ok({"submitted": 0, "note": "stub never sends"})
    if name == "sendheartbeat":
        counts = {}
        for j in state["jobs"]:
            counts[j["status"]] = counts.get(j["status"], 0) + 1
        return ok({"heartbeat": {"counts": counts, "total_jobs": len(state["jobs"]),
                                 "packets_waiting": len(state["packets"])}})
    if name == "checkstucksubmissions":
        return ok({"stuck": 0})
    return err("unknown tool: " + name)


def handle(msg):
    method = msg.get("method", "")
    mid = msg.get("id")
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05",
                  "capabilities": {"tools": {}},
                  "serverInfo": {"name": "jaw-conformance-stub", "version": "0.1.0"}}
    elif method == "tools/list":
        result = {"tools": [{"name": n, "description": n,
                             "inputSchema": {"type": "object"},
                             "annotations": {"userOnly": u}} for n, u in TOOLS]}
    elif method == "tools/call":
        params = msg.get("params") or {}
        result = call_tool(params.get("name", ""), params.get("arguments") or {})
    elif method == "ping":
        result = {}
    elif mid is None:
        return None  # notification
    else:
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": "method not found: " + method}}
    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _content_length(headers, cap=10_000_000):
    """Clamped Content-Length: malformed/negative must not hang a thread."""
    try:
        return max(0, min(cap, int(headers.get("Content-Length") or 0)))
    except (TypeError, ValueError):
        return 0

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(_content_length(self.headers))
        try:
            resp = handle(json.loads(body or b"{}"))
        except Exception as exc:  # noqa: BLE001
            resp = {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700, "message": str(exc)}}
        data = json.dumps(resp or {}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def main():
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    port = os.environ.get("JAW_HTTP_PORT")
    if port:  # HTTP-only process, mirroring the real server
        HTTPServer(("127.0.0.1", int(port)), Handler).serve_forever()
        return
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(json.loads(line))
        except Exception as exc:  # noqa: BLE001
            resp = {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700, "message": str(exc)}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
