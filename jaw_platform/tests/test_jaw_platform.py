"""Batch E jaw_platform tests. Stdlib only, no network, no live LLM calls."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from jaw_platform import campaigns, costs, dashboard, digest, evals, llm  # noqa: E402
from jaw_platform import mcp_extras, release, routing, ui_snippets  # noqa: E402

NOW = datetime(2026, 1, 15, tzinfo=timezone.utc)
PROFILE = {"skills": ["python", "sql"], "target_roles": ["data analyst"],
           "whitelist": ["remote"], "blacklist": ["unpaid"],
           "home_country": "Exampleland", "min_fit": 55}
JOB = {"id": 1, "title": "Data Analyst", "company": "Acme",
       "description": ("python and sql, remote dashboards. " * 20),
       "location": "Remote", "eligibility": "worldwide",
       "url": "https://example.com/j/1", "salary_text": "USD 70k",
       "posted_at": "2026-01-14", "ring": "ring1", "status": "pending",
       "fit_score": 82, "source": "ats:greenhouse",
       "discovered_at": "2026-01-14T09:00:00+00:00"}


class TestMcpExtras(unittest.TestCase):
    def test_score_strong_and_explainable(self):
        out = mcp_extras.score_job_fit(JOB, PROFILE, now=NOW)
        self.assertEqual(out["band"], "strong")
        self.assertEqual({f["factor"] for f in out["factors"]},
                         {"skills_overlap", "target_role", "whitelist",
                          "location_eligibility", "freshness"})
        self.assertTrue(out["meets_min_fit"])

    def test_blacklist_caps_to_skip(self):
        job = dict(JOB, title="Data Analyst (unpaid)")
        out = mcp_extras.score_job_fit(job, PROFILE, now=NOW)
        self.assertEqual((out["fit_score"], out["band"]), (0, "skip"))
        self.assertTrue(out["caps_applied"])

    def test_quality_clean_vs_ghost(self):
        self.assertEqual(
            mcp_extras.evaluate_lead_quality(JOB, now=NOW)["verdict"],
            "good")
        ghost = mcp_extras.evaluate_lead_quality(
            {"title": "Analyst", "description": "Apply."}, now=NOW)
        self.assertEqual(ghost["verdict"], "poor")
        codes = {i["code"] for i in ghost["issues"]}
        self.assertTrue({"missing_company", "thin_content",
                         "unknown_age"} <= codes)

    def test_intel_extracts_and_never_invents(self):
        job = dict(JOB, description=(
            "Fully remote. Pay GBP 50,000-65,000 per year. "
            "No sponsorship available. Apply by 2026-02-01. "
            "Contact hiring@example.com. 3 years experience with sql."))
        out = mcp_extras.extract_lead_intel(job, PROFILE)
        self.assertEqual(out["work_mode"], "remote")
        self.assertEqual((out["salary"]["currency"], out["salary"]["min"],
                          out["salary"]["max"]), ("GBP", 50000, 65000))
        self.assertTrue(out["no_sponsorship_stated"])
        self.assertEqual(out["deadline"], "2026-02-01")
        bare = mcp_extras.extract_lead_intel({"title": "X"})
        self.assertIsNone(bare["salary"])
        self.assertIsNone(bare["deadline"])

    def test_pending_and_tracker(self):
        jobs = [JOB, dict(JOB, id=2, status="applied",
                          applied_at="2026-01-10", fit_score=60),
                dict(JOB, id=3, status="interview",
                          applied_at="2026-01-09", fit_score=70)]
        pending = mcp_extras.get_pending_approvals(
            jobs, [{"id": 9, "job_id": 2, "status": "awaiting_review"}])
        self.assertEqual(pending["counts"], {"roles": 1, "packets": 1})
        summary = mcp_extras.get_tracker_summary(jobs)
        self.assertEqual((summary["applied"], summary["responses"]), (2, 1))
        self.assertEqual(summary["response_rate"], 0.5)

    def test_ats_fetch_honest_stub_and_injected_fetcher(self):
        stub = mcp_extras.ats_fetch("greenhouse", board="acme")
        self.assertEqual(stub["status"], "unavailable")
        self.assertEqual(stub["jobs"], [])
        self.assertIn("acme", stub["endpoint"])
        payload = {"jobs": [{"title": "Analyst", "absolute_url": "u",
                             "location": {"name": "Remote"},
                             "updated_at": "2026-01-14"}]}
        out = mcp_extras.ats_fetch(
            "greenhouse", board="acme",
            fetcher=lambda url: payload)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["jobs"][0]["location"], "Remote")
        self.assertEqual(mcp_extras.ats_fetch("linkedin")["status"],
                         "unsupported")

    def test_dispatch_and_definitions(self):
        names = [t["name"] for t in mcp_extras.TOOL_DEFINITIONS]
        self.assertEqual(names, ["score_job_fit", "evaluate_lead_quality",
                                 "extract_lead_intel",
                                 "get_pending_approvals",
                                 "get_tracker_summary", "ats_fetch"])
        ctx = {"jobs": [JOB], "packets": [], "profile": PROFILE}
        self.assertIn("fit_score",
                      mcp_extras.dispatch("score_job_fit",
                                          {"job_id": 1}, ctx))
        with self.assertRaises(ValueError):
            mcp_extras.dispatch("nope", {}, ctx)


class TestLLM(unittest.TestCase):
    def test_no_key_no_model_no_live_call(self):
        adapter = llm.get_adapter("anthropic", env={})
        self.assertFalse(adapter.is_configured())
        with self.assertRaises(llm.LLMNotConfigured):
            adapter.complete(llm.LLMRequest("tailor_resume", "hi"))
        with self.assertRaises(llm.LLMNotConfigured):
            adapter.complete(llm.LLMRequest("t", "hi", model="m"))
        keyed = llm.get_adapter("openai", env={"OPENAI_API_KEY": "x"})
        with self.assertRaises(llm.LLMError):  # live off by default
            keyed.complete(llm.LLMRequest("t", "hi", model="m"))

    def test_fake_transport_round_trip_all_providers(self):
        env = {"ANTHROPIC_API_KEY": "sekrit-key", "OPENAI_API_KEY": "sekrit-key",
               "GEMINI_API_KEY": "sekrit-key", "OPENROUTER_API_KEY": "sekrit-key"}
        canned = {
            "anthropic": {"content": [{"type": "text", "text": "ok"}],
                          "usage": {"input_tokens": 3,
                                    "output_tokens": 2}},
            "openai": {"choices": [{"message": {"content": "ok"}}],
                       "usage": {"prompt_tokens": 3,
                                 "completion_tokens": 2}},
            "google": {"candidates": [{"content": {"parts": [
                        {"text": "ok"}]}}],
                       "usageMetadata": {"promptTokenCount": 3,
                                         "candidatesTokenCount": 2}},
            "openrouter": {"choices": [{"message": {"content": "ok"}}],
                           "usage": {"prompt_tokens": 3,
                                     "completion_tokens": 2}},
            "ollama": {"message": {"content": "ok"},
                       "prompt_eval_count": 3, "eval_count": 2},
        }
        for provider, payload in canned.items():
            adapter = llm.get_adapter(provider, env=env)
            seen = {}

            def transport(url, headers, body, _p=payload, _s=seen):
                _s.update(url=url, body=body)
                return _p
            resp = adapter.complete(
                llm.LLMRequest("t", "hi", model="user-chosen-model"),
                transport=transport)
            self.assertEqual(resp.text, "ok", provider)
            self.assertEqual((resp.input_tokens, resp.output_tokens),
                             (3, 2), provider)
            self.assertNotIn("sekrit-key",
                             json.dumps(resp.__dict__, default=str),
                             provider)

    def test_statuses_never_leak_values(self):
        rows = llm.provider_statuses(env={"OPENAI_API_KEY": "sekrit"})
        self.assertNotIn("sekrit", json.dumps(rows))
        self.assertEqual({r["provider"] for r in rows},
                         {"anthropic", "openai", "google", "openrouter",
                          "ollama", "deepseek", "mistral", "groq",
                          "together", "xai"})


class TestRoutingAndCosts(unittest.TestCase):
    def test_task_model_map(self):
        cfg = routing.TaskModelMap.from_dict(
            {"tasks": {"tailor_resume": {"provider": "ollama",
                                         "model": "local-model"}},
             "default": {"provider": "openai", "model": "m"}})
        self.assertEqual(cfg.validate(), [])
        self.assertEqual(cfg.resolve("tailor_resume")["provider"], "ollama")
        self.assertEqual(cfg.resolve("score_fit")["model"], "m")
        self.assertIsNone(routing.TaskModelMap().resolve("score_fit"))
        bad = routing.TaskModelMap(mapping={"x": {"provider": "nope"}})
        self.assertTrue(bad.validate())
        example = routing.example_task_model_config()
        self.assertTrue(all(not e["model"]
                            for e in example["tasks"].values()))

    def test_cli_subscription_opt_in(self):
        off = routing.CLISubscriptionRouting()
        self.assertFalse(off.routes("tailor_resume"))
        self.assertIn("off by default", off.risk_warning)
        no_consent = routing.CLISubscriptionRouting(
            enabled=True, command="vendor-cli", tasks=("tailor_resume",))
        self.assertTrue(no_consent.validate())
        self.assertFalse(no_consent.routes("tailor_resume"))
        ok = routing.CLISubscriptionRouting.from_dict(
            {"enabled": True, "command": "claude",
             "tasks": ["tailor_resume"],
             "consent_at": "2026-01-15T10:00:00+00:00",
             "warning_acknowledged": True, "daily_cap": 5})
        self.assertTrue(ok.routes("tailor_resume"))
        refused = routing.CLISubscriptionRouting.from_dict(
            {"enabled": True, "command": "codex",
             "tasks": ["tailor_resume"],
             "consent_at": "2026-01-15T10:00:00+00:00",
             "warning_acknowledged": True, "daily_cap": 5})
        self.assertFalse(refused.routes("tailor_resume"))
        with self.assertRaises(ValueError):
            routing.CLISubscriptionRouting.from_dict(
                {"enabled": True, "password": "no"})

    def test_budget_hard_stop(self):
        tracker = costs.CostTracker(
            budget_cap=1.0, currency="USD",
            pricing={"openai/m": {"input_per_1k": 1.0,
                                  "output_per_1k": 2.0}})
        self.assertAlmostEqual(
            tracker.check_before("openai", "m", 100, 100), 0.3)
        tracker.record("openai", "m", "tailor_resume", 100, 100,
                       at="2026-01-15T10:00:00+00:00")
        with self.assertRaises(costs.BudgetExceeded):
            tracker.check_before("openai", "m", 1000, 1000)
        with self.assertRaises(ValueError):  # unpriced is never free
            tracker.check_before("openai", "other", 1, 1)
        summary = tracker.summary()
        self.assertEqual(summary["calls"], 1)
        self.assertAlmostEqual(summary["remaining"], 0.7)
        zero = costs.CostTracker(pricing={"p/m": {"input_per_1k": 1,
                                                  "output_per_1k": 1}})
        with self.assertRaises(costs.BudgetExceeded):
            zero.check_before("p", "m", 10, 10)


class TestDigestDashboard(unittest.TestCase):
    def test_digest_schedule_1_to_5(self):
        self.assertEqual(digest.DigestConfig(per_day=1).schedule(),
                         ["08:00"])
        self.assertEqual(digest.DigestConfig(per_day=5).schedule(),
                         ["08:00", "11:00", "14:00", "17:00", "20:00"])
        self.assertTrue(digest.DigestConfig(per_day=6).validate())
        with self.assertRaises(ValueError):
            digest.DigestConfig(per_day=0).schedule()

    def test_digest_build_and_template(self):
        out = digest.build_digest([JOB], [], digest.DigestConfig(per_day=2))
        self.assertIn("1 awaiting approval", out["subject"])
        self.assertIn("Nothing is sent without your approval", out["text"])
        custom = digest.build_digest(
            [JOB], [], digest.DigestConfig(
                template="Pending: $pending_roles ($unknown stays)"))
        self.assertIn("Pending: 1", custom["text"])

    def test_digest_names_discarded_handoff_roles(self):
        gone = dict(JOB, id=9, status="discarded",
                    workflow_stage="discarded",
                    discard_reason="CAPTCHA stop")
        out = digest.build_digest([JOB, gone], [],
                                  digest.DigestConfig(per_day=1))
        self.assertIn("Discarded (needs handoff)", out["text"])
        self.assertIn("CAPTCHA stop", out["text"])
        self.assertEqual(out["values"]["discarded_count"], 1)
        self.assertEqual(out["values"]["pending_roles"], 1)

    def test_dashboard_journal_sources_panel(self):
        jobs = [JOB, dict(JOB, id=2, status="applied", fit_score=45,
                          applied_at="2026-01-14T10:00:00+00:00")]
        stats = dashboard.aggregate_dashboard(jobs, now=NOW)
        self.assertEqual(stats["pending_approval"], 1)
        self.assertEqual(stats["applied_this_week"], 1)
        self.assertEqual(stats["fit_distribution"]["70-100"], 1)
        journal = dashboard.today_journal(
            [{"at": "2026-01-15T09:00:00+00:00", "type": "discovered",
              "message": "found 3"},
             {"at": "2026-01-14T09:00:00+00:00", "type": "old"}],
            now=NOW)
        self.assertEqual(journal["total"], 1)
        screen = dashboard.sources_screen(
            [{"name": "ats:greenhouse", "enabled": True,
              "last_success_at": "2026-01-15T08:00:00+00:00"},
             {"name": "rss", "enabled": True, "error_count": 5,
              "last_success_at": "2026-01-10T08:00:00+00:00"},
             {"name": "off", "enabled": False}], jobs, now=NOW)
        health = {r["name"]: r["health"] for r in screen["sources"]}
        self.assertEqual(health, {"ats:greenhouse": "healthy",
                                  "rss": "degraded", "off": "disabled"})
        panel = dashboard.targeting_automation_panel(
            {"target_roles": ["data analyst"]},
            {"automation_level": "auto", "auto_apply_enabled": True})
        self.assertEqual(panel["automation"]["level_effective"],
                         "approve_each")
        self.assertFalse(panel["automation"]["auto_apply_enabled"])
        self.assertTrue(panel["warnings"])


class TestSnippetsEvalsReleaseCampaigns(unittest.TestCase):
    def test_dark_mode_and_banner(self):
        self.assertIn('data-theme="dark"', ui_snippets.DARK_MODE_CSS)
        self.assertIn("prefers-color-scheme", ui_snippets.DARK_MODE_CSS)
        self.assertIn("jaw-theme", ui_snippets.THEME_TOGGLE_JS)
        banner = ui_snippets.readiness_banner(
            ui_snippets.readiness_checks(user_token_present=False))
        self.assertIn("readiness blocked", banner)
        self.assertNotIn("<script>", ui_snippets.readiness_banner(
            [{"name": "<script>", "ok": True, "detail": "x"}]))
        ok = ui_snippets.readiness_banner(ui_snippets.readiness_checks(
            user_token_present=True, profile_present=True,
            master_resume_present=True))
        self.assertIn("readiness ok", ok)

    def test_evals_and_contracts_pass(self):
        result = evals.run_evals()
        self.assertEqual(result["failed"], 0, result)
        contracts = evals.contract_checks()
        self.assertEqual(contracts["failed"], 0, contracts)

    def test_release_manifest_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("alpha")
            (root / "sub").mkdir()
            (root / "sub" / "b.txt").write_text("beta")
            out = release.write_release_files(root, "0.3.0",
                                              generated_at="2026-01-15")
            self.assertEqual(out["file_count"], 2)
            manifest = json.loads(Path(out["manifest"]).read_text(encoding="utf-8"))
            self.assertTrue(release.verify_manifest(root, manifest)["ok"])
            (root / "a.txt").write_text("changed")
            drift = release.verify_manifest(root, manifest)
            self.assertFalse(drift["ok"])
            self.assertEqual(drift["problems"][0]["problem"],
                             "checksum_mismatch")

    def test_campaign_presets_generic(self):
        names = {p["name"] for p in campaigns.list_presets()}
        self.assertIn("paid_internship", names)
        merged = campaigns.apply_preset(
            {"targeting": {"min_fit": 80}}, "focused_search")
        self.assertEqual(merged["targeting"]["min_fit"], 80)  # user wins
        self.assertFalse(merged["comp_floor_set"])
        self.assertIn("No compensation floor", merged["note"])
        with self.assertRaises(ValueError):
            campaigns.get_preset("nope")


if __name__ == "__main__":
    unittest.main()
