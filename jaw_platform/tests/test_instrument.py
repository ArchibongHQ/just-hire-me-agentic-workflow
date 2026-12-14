"""Phase 4 instrument tests: KPIs, activity, claims graph, palette
safety classes, provider routing allowlist, delta digest, follow-ups,
SSE auth and framing. Stdlib only, synthetic data only."""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from jaw_platform import instrument  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)

JOBS = [
    {"id": 1, "title": "Nurse", "company": "Acme Care",
     "status": "pending", "ring": "ring1", "fit_score": 82,
     "source": "ats:greenhouse", "created_at": "2026-12-14T08:00:00+00:00"},
    {"id": 2, "title": "Nurse Lead", "company": "Beta Health",
     "status": "approved", "ring": "ring2", "fit_score": 74,
     "source": "ats:lever", "created_at": "2026-12-13T08:00:00+00:00"},
    {"id": 3, "title": "Staff Nurse", "company": "Gamma Clinic",
     "status": "applied", "ring": "ring2", "fit_score": 88,
     "source": "ats:greenhouse",
     "applied_at": "2026-12-10T09:00:00+00:00",
     "follow_up_date": "2026-12-13",
     "created_at": "2026-12-09T08:00:00+00:00"},
    {"id": 4, "title": "Ward Nurse", "company": "Delta Trust",
     "status": "applied", "ring": "ring3", "fit_score": 61,
     "source": "rss", "applied_at": "2026-12-01T09:00:00+00:00",
     "latest_word": "Interview booked",
     "created_at": "2026-11-30T08:00:00+00:00"},
    {"id": 5, "title": "Portal Nurse", "company": "Epsilon",
     "status": "discarded", "ring": "ring1", "fit_score": 90,
     "source": "ats:lever", "discard_reason": "needs handoff",
     "created_at": "2026-12-14T07:00:00+00:00"},
    {"id": 6, "title": "Clinic Nurse", "company": "Zeta",
     "status": "skipped", "ring": "unknown", "fit_score": 40,
     "source": "rss", "created_at": "2026-12-12T08:00:00+00:00"},
]
PACKETS = [
    {"id": 11, "job_id": 2, "status": "ready"},
    {"id": 12, "job_id": 3, "status": "submitted"},
]
EVIDENCE = [
    {"id": 21, "job_id": 3, "completeness": "complete"},
    {"id": 22, "job_id": 4, "completeness": "incomplete"},
]
NOTIFICATIONS = [
    {"id": 31, "job_id": 3, "status": "sent"},
    {"id": 32, "job_id": 4, "status": "pending"},
]
EVENTS = [
    {"id": 41, "type": "job_status", "message": "Job 2 approved.",
     "job_id": 2, "created_at": "2026-12-14T10:00:00+00:00",
     "metadata": {"agent": "reviewer", "source": "ui"}},
    {"id": 42, "type": "scan", "message": "Greenhouse sweep done.",
     "job_id": None, "created_at": "2026-12-14T09:00:00+00:00",
     "metadata": {"agent": "hunter", "source": "ats:greenhouse"}},
]
SCAN_RUNS = [
    {"id": 51, "source": "ats:lever", "status": "ok",
     "started_at": "2026-12-14T08:30:00+00:00",
     "finished_at": "2026-12-14T08:31:00+00:00",
     "found_count": 9, "saved_count": 4},
]
TRANSITIONS = [
    {"id": 61, "entity": "job", "entity_id": 2,
     "from_status": "pending", "to_status": "approved",
     "actor": "user", "reason": "", "created_at": "2026-12-14T10:00:00+00:00"},
]
CLAIMS = [
    {"id": 1, "kind": "experience", "text": "Ran ward rounds",
     "reviewed": 1, "source_id": 7},
    {"id": 2, "kind": "skill", "text": "IV cannulation",
     "reviewed": 1, "source_id": 7},
    {"id": 3, "kind": "skill", "text": "Triage under pressure",
     "reviewed": 0, "source_id": 7},
]
EDGES = [{"id": 1, "from_claim_id": 1, "to_claim_id": 2,
          "relation": "supports"}]
SOURCES = [{"id": 7, "label": "Alex notes", "kind": "manual"}]


