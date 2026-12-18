"""Registry/contract, seeds, health, and scheduler tests. Offline."""

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from discovery import ats, community, feeds, jsearch, registry, seeds  # noqa: E402
from discovery.health import HealthLog, evaluate_health  # noqa: E402
from discovery.scheduler import due_sources, schedule_summary  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)


class RegistryTests(unittest.TestCase):
    def test_all_batch_c_sources_registered(self):
        expected = {
            "greenhouse", "lever", "ashby", "workday", "smartrecruiters",
            "workable", "recruitee", "personio", "breezy",
            "bamboohr", "jazzhr", "teamtailor", "pinpoint", "rippling",
            "icims", "successfactors", "oracle_hcm", "adp", "phenom",
            "eightfold", "rss",
            "hn_who_is_hiring", "google_alerts", "jsearch",
            "yc_work_at_a_startup", "regional_boards", "talent_platforms",
            "linkedin", "indeed", "github_jobs", "reddit_jobs",
        }
        self.assertEqual(set(registry.REGISTRY), expected)

    def test_families_cover_aggregator_community_official(self):
        families = {s.family for s in registry.list_sources()}
        self.assertTrue(
            {"official", "aggregator", "community"} <= families)
        self.assertEqual(
            len(registry.list_sources(family="official")), 20)
        self.assertEqual(len(registry.list_sources(tier="A")), 20)

    def test_keyed_source_off_by_default_and_hunt_only_marked(self):
        jsearch_def = registry.get_source("jsearch")
        self.assertTrue(jsearch_def.requires_key)
        self.assertFalse(jsearch_def.enabled_default)
        for source_id in ("linkedin", "indeed"):
            definition = registry.get_source(source_id)
            self.assertEqual(definition.apply_mode, "hunt_only")
            self.assertEqual(definition.access_mode, "manual")

    def test_adapter_contract(self):
        self.assertEqual(registry.validate_adapter("greenhouse", ats), [])
        self.assertEqual(registry.validate_adapter("rss", feeds), [])
        self.assertEqual(
            registry.validate_adapter("hn_who_is_hiring", community), [])
        self.assertEqual(registry.validate_adapter("jsearch", jsearch), [])
        # Manual sources need no parser.
        self.assertEqual(
            registry.validate_adapter("yc_work_at_a_startup", object()), [])
        problems = registry.validate_adapter("lever", object())
        self.assertEqual(len(problems), 2)

    def test_yc_deep_link(self):
        self.assertEqual(
            registry.yc_deep_link(),
            "https://www.workatastartup.com/jobs")
        link = registry.yc_deep_link(query="product manager",
                                     location="Remote")
        self.assertIn("workatastartup.com/jobs?", link)
        self.assertIn("query=product+manager", link)


class SeedTests(unittest.TestCase):
    def test_example_seed_file_loads_and_expands(self):
        loaded = seeds.load_seeds(FIXTURES / "employer_seeds.example.json")
        self.assertEqual(len(loaded), 5)
        self.assertEqual(loaded[0].company, "Example Fintech Ltd")
        instances = seeds.expand_to_sources(loaded)
        # Manual seed expands to nothing fetchable.
        self.assertEqual(len(instances), 4)
        greenhouse = instances[0]
        self.assertEqual(greenhouse["instance_id"],
                         "greenhouse:examplefintech")
        self.assertEqual(greenhouse["config"]["board_token"],
                         "examplefintech")
        self.assertEqual(greenhouse["config"]["company"],
                         "Example Fintech Ltd")
        self.assertEqual(greenhouse["cadence_hours"], 4)

    def test_csv_seeds(self):
        text = ("company,ats,site,priority\n"
                "Sample Health Ltd,lever,samplehealth,2\n")
        loaded = seeds.load_seeds_text(text, fmt="csv")
        self.assertEqual(loaded[0].config["site"], "samplehealth")
        self.assertEqual(loaded[0].priority, 2)

    def test_invalid_seeds_report_every_problem(self):
        with self.assertRaises(seeds.SeedError) as caught:
            seeds.parse_seeds([
                {"company": "No Token Ltd", "ats": "greenhouse"},
                {"company": "Mystery Ltd", "ats": "carrier-pigeon"},
                {"ats": "lever", "site": "x"},
            ])
        message = str(caught.exception)
        self.assertIn("board_token", message)
        self.assertIn("carrier-pigeon", message)
        self.assertIn("missing 'company'", message)

    def test_duplicate_seed_rejected(self):
        entry = {"company": "Acme", "ats": "lever", "site": "acme"}
        with self.assertRaisesRegex(seeds.SeedError, "duplicate"):
            seeds.parse_seeds([entry, dict(entry)])


