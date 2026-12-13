"""Tests for the standalone MCP server.

Run from the mcp-server folder:
    python3 -m unittest discover -s tests -v

Uses the real ../state/jaw_state store when present; otherwise the stub
in tests/stub_jaw_state/. Force the stub with JAW_TEST_USE_STUB=1.
A separate test class always exercises the stub directly.
Temp DBs only. No network except localhost HTTP transport test.
"""
import base64
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent
PACKAGE_DIR = SERVER_DIR.parent
sys.path.insert(0, str(SERVER_DIR))

import server  # noqa: E402

REAL_STATE = PACKAGE_DIR / "state"
USE_STUB = os.environ.get("JAW_TEST_USE_STUB") == "1" or not (
    REAL_STATE / "jaw_state").exists()
TOKEN = "test-user-token"
USER = {"user_token": TOKEN, "user_initiated": True}

MASTER = """Alex Example
alex@example.com | +10000000000
Product Manager
- Built roadmap and backlog process for a payments product used by 40000 users, lifting activation by 18 percent.
- Ran a/b testing and analytics dashboards with sql, raising conversion from 3.1 to 4.2 percent.
- Led cross-functional delivery with stakeholders across 3 teams and shipped 12 launches.
Skills: product management, roadmap, sql, analytics, a/b testing, stakeholders, backlog, payments, conversion, activation
"""


def hours_ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()


def load_stub_store_class():
    path = HERE / "stub_jaw_state" / "jaw_state" / "__init__.py"
    spec = importlib.util.spec_from_file_location("stub_jaw_state", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.Store


def make_server(token=TOKEN, use_stub=None):
    if use_stub is None:
        use_stub = USE_STUB
    if use_stub:
        store = load_stub_store_class()(":memory:")
        return server.McpServer(server.Context(
            server.StoreAdapter(store), token))
    tmp = tempfile.mkdtemp(prefix="jaw-test-")
    return server.build_server(db_path=str(Path(tmp) / "test.db"),
                               user_token=token)


class ToolCase(unittest.TestCase):
    use_stub = None

    def setUp(self):
        self._old_runner = os.environ.get("JAW_RUNNER")
        os.environ["JAW_RUNNER"] = "off"
        self.srv = make_server(use_stub=self.use_stub)
        self.call("update_profile", {"profile": {
            "name": "Alex Example", "email": "alex@example.com",
            "phone": "+10000000000", "master_resume": MASTER,
            "home_country": "Nigeria"}})
        # Text-only fixture: the user consents to the labelled text
        # fallback, as Settings would record. Master-file tests turn
        # this off and upload real file twins instead.
        self.call("set_allow_text_fallback",
                  {"allowed": True, **USER})

    def tearDown(self):
        if self._old_runner is None:
            os.environ.pop("JAW_RUNNER", None)
        else:
            os.environ["JAW_RUNNER"] = self._old_runner

    def call(self, name, args=None):
        response = self.srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}})
        return response["result"]

    def ok(self, name, args=None):
        result = self.call(name, args)
        self.assertFalse(result["isError"],
                         f"{name} failed: {result['content'][0]['text']}")
        return json.loads(result["content"][0]["text"])

    def err(self, name, args=None):
        result = self.call(name, args)
        self.assertTrue(result["isError"],
                        f"{name} should have failed: {result}")
        return result["content"][0]["text"]

    def save_job(self, title="Product Manager", company="Acme",
                 posted=None, description=None, **extra):
        job = {"title": title, "company": company,
               "url": f"https://boards.example.com/jobs/{company}-{title}"
                      .replace(" ", "-"),
               "posted_at": posted or hours_ago(2),
               "description": description or (
                   "Worldwide remote role. Need product management, "
                   "roadmap, sql, analytics and a/b testing experience. "
                   "Experience with stakeholders and backlog work."),
               "fit_score": 80}
        job.update(extra)
        return self.ok("save_discovered_jobs", {"jobs": [job]})