class TestKpis(unittest.TestCase):
    def test_kpis_reconcile(self):
        kpis = instrument.compute_kpis(
            JOBS, packets=PACKETS, evidence=EVIDENCE,
            notifications=NOTIFICATIONS, now=NOW)
        self.assertEqual(kpis["total_jobs"], 6)
        self.assertEqual(sum(kpis["by_status"].values()), 6)
        self.assertEqual(kpis["by_status"]["discarded"], 1)
        self.assertEqual(kpis["applied_total"], 2)
        self.assertEqual(kpis["responses_total"], 1)
        self.assertEqual(kpis["response_rate"], 0.5)
        self.assertEqual(kpis["packets_ready"], 1)
        self.assertEqual(kpis["evidence_complete"], 1)
        self.assertEqual(kpis["evidence_incomplete"], 1)
        self.assertEqual(kpis["alerts_pending"], 1)
        self.assertEqual(kpis["alerts_sent"], 1)
        self.assertEqual(kpis["followups_due"], 1)
        self.assertTrue(kpis["reconciliation"]["ok"])
        self.assertTrue(all(kpis["reconciliation"]["checks"].values()))

    def test_empty_kpis_are_zero_not_errors(self):
        kpis = instrument.compute_kpis([], now=NOW)
        self.assertEqual(kpis["total_jobs"], 0)
        self.assertEqual(kpis["response_rate"], 0.0)
        self.assertTrue(kpis["reconciliation"]["ok"])


class TestActivity(unittest.TestCase):
    def test_stream_merges_and_attributes(self):
        stream = instrument.activity_stream(
            events=EVENTS, scan_runs=SCAN_RUNS,
            transitions=TRANSITIONS, notifications=NOTIFICATIONS,
            limit=50)
        kinds = [e["kind"] for e in stream["entries"]]
        self.assertIn("event", kinds)
        self.assertIn("scan", kinds)
        self.assertIn("transition", kinds)
        ats = [e["at"] for e in stream["entries"]]
        self.assertEqual(ats, sorted(ats, reverse=True))
        self.assertEqual(stream["by_agent"]["reviewer"], 1)
        self.assertEqual(stream["by_source"]["ats:greenhouse"], 1)
        self.assertEqual(stream["by_source"]["ats:lever"], 1)

    def test_stream_empty(self):
        stream = instrument.activity_stream()
        self.assertEqual(stream["entries"], [])
        self.assertEqual(stream["total"], 0)


class TestClaimsGraph(unittest.TestCase):
    def test_graph_nodes_edges_degrees(self):
        graph = instrument.claims_graph(CLAIMS, EDGES, SOURCES)
        self.assertEqual(graph["counts"]["claims"], 3)
        self.assertEqual(graph["counts"]["edges"], 1)
        self.assertEqual(graph["counts"]["orphans"], 1)
        self.assertEqual(graph["counts"]["reviewed"], 2)
        node = {n["id"]: n for n in graph["nodes"]}[1]
        self.assertEqual(node["degree"], 1)
        self.assertIn("x", node)
        self.assertIn("y", node)
        self.assertFalse(graph["truncated"])

    def test_graph_caps_nodes_honestly(self):
        many = [dict(CLAIMS[0], id=i, text=f"Claim {i}")
                for i in range(1, 80)]
        graph = instrument.claims_graph(many, [], SOURCES, cap=10)
        self.assertEqual(len(graph["nodes"]), 10)
        self.assertTrue(graph["truncated"])
        self.assertEqual(graph["counts"]["claims"], 79)


class TestPalette(unittest.TestCase):
    def test_palette_safety_classes(self):
        palette = instrument.command_palette("", jobs=JOBS)
        classes = {c["safety_class"] for c in palette["commands"]}
        self.assertIn("navigate", classes)
        self.assertIn("read", classes)
        for command in palette["commands"]:
            self.assertIn(command["safety_class"],
                          instrument.PALETTE_SAFETY_CLASSES)
            # The palette never executes a mutation itself.
            self.assertFalse(command["executes_mutation"])
            if command["safety_class"] in ("user_action", "forbidden"):
                self.assertTrue(command["requires_unlock"])
        forbidden = [c for c in palette["commands"]
                     if c["safety_class"] == "forbidden"]
        self.assertTrue(forbidden)
        for command in forbidden:
            self.assertFalse(command["enabled"])
            self.assertTrue(command["reason"])

    def test_palette_search_filters(self):
        palette = instrument.command_palette("tracker", jobs=JOBS)
        titles = " ".join(c["title"].lower()
                           for c in palette["commands"])
        self.assertIn("tracker", titles)
        none = instrument.command_palette("zzzznope", jobs=JOBS)
        self.assertEqual(none["commands"], [])


