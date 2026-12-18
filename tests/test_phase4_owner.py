"""Phase 4 owner slice tests (rows 17, 37, 51, 61, 72, 73, 75, 76,
79, 95), landed in the repo with call-site wiring tests.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from discovery import health_ui
from jaw_platform import adapters_extra as adapters
from jaw_platform import cli_routing
from jaw_platform import model_catalog as catalog
from pipeline import greenhouse_allowlist as greenhouse
from pipeline import notion_publish as notion
from writing.jaw_writing import resume_templates as templates


class GreenhouseAllowlistTest(unittest.TestCase):
    def test_six_exact_hosts_pass(self):
        self.assertEqual(len(greenhouse.GREENHOUSE_HOSTS), 6)
        for host in greenhouse.GREENHOUSE_HOSTS:
            verdict = greenhouse.greenhouse_verdict(
                f"https://{host}/acme/jobs/1")
            self.assertTrue(verdict["allowed"], host)

    def test_sixteen_lookalikes_refuse(self):
        lookalikes = [
            "https://evilboards.greenhouse.io/acme/jobs/1",
            "https://boards.greenhouse.io.evil.com/acme/jobs/1",
            "https://boards-greenhouse.io/acme/jobs/1",
            "https://greenhouse.io.evil.com/acme/jobs/1",
            "https://job-boards.greenhouse.io.evil.com/acme",
            "https://boards.eu.greenhouse.io.evil.com/acme",
            "https://www.boards.greenhouse.io/acme/jobs/1",
            "https://boards.greenhouse.com/acme/jobs/1",
            "https://greenhouse-boards.io/acme/jobs/1",
            "https://boardsgreenhouse.io/acme/jobs/1",
            "https://boards.greenhouse.io@evil.com/acme/jobs/1",
            "https://boards.greenhouse.io:8443/acme/jobs/1",
            "http://boards.greenhouse.io/acme/jobs/1",
            "https://stripe.com/jobs/search?gh_jid=1",
            "https://careers.airbnb.com/positions/1?gh_jid=1",
            "https://app.careerpuck.com/job-board/lyft/job/1",
        ]
        self.assertEqual(len(lookalikes), 16)
        for url in lookalikes:
            verdict = greenhouse.greenhouse_verdict(url)
            self.assertFalse(verdict["allowed"], url)

    def test_embedded_host_is_exact_and_per_company(self):
        embedded = {"stripe": "stripe.com"}
        ok = greenhouse.greenhouse_verdict(
            "https://stripe.com/jobs/search?gh_jid=1",
            company="stripe", embedded_hosts=embedded)
        self.assertTrue(ok["allowed"])
        wrong_company = greenhouse.greenhouse_verdict(
            "https://stripe.com/jobs/search?gh_jid=1",
            company="airbnb", embedded_hosts=embedded)
        self.assertFalse(wrong_company["allowed"])
        subdomain = greenhouse.greenhouse_verdict(
            "https://careers.stripe.com/jobs/1",
            company="stripe", embedded_hosts=embedded)
        self.assertFalse(subdomain["allowed"])


class SourceHealthUITest(unittest.TestCase):
    def test_degraded_shows_with_failure_count(self):
        runs = [
            {"source": "greenhouse", "status": "ok",
             "started_at": "2026-12-15T06:00:00Z", "found_count": 9},
            {"source": "greenhouse", "status": "failed",
             "started_at": "2026-12-16T06:00:00Z"},
            {"source": "greenhouse", "status": "failed",
             "started_at": "2026-12-17T06:00:00Z"},
            {"source": "greenhouse", "status": "error",
             "started_at": "2026-12-18T06:00:00Z"},
        ]
        rows = health_ui.source_health_ui_rows(
            runs, known_sources=["lever"],
            now="2026-12-18T07:00:00Z")
        by_source = {row["source"]: row for row in rows}
        self.assertEqual(by_source["greenhouse"]["label"], "degraded")
        self.assertTrue(by_source["greenhouse"]["degraded"])
        self.assertEqual(by_source["greenhouse"]["failures"], 3)
        self.assertEqual(
            by_source["greenhouse"]["consecutive_failures"], 3)
        self.assertEqual(by_source["lever"]["label"], "never run")
        page = health_ui.render_source_health_html(rows)
        self.assertIn("degraded", page)
        self.assertIn(">3<", page)


PROFILE = {
    "name": "Ada Example",
    "contact": {"email": "ada@example.com", "phone": "+234 800 000",
                "location": "Lagos, Nigeria"},
    "sections": [
        {"heading": "Experience",
         "lines": ["Product Manager, Example Co, 2022 to 2026",
                   "Shipped a payments dashboard used by 40 teams"]},
        {"heading": "Education",
         "lines": ["BSc Computer Science, Example University"]},
    ],
}


class ResumeTemplatesTest(unittest.TestCase):
    def test_both_templates_pass_ats_checks(self):
        for template in templates.TEMPLATES:
            result = templates.ats_template_checks(
                PROFILE, template=template)
            self.assertTrue(result["passed"], result)
            rendered = templates.render_template_latex(
                PROFILE, template=template)
            self.assertTrue(
                rendered["text"].startswith("Ada Example\n"))
            self.assertIn("glyphtounicode", rendered["latex"])

    def test_master_design_kept_for_existing_users(self):
        with self.assertRaises(templates.MasterDesignKept):
            templates.render_template_latex(
                PROFILE, template="classic-style", has_master=True)


class CLIRoutingTest(unittest.TestCase):
    def test_codex_refused_even_with_consent(self):
        routing = cli_routing.CLIRouting(
            enabled=True, command="codex", tasks=("tailor_resume",),
            consent_at="2026-12-18T08:00:00+01:00",
            warning_acknowledged=True, daily_cap=5)
        errors = routing.validate()
        self.assertTrue(any("Codex stays out" in e for e in errors))
        self.assertFalse(routing.routes("tailor_resume"))

    def test_opt_in_needs_consent_warning_and_cap(self):
        routing = cli_routing.CLIRouting(
            enabled=True, command="claude", tasks=("score_fit",))
        self.assertEqual(len(routing.validate()), 3)
        routing.consent_at = "2026-12-18T08:00:00+01:00"
        routing.warning_acknowledged = True
        routing.daily_cap = 2
        self.assertEqual(routing.validate(), [])
        self.assertTrue(routing.routes("score_fit"))
        routing.record_call()
        routing.record_call()
        self.assertFalse(routing.routes("score_fit"))

    def test_credentials_refused_in_config(self):
        with self.assertRaises(ValueError):
            cli_routing.CLIRouting.from_dict({"api_key": "x"})


FAKE_CATALOG = {
    "anthropic": {"models": {
        "model-a": {"cost": {"input": 1.0, "output": 5.0},
                    "limit": {"context": 200000}},
        "model-b": {"cost": {"input": 3.0, "output": 15.0},
                    "limit": {"context": 200000}},
    }},
    "openai": {"models": {
        "model-c": {"cost": {"input": 0.5, "output": 2.0},
                    "limit": {"context": 128000}},
    }},
}


class ModelCatalogTest(unittest.TestCase):
    def test_validate_task_map_against_catalog(self):
        good = {"tasks": {"score_fit": {
            "provider": "openai", "model": "model-c"}},
            "default": {"provider": "", "model": ""}}
        self.assertEqual(
            catalog.validate_task_map(FAKE_CATALOG, good), [])
        bad = {"tasks": {"tailor_resume": {
            "provider": "anthropic", "model": "model-zzz"}}}
        errors = catalog.validate_task_map(FAKE_CATALOG, bad)
        self.assertEqual(len(errors), 1)
        self.assertIn("tailor_resume", errors[0])

    def test_pricing_converts_per_million_to_per_1k(self):
        pricing = catalog.pricing_for_cost_tracker(
            FAKE_CATALOG, "anthropic", "model-a")
        self.assertEqual(pricing, {"input_per_1k": 0.001,
                                   "output_per_1k": 0.005})
        self.assertIsNone(catalog.pricing_for_cost_tracker(
            FAKE_CATALOG, "anthropic", "missing"))

    def test_suggestions_ranked_cheap_first(self):
        rows = catalog.suggest_models(FAKE_CATALOG, "score_fit")
        self.assertEqual(rows[0]["model"], "model-c")

    def test_extra_adapters_register(self):
        names = adapters.register_adapters()
        self.assertEqual(names, ["deepseek", "groq", "mistral",
                                 "together", "xai"])
        for cls in adapters.EXTRA_ADAPTERS.values():
            self.assertTrue(cls.endpoint.startswith("https://"))
            self.assertTrue(cls.env_keys)


class NotionPublishTest(unittest.TestCase):
    ROWS = [{
        "title": "Product Manager", "company": "Example Co",
        "status": "applied", "applied_date": "2026-12-18",
        "apply_url": "https://job-boards.greenhouse.io/acme/jobs/1",
        "resume_text": "SECRET DOCUMENT BODY",
        "cover_letter": "SECRET LETTER", "notes": "private note",
    }]

    def test_dry_run_first_and_metadata_only(self):
        result = notion.publish(self.ROWS, database_id="db-1")
        self.assertTrue(result["dry_run"])
        self.assertEqual(result["pages"], 1)
        blob = str(result["payloads"])
        self.assertNotIn("SECRET", blob)
        self.assertNotIn("private note", blob)
        self.assertEqual(result["dropped_keys"],
                         ["cover_letter", "notes", "resume_text"])

    def test_live_without_token_pauses_and_sends_nothing(self):
        sent = []
        with self.assertRaises(notion.NotionNotConfigured):
            notion.publish(
                self.ROWS, database_id="db-1", dry_run=False,
                env={}, transport=lambda *a: sent.append(a))
        self.assertEqual(sent, [])

    def test_live_with_injected_transport(self):
        calls = []

        def fake(method, url, headers, body):
            calls.append((method, url, headers, body))
            return {"id": "page-1", "url": "https://notion.so/p1"}

        result = notion.publish(
            self.ROWS, database_id="db-1", dry_run=False,
            token="test-token", transport=fake)
        self.assertEqual(result["pages"], 1)
        self.assertEqual(calls[0][0], "POST")
        self.assertNotIn("test-token", str(result["payloads"]))


class WiringTest(unittest.TestCase):
    """Call sites, not just modules: tiers, provider status, routing
    validation at config load, catalog pricing into the cost tracker.
    """

    def test_lookalike_greenhouse_hands_off_never_clean(self):
        from pipeline.tiers import classify_submission
        for url in ("https://boards.greenhouse.io.evil.com/acme",
                    "https://evilboards.greenhouse.io/acme",
                    "http://boards.greenhouse.io/acme"):
            decision = classify_submission(url)
            self.assertEqual(decision.tier, "handoff", url)
            self.assertIn("greenhouse_lookalike_refused",
                          decision.reasons)
        exact = classify_submission(
            "https://job-boards.greenhouse.io/acme/jobs/1")
        self.assertEqual(exact.tier, "clean")
        embedded = classify_submission(
            "https://stripe.com/jobs/search?gh_jid=1",
            company="stripe",
            embedded_hosts={"stripe": "stripe.com"})
        self.assertEqual(embedded.tier, "clean")
        unregistered = classify_submission(
            "https://stripe.com/jobs/search?gh_jid=1")
        self.assertEqual(unregistered.tier, "handoff")

    def test_other_ats_lookalikes_never_clean(self):
        from pipeline.tiers import classify_submission
        for url in ("https://lever.co.evil.example/acme",
                    "https://evil-lever.co/acme",
                    "https://jobs.ashbyhq.com.evil.example/acme",
                    "https://apply.workable.com.evil.example/acme",
                    "https://smartrecruiters.com.evil.example/acme"):
            decision = classify_submission(url)
            self.assertEqual(decision.tier, "handoff", url)
        for url, tier in (
                ("https://jobs.lever.co/acme", "clean"),
                ("https://jobs.ashbyhq.com/acme", "clean"),
                ("https://acme.personio.de/job/1", "conditional"),
                ("https://acme.myworkdayjobs.com/job/1",
                 "conditional")):
            self.assertEqual(classify_submission(url).tier, tier, url)

    def test_provider_status_and_routing_see_extra_adapters(self):
        from jaw_platform import llm, routing
        names = {row["provider"]
                 for row in llm.provider_statuses(env={})}
        self.assertTrue({"deepseek", "mistral", "groq", "together",
                         "xai"} <= names)
        cfg = routing.TaskModelMap.from_dict(
            {"tasks": {"score_fit": {"provider": "deepseek",
                                     "model": "user-chosen"}}})
        self.assertEqual(cfg.validate(), [])

    def test_catalog_check_at_config_load_and_pricing_feed(self):
        from jaw_platform import costs, routing
        good = {"tasks": {"score_fit": {"provider": "openai",
                                        "model": "model-c"}}}
        loaded = routing.TaskModelMap.from_dict(
            good, catalog=FAKE_CATALOG)
        self.assertEqual(loaded.validate(catalog=FAKE_CATALOG), [])
        bad = {"tasks": {"score_fit": {"provider": "openai",
                                       "model": "missing"}}}
        with self.assertRaises(ValueError):
            routing.TaskModelMap.from_dict(bad, catalog=FAKE_CATALOG)
        tracker = costs.CostTracker(budget_cap=0.0)
        missing = tracker.load_catalog_pricing(
            FAKE_CATALOG,
            [("anthropic", "model-a"), ("anthropic", "missing")])
        self.assertEqual(missing, ["anthropic/missing"])
        self.assertIn("anthropic/model-a", tracker.pricing)
        # $0 cap still refuses every paid call.
        with self.assertRaises(costs.BudgetExceeded):
            tracker.check_before("anthropic", "model-a", 100, 100)

    def test_cli_subscription_name_delegates_to_guard(self):
        from jaw_platform import routing
        codex = routing.CLISubscriptionRouting.from_dict(
            {"enabled": True, "command": "codex",
             "tasks": ["tailor_resume"],
             "consent_at": "2026-12-18T08:00:00+01:00",
             "warning_acknowledged": True, "daily_cap": 5})
        self.assertTrue(any("Codex stays out" in e
                            for e in codex.validate()))
        self.assertFalse(codex.routes("tailor_resume"))



class TemplateCompileFixtureTest(unittest.TestCase):
    """Rows 37/38 compile proof: fixture compiler, labelled mock."""

    def test_compile_with_fixture_compiler(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            def fixture_compiler(tex_path, out_dir):
                # Labelled mock: stands in for pdflatex in tests only.
                Path(out_dir, "resume.pdf").write_bytes(
                    b"%PDF-1.4 fixture\n%%EOF\n")
                return {"status": "ok", "compiler": "fixture-mock",
                        "pdf": str(Path(out_dir, "resume.pdf"))}
            for template in templates.TEMPLATES:
                result = templates.compile_template(
                    PROFILE, tmp, template=template,
                    compiler=fixture_compiler)
                self.assertEqual(result["pdf"]["status"], "ok")
                self.assertEqual(result["pdf"]["compiler"],
                                 "fixture-mock")
                self.assertTrue(result["checks"]["passed"])
                self.assertTrue(Path(result["tex"]).exists())
                self.assertTrue(Path(result["text"]).exists())

    def test_missing_renderer_is_labelled_fallback(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("shutil.which", return_value=None):
                result = templates.compile_template(PROFILE, tmp)
            self.assertEqual(result["pdf"]["status"],
                             "renderer_missing")
            self.assertIn("labelled", result["pdf"]["detail"])

    def test_old_template_names_still_work(self):
        rendered = templates.render_template_latex(
            PROFILE, template="jakes-style")
        self.assertEqual(rendered["template"], "classic-style")


if __name__ == "__main__":
    unittest.main()