class TestToolList(ToolCase):
    def test_66_tools_and_9_user_only(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        tools = response["result"]["tools"]
        self.assertEqual(len(tools), 66)
        user_only = [t["name"] for t in tools
                     if t.get("annotations", {}).get("userOnly")]
        self.assertEqual(sorted(user_only),
                         sorted(server.USER_ONLY_TOOLS))
        self.assertEqual(len(user_only), 9)
        for tool in tools:
            self.assertIn("inputSchema", tool)

    def test_initialize_and_ping(self):
        response = self.srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"}})
        self.assertEqual(response["result"]["serverInfo"]["name"],
                         "just-hire-me-agentic-workflow")
        ping = self.srv.handle({"jsonrpc": "2.0", "id": 2,
                                "method": "ping"})
        self.assertEqual(ping["result"], {})


class TestFullFlow(ToolCase):
    def test_save_refuse_approve_prepare_checklist_submit(self):
        saved = self.save_job()
        job_id = saved["saved"][0]["id"]
        self.assertEqual(saved["saved"][0]["ring"], "ring1")
        self.assertEqual(saved["saved"][0]["status"], "awaiting_approval")

        # Automation approval is refused, with and without a fake token.
        self.err("approve_all_roles")
        self.err("approve_all_roles",
                 {"user_token": "wrong", "user_initiated": True})
        self.err("set_job_status",
                 {"job_id": job_id, "decision": "approve"})
        events = self.ok("list_jobs")["recent_events"]
        self.assertTrue(any(e["type"] == "approval_blocked"
                            for e in events))

        # Tailoring before approval is refused.
        self.err("prepare_packet", {"job_id": job_id})

        # The user approves.
        approved = self.ok("approve_all_roles", USER)
        self.assertEqual(approved["approved_job_ids"], [job_id])

        # Deterministic packet: diff proof removed=[].
        packet = self.ok("prepare_packet", {"job_id": job_id})
        self.assertEqual(packet["diff_proof"]["removed"], [])
        self.assertEqual(packet["status"], "ready")
        self.assertTrue(packet["requirement_evidence_map"])

        # Submit before materials approval: checklist blocks, item named.
        message = self.err("request_submission", {"job_id": job_id})
        self.assertIn("packet_approved_or_auto_mode", message)

        # User approves materials; checklist passes; no runner installed.
        self.ok("decide_packet", {"packet_id": packet["packet_id"],
                                  "decision": "approved", **USER})
        result = self.ok("request_submission", {"job_id": job_id})
        self.assertEqual(result["outcome"], "runner_not_installed")
        self.assertEqual(len(result["checklist"]), 16)
        self.assertTrue(all(i["passed"] for i in result["checklist"]),
                        result["checklist"])

        # Role stays ready; nothing was faked as sent.
        state = self.ok("get_workflow_state")
        self.assertEqual([j["id"] for j in state["ready_to_submit"]],
                         [job_id])

    def test_no_token_configured_refuses_everything(self):
        srv = make_server(token="", use_stub=self.use_stub)
        response = srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "approve_all_roles",
                       "arguments": {"user_token": "",
                                     "user_initiated": True}}})
        self.assertTrue(response["result"]["isError"])
        self.assertIn("JAW_USER_TOKEN is not set",
                      response["result"]["content"][0]["text"])


class TestKeywordLists(ToolCase):
    def test_blacklist_wins_over_whitelist(self):
        self.ok("update_profile", {"profile": {
            "whitelist": ["Product Manager"],
            "blacklist": ["Associate Product Manager"]}})
        saved = self.save_job(title="Associate Product Manager")
        self.assertEqual(saved["saved"][0]["status"], "filtered")
        self.assertIn("Blacklisted", saved["saved"][0]["fit_reason"])
        # Approve All never takes it.
        self.assertEqual(self.ok("approve_all_roles", USER)["count"], 0)

    def test_whitelist_shows_in_review_despite_low_fit(self):
        saved = self.save_job(title="Associate Product Manager",
                              company="Beta", fit_score=10)
        self.assertEqual(saved["saved"][0]["status"], "awaiting_approval")
        self.assertIn("Whitelisted", saved["saved"][0]["fit_reason"])

    def test_saving_blacklist_rechecks_board_but_skipped_stays(self):
        keep = self.save_job(company="KeepCo")["saved"][0]["id"]
        skip = self.save_job(company="SkipCo")["saved"][0]["id"]
        self.ok("set_job_status", {"job_id": skip, "decision": "skip",
                                   **USER})
        self.ok("update_profile",
                {"profile": {"blacklist": ["Product Manager"]}})
        jobs = {j["id"]: j for j in self.ok("list_jobs")["jobs"]}
        self.assertEqual(server.job_status(jobs[keep]), "filtered")
        self.assertEqual(server.job_status(jobs[skip]), "skipped")


    def test_keyword_recheck_never_reopens_country_restricted(self):
        saved = self.save_job(
            company="RestrictedCo",
            description="You must be based in the US. US citizens only. "
                        "Product management and roadmap experience.")
        job_id = saved["saved"][0]["id"]
        self.assertEqual(server.job_status(saved["saved"][0]), "filtered")
        self.ok("update_profile",
                {"profile": {"blacklist": ["gambling"]}})
        job = {j["id"]: j for j in self.ok("list_jobs")["jobs"]}[job_id]
        self.assertEqual(server.job_status(job), "filtered")
        self.assertIn("country", str(job["fit_reason"]).lower())