class TestProviderRouting(unittest.TestCase):
    def test_rules_only_default(self):
        view = instrument.provider_routing_view()
        self.assertTrue(view["rules_only"])
        self.assertIn("Rules only", view["banner"])
        for step in view["steps"]:
            self.assertEqual(step["provider"], "rules")
            self.assertTrue(step["allowed"])

    def test_allowlist_rejects_unknown_provider(self):
        view = instrument.provider_routing_view(
            config={"score_fit": {"provider": "mystery-cloud",
                                  "model": "x"}})
        step = {s["step"]: s for s in view["steps"]}["score_fit"]
        self.assertFalse(step["allowed"])
        self.assertEqual(step["effective_provider"], "rules")
        self.assertTrue(view["errors"])

    def test_secrets_never_rendered(self):
        secret = "sk-live-EXAMPLESECRETVALUE"
        view = instrument.provider_routing_view(
            config={"tailor_resume": {
                "provider": "ollama", "model": "local-model",
                "api_key": secret, "token": secret}},
            configured={"ollama": True})
        blob = json.dumps(view)
        self.assertNotIn(secret, blob)
        self.assertNotIn("api_key", blob)
        step = {s["step"]: s for s in view["steps"]}["tailor_resume"]
        self.assertEqual(step["provider"], "ollama")
        self.assertTrue(step["configured"])
        self.assertFalse(view["rules_only"])

    def test_unconfigured_provider_falls_back_to_rules(self):
        view = instrument.provider_routing_view(
            config={"score_fit": {"provider": "ollama",
                                  "model": "local-model"}},
            configured={"ollama": False})
        step = {s["step"]: s for s in view["steps"]}["score_fit"]
        self.assertEqual(step["effective_provider"], "rules")
        self.assertIn("not configured", step["note"])


class TestDeltaDigest(unittest.TestCase):
    def test_first_run_is_baseline(self):
        snap = instrument.kpi_snapshot(
            instrument.compute_kpis(JOBS, now=NOW), now=NOW)
        delta = instrument.delta_digest(snap, None)
        self.assertTrue(delta["baseline"])
        self.assertIn("baseline", delta["text"].lower())

    def test_delta_counts_changes(self):
        before = instrument.kpi_snapshot(
            instrument.compute_kpis(JOBS[:3], now=NOW), now=NOW)
        after = instrument.kpi_snapshot(
            instrument.compute_kpis(JOBS, packets=PACKETS, now=NOW),
            now=NOW)
        delta = instrument.delta_digest(after, before)
        self.assertFalse(delta["baseline"])
        self.assertEqual(delta["changes"]["total_jobs"], 3)
        self.assertIn("+3", delta["text"])
        self.assertNotIn("\u2014", delta["text"])


class TestFollowups(unittest.TestCase):
    def test_due_overdue_and_missing_dates(self):
        queue = instrument.followup_queue(JOBS, now=NOW)
        due_ids = [row["job_id"] for row in queue["due"]]
        self.assertEqual(due_ids, [3])
        missing_ids = [row["job_id"] for row in queue["missing_date"]]
        self.assertEqual(missing_ids, [4])
        missing = queue["missing_date"][0]
        self.assertEqual(missing["suggested_date"], "2026-12-08")
        self.assertEqual(queue["counts"]["due"], 1)


class TestSse(unittest.TestCase):
    def test_auth_fails_closed(self):
        self.assertFalse(instrument.sse_authorized(
            session_unlocked=False, token_configured=True)["ok"])
        self.assertFalse(instrument.sse_authorized(
            session_unlocked=True, token_configured=False)["ok"])
        self.assertTrue(instrument.sse_authorized(
            session_unlocked=True, token_configured=True)["ok"])

    def test_frame_format(self):
        frame = instrument.sse_frame("snapshot", {"a": 1}, event_id=9)
        self.assertIn("id: 9", frame)
        self.assertIn("event: snapshot", frame)
        self.assertIn('data: {"a": 1}', frame)
        self.assertTrue(frame.endswith("\n\n"))
        self.assertEqual(instrument.sse_heartbeat(), ": heartbeat\n\n")


if __name__ == "__main__":
    unittest.main()
