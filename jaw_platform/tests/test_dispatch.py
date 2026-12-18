"""Dispatch wiring fixture proof (rows 72, 73, 75, 76).

Every provider and CLI call here is a labelled mock: fake
transports and a fake CLI runner, no network, no real key.
"""
import unittest

from jaw_platform import dispatch
from jaw_platform.costs import BudgetExceeded
from jaw_platform.llm import LLMError

CATALOG = {
    "deepseek": {"models": {"model-a": {
        "cost": {"input": 1.0, "output": 2.0}}}},
    "openai": {"models": {"model-c": {
        "cost": {"input": 0.5, "output": 1.0}}}},
}


def fake_transport_factory(seen):
    def transport(url, headers, body):
        seen.append((url, headers, body))
        return {"model": body["model"],
                "choices": [{"message": {"content": "tailored text"}}],
                "usage": {"prompt_tokens": 100,
                          "completion_tokens": 50}}
    return transport


class DispatchTest(unittest.TestCase):
    def test_catalog_validated_at_load_and_pricing_wired(self):
        task_map, cli, tracker = dispatch.load_config(
            {"tasks": {"tailor_resume": {
                "provider": "deepseek", "model": "model-a"}},
             "budget_cap": 1.0}, catalog=CATALOG)
        self.assertIn("deepseek/model-a", tracker.pricing)
        with self.assertRaises(ValueError):
            dispatch.load_config(
                {"tasks": {"tailor_resume": {
                    "provider": "deepseek", "model": "retired"}}},
                catalog=CATALOG)

    def test_provider_fixture_tailoring_all_extra_adapters(self):
        for provider in ("deepseek", "mistral", "groq", "together",
                         "xai"):
            seen = []
            task_map, cli, tracker = dispatch.load_config(
                {"tasks": {"tailor_resume": {
                    "provider": provider, "model": "user-model"}},
                 "budget_cap": 1.0})
            tracker.pricing[f"{provider}/user-model"] = {
                "input_per_1k": 0.001, "output_per_1k": 0.002}
            env = {f"{provider.upper()}_API_KEY": "fixture-key"}
            result = dispatch.complete_task(
                "tailor_resume", "Tailor this resume.",
                task_map=task_map, cli=cli, tracker=tracker, env=env,
                transport=fake_transport_factory(seen))
            self.assertEqual(result["route"], "provider", provider)
            self.assertEqual(result["text"], "tailored text")
            self.assertGreater(result["cost"], 0)
            self.assertTrue(seen[0][0].startswith("https://"))
            self.assertNotIn("fixture-key", str(result))

    def test_zero_budget_refuses_before_transport(self):
        seen = []
        task_map, cli, tracker = dispatch.load_config(
            {"tasks": {"tailor_resume": {
                "provider": "deepseek", "model": "model-a"}},
             "budget_cap": 0.0}, catalog=CATALOG)
        with self.assertRaises(BudgetExceeded):
            dispatch.complete_task(
                "tailor_resume", "Tailor.",
                task_map=task_map, cli=cli, tracker=tracker,
                env={"DEEPSEEK_API_KEY": "fixture-key"},
                transport=fake_transport_factory(seen))
        self.assertEqual(seen, [])

    def test_cli_fixture_routing_and_cap(self):
        task_map, cli, tracker = dispatch.load_config(
            {"cli": {"enabled": True, "command": "claude",
                     "tasks": ["score_fit"],
                     "consent_at": "2026-12-18T08:00:00+01:00",
                     "warning_acknowledged": True, "daily_cap": 1}})
        calls = []

        def fake_runner(command, prompt):
            calls.append((command, prompt))
            return "fixture cli output, labelled mock"

        result = dispatch.complete_task(
            "score_fit", "Score this.", task_map=task_map, cli=cli,
            tracker=tracker, cli_runner=fake_runner)
        self.assertEqual(result["route"], "cli")
        self.assertEqual(calls, [("claude", "Score this.")])
        # Cap reached: no second CLI call, and no provider configured.
        with self.assertRaises(LLMError):
            dispatch.complete_task(
                "score_fit", "Score again.", task_map=task_map,
                cli=cli, tracker=tracker, cli_runner=fake_runner)
        self.assertEqual(len(calls), 1)

    def test_no_route_configured_is_agent_driven_default(self):
        task_map, cli, tracker = dispatch.load_config({})
        with self.assertRaises(LLMError):
            dispatch.complete_task(
                "score_fit", "Score.", task_map=task_map, cli=cli,
                tracker=tracker)


if __name__ == "__main__":
    unittest.main()