class TestRingsAndEligibility(ToolCase):
    def test_ring3_manual_browse_promote_then_approve(self):
        saved = self.save_job(posted=hours_ago(24 * 10))
        job_id = saved["saved"][0]["id"]
        self.assertEqual(saved["saved"][0]["ring"], "ring3")
        self.assertEqual(saved["saved"][0]["status"], "manual_browse")
        self.assertEqual(self.ok("approve_all_roles", USER)["count"], 0)
        self.ok("promote_from_manual_browse", {"job_id": job_id, **USER})
        self.assertEqual(self.ok("approve_all_roles", USER)["count"], 1)

    def test_over_30_days_dropped_and_unknown_ring(self):
        saved = self.save_job(posted=hours_ago(24 * 40))
        self.assertEqual(saved["saved_count"], 0)
        self.assertEqual(saved["dropped"][0]["reason"],
                         "over_30_days_dropped")
        scan = self.ok("save_scan_results", {"jobs": [{
            "title": "Product Manager", "company": "ScanCo",
            "url": "https://boards.example.com/scan/1",
            "message_id": "msg-1"}]})
        self.assertEqual(scan["saved"][0]["ring"], "unknown")
        self.assertEqual(scan["saved"][0]["status"], "manual_browse")

    def test_country_restricted_refused_at_prepare(self):
        saved = self.save_job(
            company="RestrictedCo",
            description="You must be based in the US. US citizens only. "
                        "Need product management and roadmap experience.")
        job_id = saved["saved"][0]["id"]
        self.assertEqual(saved["saved"][0]["eligibility"],
                         "country_restricted")
        self.ok("set_job_status", {"job_id": job_id,
                                   "decision": "approve", **USER})
        message = self.err("prepare_packet", {"job_id": job_id})
        self.assertIn("country-restricted", message)


class TestChecklistBlock(ToolCase):
    def test_removed_content_and_banned_phrase_block_send(self):
        job_id = self.save_job()["saved"][0]["id"]
        self.ok("approve_all_roles", USER)
        bad_resume = "Alex Example\nalex@example.com\nShort resume."
        packet = self.ok("save_packet", {
            "job_id": job_id, "tailored_resume": bad_resume,
            "cover_letter": "I am excited to apply for the Product "
                            "Manager role at Acme.\n\nI delve into "
                            "synergy.\n\nThank you.\n\nAlex Example",
            "keyword_coverage_percent": 50,
            "requirement_evidence_map": [
                {"requirement": "roadmap", "status": "Evidence found",
                 "evidence": "roadmap"}]})
        self.assertTrue(packet["diff_proof"]["removed"])
        self.ok("decide_packet", {"packet_id": packet["packet_id"],
                                  "decision": "approved", **USER})
        message = self.err("request_submission", {"job_id": job_id})
        self.assertIn("resume_proof_add_only", message)
        self.assertIn("anti_sameness", message)