class HealthTests(unittest.TestCase):
    def test_success_then_degraded_after_failures(self):
        log = HealthLog()
        log.record_success("greenhouse:acme", jobs_found=3, at=NOW)
        verdict = log.evaluate("greenhouse:acme", cadence_hours=4, now=NOW)
        self.assertEqual(verdict["status"], "healthy")
        for hours in (4, 8, 12):
            log.record_failure(
                "greenhouse:acme", RuntimeError("HTTP Error 403: Forbidden"),
                at=NOW + timedelta(hours=hours),
                url="https://boards-api.greenhouse.io/v1/boards/acme/jobs"
                    "?key=secret-value")
        verdict = log.evaluate(
            "greenhouse:acme", cadence_hours=4,
            now=NOW + timedelta(hours=13))
        self.assertTrue(verdict["degraded"])
        self.assertEqual(verdict["consecutive_failures"], 3)
        self.assertEqual(verdict["last_error_kind"], "http_403")
        # Query strings (potential keys) never reach the log.
        self.assertNotIn("secret-value", str(log.records))

    def test_empty_board_is_success_and_unknown_is_unknown(self):
        log = HealthLog()
        log.record_success("lever:quiet", jobs_found=0, at=NOW)
        self.assertEqual(
            log.evaluate("lever:quiet", cadence_hours=4, now=NOW)["status"],
            "healthy")
        self.assertEqual(
            evaluate_health([], now=NOW)["status"], "unknown")

    def test_stale_source_degrades(self):
        log = HealthLog()
        log.record_success("rss:feed", jobs_found=5,
                           at=NOW - timedelta(hours=100))
        verdict = log.evaluate("rss:feed", cadence_hours=6, now=NOW)
        self.assertTrue(verdict["degraded"])
        self.assertIn("cadence", verdict["reason"])

    def test_jsonl_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "health.jsonl"
            log = HealthLog(path)
            log.record_success("ashby:acme", jobs_found=2, at=NOW)
            reloaded = HealthLog(path)
            self.assertEqual(len(reloaded.records), 1)
            self.assertEqual(reloaded.records[0]["jobs_found"], 2)


class SchedulerTests(unittest.TestCase):
    INSTANCES = [
        {"instance_id": "greenhouse:acme", "source_id": "greenhouse",
         "cadence_hours": 4, "priority": 1},
        {"instance_id": "rss:feed", "source_id": "rss",
         "cadence_hours": 6, "priority": 5},
        {"instance_id": "regional:weekly", "source_id": "regional_boards",
         "cadence_hours": 168, "priority": 5},
        {"instance_id": "jsearch:main", "source_id": "jsearch",
         "cadence_hours": 12, "priority": 5, "enabled": False},
    ]

    def test_never_run_is_due_disabled_is_not(self):
        due = due_sources(self.INSTANCES, now=NOW)
        ids = [entry["instance_id"] for entry in due]
        self.assertEqual(
            set(ids),
            {"greenhouse:acme", "rss:feed", "regional:weekly"})
        # Priority breaks the never-run tie: Tier A board first.
        self.assertEqual(ids[0], "greenhouse:acme")

    def test_cadence_and_overdue_order(self):
        last_runs = {
            "greenhouse:acme": NOW - timedelta(hours=5),   # 1h overdue /4
            "rss:feed": NOW - timedelta(hours=30),         # 24h overdue /6
            "regional:weekly": NOW - timedelta(hours=100),  # not due
        }
        due = due_sources(self.INSTANCES, now=NOW, last_runs=last_runs)
        self.assertEqual([e["instance_id"] for e in due],
                         ["rss:feed", "greenhouse:acme"])
        self.assertEqual(due[0]["overdue_hours"], 24.0)

    def test_degraded_backoff(self):
        last_runs = {"greenhouse:acme": NOW - timedelta(hours=5),
                     "rss:feed": NOW, "regional:weekly": NOW}
        health = {"greenhouse:acme": {"degraded": True}}
        due = due_sources(self.INSTANCES, now=NOW, last_runs=last_runs,
                          health_by_instance=health)
        # 4h cadence x4 backoff = 16h; only 5h elapsed, so not due.
        self.assertEqual(due, [])

    def test_summary_counts(self):
        summary = schedule_summary(self.INSTANCES, now=NOW)
        self.assertEqual(summary["total"], 4)
        self.assertEqual(summary["due"], 3)
        self.assertEqual(summary["disabled"], 1)
        self.assertEqual(summary["waiting"], 0)


if __name__ == "__main__":
    unittest.main()
