"""Phase 4 instrument tools: KPIs, activity, graph, routing, delta,
follow-ups, transition log. Synthetic data only, rules only."""
import json
import unittest

from test_addendum import AddendumCase


class InstrumentToolsTest(AddendumCase):
    def test_kpis_activity_and_transition_log(self):
        job_id = self.save_job()
        kpis = self.ok("dashboard_kpis")
        self.assertTrue(kpis["reconciliation"]["ok"])
        self.assertEqual(
            sum(kpis["by_status"].values()), kpis["total_jobs"])
        stream = self.ok("activity_stream", {"limit": 20})
        self.assertGreater(stream["total"], 0)
        log = self.ok("transition_log",
                      {"entity": "job", "entity_id": job_id})
        self.assertTrue(log["immutable"])
        self.assertGreaterEqual(log["count"], 1)

    def test_graph_routing_followups_delta(self):
        self.save_job()
        graph = self.ok("claims_graph")
        self.assertIn("counts", graph)
        routing = self.ok("provider_routing_status")
        self.assertTrue(routing["rules_only"])
        self.assertFalse(routing["secrets_rendered"])
        self.assertNotIn("api_key", json.dumps(routing).lower())
        queue = self.ok("followup_queue")
        self.assertIn("due", queue)
        first = self.ok("delta_digest", {"record_snapshot": True})
        self.assertTrue(first["recorded"])
        second = self.ok("delta_digest")
        self.assertFalse(second["baseline"])
        self.assertFalse(second["recorded"])

    def test_tools_list_is_93_with_instrument_tools(self):
        response = self.srv.handle({"jsonrpc": "2.0", "id": 1,
                                    "method": "tools/list"})
        tools = response["result"]["tools"]
        self.assertEqual(len(tools), 93)
        names = {t["name"] for t in tools}
        self.assertTrue({
            "dashboard_kpis", "activity_stream", "claims_graph",
            "provider_routing_status", "delta_digest",
            "followup_queue", "transition_log"} <= names)


if __name__ == "__main__":
    unittest.main()