class TestBatchesAndStubs(ToolCase):
    def test_drive_workflow_one_dispatch_per_application(self):
        for index in range(20):
            self.save_job(company=f"DispatchCo{index}")
        self.ok("approve_all_roles", USER)
        result = self.ok("drive_workflow")
        made = [t for t in result["tailored"] if "packet_id" in t]
        self.assertEqual(len(made), 20)
        report = self.ok("dispatch_report")
        self.assertEqual(report["total"], 20)
        self.assertEqual(
            len({r["job_id"] for r in report["records"]}), 20)
        self.assertIn("dispatch records", result["summary"])

    def test_honest_stubs(self):
        discovery = self.ok("refresh_discovery")
        self.assertFalse(discovery["results_invented"])
        self.assertIn("save_discovered_jobs", discovery["next_step"])
        digest = self.ok("refresh_digest")
        self.assertFalse(digest["results_invented"])
        status = self.ok("refresh_application_status")
        self.assertEqual(status["status"], "not_configured")
        heartbeat = self.ok("send_heartbeat")
        self.assertFalse(heartbeat["sent_externally"])
        cycle = self.ok("run_automation_cycle")
        self.assertIn("automation cycle:", cycle["summary"])

    def test_import_resume_text_docx_and_pdf(self):
        result = self.ok("import_resume_file", {
            "filename": "resume.txt", "text": MASTER})
        self.assertEqual(result["parsed_fields"]["email"],
                         "alex@example.com")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr(
                "word/document.xml",
                "<w:document><w:body><w:p><w:r><w:t>Alex Example"
                "</w:t></w:r></w:p><w:p><w:r><w:t>alex@example.com"
                "</w:t></w:r></w:p></w:body></w:document>")
        result = self.ok("import_resume_file", {
            "filename": "resume.docx",
            "content_base64": base64.b64encode(
                buffer.getvalue()).decode()})
        self.assertGreater(result["chars"], 10)
        result = self.ok("import_resume_file", {
            "filename": "resume.pdf",
            "content_base64": base64.b64encode(
                b"%PDF-1.4 fake").decode()})
        self.assertEqual(result["master_file"]["format"], "pdf")
        self.assertIn("unchanged", result["note"])

    def test_linkedin_external_link_refused(self):
        job_id = self.save_job()["saved"][0]["id"]
        self.err("save_external_apply_link", {
            "job_id": job_id,
            "external_apply_url": "https://www.linkedin.com/jobs/1"})
        result = self.ok("save_external_apply_link",
                         {"job_id": job_id, "not_found": True})
        self.assertIsNone(result["external_apply_url"])


class TestRunnerHook(ToolCase):
    def _ready_job(self):
        job_id = self.save_job()["saved"][0]["id"]
        self.ok("approve_all_roles", USER)
        packet = self.ok("prepare_packet", {"job_id": job_id})
        self.ok("decide_packet", {"packet_id": packet["packet_id"],
                                  "decision": "approved", **USER})
        return job_id

    def _fake_runner(self, body):
        folder = tempfile.mkdtemp(prefix="jaw-runner-")
        Path(folder, "jaw_runner.py").write_text(body)
        os.environ["JAW_RUNNER"] = "on"
        os.environ["JAW_RUNNER_PATH"] = folder
        self.addCleanup(os.environ.pop, "JAW_RUNNER_PATH", None)
        sys.modules.pop("jaw_runner", None)
        self.addCleanup(sys.modules.pop, "jaw_runner", None)

    def test_runner_submitted_with_confirmation(self):
        job_id = self._ready_job()
        self._fake_runner(
            "def submit(job, packet):\n"
            "    return {'outcome': 'submitted',\n"
            "            'confirmation': 'Thank you for applying.'}\n")
        result = self.ok("request_submission", {"job_id": job_id})
        self.assertEqual(result["outcome"], "submitted")
        jobs = {j["id"]: j for j in self.ok("list_jobs")["jobs"]}
        self.assertEqual(server.job_status(jobs[job_id]), "applied")

    def test_runner_unconfirmed_is_blocked_not_submitted(self):
        job_id = self._ready_job()
        self._fake_runner(
            "def submit(job, packet):\n"
            "    return {'outcome': 'submitted_unconfirmed',\n"
            "            'blocked_reason': 'no confirmation seen'}\n")
        result = self.ok("request_submission", {"job_id": job_id})
        self.assertEqual(result["outcome"], "blocked")
        jobs = {j["id"]: j for j in self.ok("list_jobs")["jobs"]}
        self.assertNotEqual(server.job_status(jobs[job_id]), "applied")


class TestStubStoreFlow(TestFullFlow):
    """The full flow against the stub, even when the real store exists."""
    use_stub = True


def subprocess_env(tmp):
    env = dict(os.environ)
    env["JAW_DB_PATH"] = str(Path(tmp) / "sub.db")
    env["JAW_USER_TOKEN"] = TOKEN
    env["JAW_RUNNER"] = "off"
    if USE_STUB:
        env["JAW_STATE_PATH"] = str(HERE / "stub_jaw_state")
    return env


class TestTransports(unittest.TestCase):
    def test_stdio_initialize_tools_list_ping(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = subprocess.Popen(
                [sys.executable, "-m", "server"], cwd=SERVER_DIR,
                env=subprocess_env(tmp), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            try:
                requests = [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                     "params": {"protocolVersion": "2024-11-05"}},
                    {"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    {"jsonrpc": "2.0", "id": 3, "method": "ping"},
                ]
                out, _ = proc.communicate(
                    "\n".join(json.dumps(r) for r in requests) + "\n",
                    timeout=30)
            finally:
                if proc.poll() is None:
                    proc.kill()
            responses = [json.loads(line) for line in out.splitlines()
                         if line.strip()]
            self.assertEqual([r["id"] for r in responses], [1, 2, 3])
            self.assertEqual(
                len(responses[1]["result"]["tools"]), 66)

    def test_http_initialize_tools_list_health(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = subprocess_env(tmp)
            env["JAW_HTTP_PORT"] = "18765"
            env["JAW_TRANSPORT"] = "http"
            proc = subprocess.Popen(
                [sys.executable, "-m", "server"], cwd=SERVER_DIR, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            try:
                deadline = time.time() + 15
                health = None
                while time.time() < deadline:
                    try:
                        with urllib.request.urlopen(
                                "http://127.0.0.1:18765/health",
                                timeout=2) as resp:
                            health = json.loads(resp.read())
                        break
                    except Exception:
                        time.sleep(0.2)
                self.assertEqual(health["status"], "ok")

                def post(payload):
                    request = urllib.request.Request(
                        "http://127.0.0.1:18765/mcp",
                        data=json.dumps(payload).encode(),
                        headers={"Content-Type": "application/json"})
                    with urllib.request.urlopen(request, timeout=5) as resp:
                        body = resp.read()
                        return resp.status, (json.loads(body)
                                             if body else None)

                status, init = post({"jsonrpc": "2.0", "id": 1,
                                     "method": "initialize",
                                     "params": {}})
                self.assertEqual(status, 200)
                self.assertIn("protocolVersion", init["result"])
                status, _ = post({"jsonrpc": "2.0",
                                  "method": "notifications/initialized"})
                self.assertEqual(status, 202)
                status, listed = post({"jsonrpc": "2.0", "id": 2,
                                       "method": "tools/list"})
                self.assertEqual(len(listed["result"]["tools"]), 66)
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


class TestExtraReadTools(ToolCase):
    """The six jaw_platform read-only tools, wired into dispatch."""

    def test_extra_tools_listed_and_not_user_only(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        names = [t["name"] for t in response["result"]["tools"]]
        for name in ("score_job_fit", "evaluate_lead_quality",
                     "extract_lead_intel", "get_pending_approvals",
                     "get_tracker_summary", "ats_fetch"):
            self.assertIn(name, names)
            self.assertNotIn(name, server.USER_ONLY_TOOLS)

    def test_score_quality_intel_by_job_id(self):
        saved = self.save_job()
        job_id = saved["saved"][0]["id"]
        fit = self.ok("score_job_fit", {"job_id": job_id})
        self.assertIn(fit["band"],
                      ("strong", "stretch", "manual_review", "skip"))
        self.assertTrue(fit["factors"])
        quality = self.ok("evaluate_lead_quality", {"job_id": job_id})
        self.assertIn(quality["verdict"], ("good", "review", "poor"))
        intel = self.ok("extract_lead_intel", {"job_id": job_id})
        self.assertEqual(intel["company"], "Acme")

    def test_pending_and_tracker_are_read_only(self):
        saved = self.save_job()
        job_id = saved["saved"][0]["id"]
        pending = self.ok("get_pending_approvals")
        self.assertIn(job_id, [r["job_id"] for r in
                               pending["roles_awaiting_approval"]])
        summary = self.ok("get_tracker_summary")
        self.assertGreaterEqual(summary["total"], 1)
        # Read tools changed nothing: the role still awaits approval.
        state = self.ok("get_workflow_state")
        self.assertIn(job_id, [j["id"] for j in
                               state["awaiting_approval"]])

    def test_update_tracker_row_human_detail_fields(self):
        saved = self.save_job()
        job_id = saved["saved"][0]["id"]
        out = self.ok("update_tracker_row", {
            "job_id": job_id,
            "fields": {
                "connections": ["Ref A", "Exec B"],
                "cover_letter_mode": "website",
                "resume_variant": "extended",
                "resume_upload": "yes",
                "resume_form_filled": "Indeed",
                "latest_word": "Phone screen booked",
                "latest_word_date": "2026-12-10",
                "contact_name": "Ref A",
                "contact_email": "ref@example.com",
                "shade": "Hiring froze, then reopened.",
                "priority": "high", "flag": "referral pending"}})
        self.assertEqual(out["updated"]["shade"],
                         "Hiring froze, then reopened.")
        stored = self.srv.ctx.db.get_job(job_id)
        self.assertEqual(stored["resume_form_filled"], "Indeed")
        self.assertEqual(stored["connections"], "Ref A; Exec B")
        self.assertEqual(stored["contact_email"], "ref@example.com")
        summary = self.ok("get_tracker_summary")
        self.assertIn("by_display_status", summary)
        self.assertGreaterEqual(summary["with_shade"], 1)
        # A bad select value is a plain error, nothing half-saved.
        self.err("update_tracker_row", {
            "job_id": job_id, "fields": {"priority": "urgent"}})

    def test_ats_fetch_unavailable_without_network_or_payload(self):
        old = os.environ.pop("JAW_ATS_ALLOW_NETWORK", None)
        try:
            out = self.ok("ats_fetch", {"provider": "greenhouse",
                                        "board": "example"})
        finally:
            if old is not None:
                os.environ["JAW_ATS_ALLOW_NETWORK"] = old
        self.assertEqual(out["status"], "unavailable")
        self.assertEqual(out["jobs"], [])
        self.assertIn("greenhouse", out["endpoint"])

    def test_ats_fetch_parses_supplied_payload(self):
        payload = {"jobs": [{"id": 7, "title": "Analyst",
                             "absolute_url": "https://example.com/j/7",
                             "location": {"name": "Remote"},
                             "updated_at": "2026-01-14T00:00:00Z",
                             "content": "Analyse things."}]}
        out = self.ok("ats_fetch", {"provider": "greenhouse",
                                    "board": "example",
                                    "payload": payload})
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["jobs"][0]["title"], "Analyst")

    def test_cover_letter_body_paragraph_rule(self):
        letter = ("Alex Example\nalex@example.com\n11 December 2026\n"
                  "Company: Acme\nPosition: Product Manager\n\n"
                  "Dear Hiring Manager,\n\nOne body paragraph here.\n\n"
                  "Second body paragraph here.\n\n"
                  "Third body paragraph here.\n\n"
                  "Sincerely,\nAlex Example\n\nResume Encl.")
        self.assertEqual(len(server.body_paragraphs(letter)), 3)

    def test_extra_tool_unknown_job_is_plain_error(self):
        self.err("score_job_fit", {"job_id": 999999})


class TestProviderReadTools(ToolCase):
    """The seven provider read tools: honest tiers, drafts only."""

    PROVIDER_ENV = ("FIRECRAWL_API_KEY", "HIREBASE_API_KEY",
                    "HUNTER_API_KEY", "APOLLO_API_KEY", "APIFY_API_KEY",
                    "BLITZAPI_API_KEY", "JAW_PROVIDER_FREE_CREDIT_CAP",
                    "JAW_PROVIDER_PAID_CREDIT_CAP",
                    "JAW_PROVIDER_PAID_CENT_CAP")

    def setUp(self):
        super().setUp()
        self._saved_env = {k: os.environ.pop(k, None)
                           for k in self.PROVIDER_ENV}

    def tearDown(self):
        for key, value in self._saved_env.items():
            if value is not None:
                os.environ[key] = value
        super().tearDown()

    def test_provider_tools_listed_and_not_user_only(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        names = [t["name"] for t in response["result"]["tools"]]
        for name in ("provider_capabilities", "top10_strong_fits",
                     "best_paying_jobs", "salary_benchmark",
                     "find_execs", "exec_posts",
                     "draft_exec_outreach"):
            self.assertIn(name, names)
            self.assertNotIn(name, server.USER_ONLY_TOOLS)

    def test_capabilities_probe_names_connect_links(self):
        out = self.ok("providercapabilities")  # ACTION-API spelling
        self.assertEqual(out["status"], "ok")
        self.assertIn("free_feeds", out["connected"])
        self.assertIn("hirebase", out["missing"])
        missing = {r["id"]: r for r in out["connect_step"]["missing"]}
        self.assertTrue(missing["hirebase"]["connect_url"])
        self.assertEqual(missing["hirebase"]["key_env"],
                         "HIREBASE_API_KEY")
        self.assertIn("1,000 jobs", missing["hirebase"]["free_tier"])
        self.assertEqual(out["budget"]["cap_credits"], 0)
        self.assertIn("never stalls", out["pivot_rule"])

    def test_tables_from_stored_jobs_name_tier(self):
        self.save_job(salary_min=100000, salary_max=140000,
                      salary_currency="USD")
        top = self.ok("top10_strong_fits",
                      {"titles": ["Product Manager"], "fetch": False})
        self.assertEqual(top["status"], "ok")
        self.assertEqual(top["rows"][0]["company"], "Acme")
        self.assertEqual(top["rows"][0]["tier"], "stored_board")
        self.assertIn("stored_board", top["tiers_used"])
        best = self.ok("best_paying_jobs", {"fetch": False})
        self.assertEqual(best["rows"][0]["salary"],
                         "USD 100,000-140,000")
        # Read-only: the role still awaits the user's approval.
        state = self.ok("get_workflow_state")
        self.assertEqual(len(state["awaiting_approval"]), 1)

    def test_salary_benchmark_pivots_to_corpus(self):
        self.save_job(salary_min=100000, salary_max=140000,
                      salary_currency="USD")
        out = self.ok("salary_benchmark", {"title": "Product Manager"})
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["tier"], "self_built")
        self.assertEqual(out["benchmark"]["median"], 120000.0)
        self.assertIn("served instead by", out["pivot_note"])

    def test_salary_benchmark_unavailable_is_honest(self):
        out = self.ok("salary_benchmark", {"title": "Astronaut"})
        self.assertEqual(out["status"], "unavailable")
        self.assertIsNone(out["benchmark"])
        self.assertIn("no figure was invented", out["reason"])

    def test_find_execs_candidates_and_do_not_contact(self):
        out = self.ok("find_execs", {
            "company": "Acme", "role": "Product Manager",
            "fetch": False, "resolve_email": False,
            "candidates": [
                {"name": "Sam Sample", "title": "Product Manager",
                 "company": "Acme"},
                {"name": "Val Example", "title": "VP of Product",
                 "company": "Acme"},
                {"name": "Blocked Example", "title": "Chief Product Officer",
                 "company": "Acme"}],
            "do_not_contact": ["Blocked Example"]})
        names = [e["name"] for e in out["execs"]]
        self.assertEqual(names, ["Sam Sample", "Val Example"])
        self.assertTrue(all(e["ownership_confidence"] is not None
                            for e in out["execs"]))
        self.assertIn("Blocked Example",
                      [e["name"] for e in out["excluded"]])

    def test_exec_posts_and_draft_only(self):
        post = {"kind": "blog", "title": "Roadmaps",
                "url": "https://example.com/post",
                "date": "2026-12-01",
                "quote": "Roadmaps fail when teams skip discovery."}
        person = {"name": "Val Example", "company": "Acme",
                  "email": "val@example.com", "email_verified": True}
        research = self.ok("exec_posts", {"person": person,
                                          "posts": [post]})
        self.assertEqual(research["status"], "ok")
        self.assertTrue(research["research"]["has_recent"])
        draft = self.ok("draft_exec_outreach", {
            "person": person, "post": post,
            "experience_bullets": [
                "Ran discovery interviews for a payments product"],
            "role_title": "Product Manager"})
        self.assertEqual(draft["status"], "draft")
        self.assertFalse(draft["sent"])
        self.assertTrue(draft["drafts_only"])
        checklist = {i["item"]: i["passed"]
                     for i in draft["checklist"]}
        self.assertTrue(all(checklist.values()), checklist)

    def test_draft_refused_without_evidence_or_when_blocked(self):
        person = {"name": "Val Example", "company": "Acme"}
        refused = self.ok("draft_exec_outreach", {
            "person": person, "fetch_posts": False,
            "experience_bullets": ["Did the work"]})
        self.assertEqual(refused["status"], "refused")
        self.assertFalse(refused["sent"])
        blocked = self.ok("draft_exec_outreach", {
            "person": person,
            "post": {"kind": "blog", "title": "Roadmaps",
                     "url": "https://example.com/post",
                     "date": "2026-12-01", "quote": "A real quote."},
            "experience_bullets": ["Did the work"],
            "do_not_contact": ["Val Example"]})
        self.assertEqual(blocked["status"], "refused")
        self.assertIn("do-not-contact", blocked["reason"])


if __name__ == "__main__":
    print(f"state store under test: "
          f"{'stub' if USE_STUB else 'real ../state/jaw_state'}")
    unittest.main()
