"""Source health on Providers tab (proposal Item 6).

Last run and stale labels per source, from scan runs. A source that
has never run says so; it never looks healthy by default.
"""
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "ui"))
sys.path.insert(0, str(PACKAGE / "state"))

from discovery.health import source_health_rows


def now():
    return datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc)


class RowsTest(unittest.TestCase):
    def test_labels_fresh_stale_and_failed(self):
        runs = [
            {"source": "greenhouse", "status": "ok",
             "started_at": "2026-12-13T15:00:00+00:00",
             "found_count": 12},
            {"source": "lever", "status": "ok",
             "started_at": "2026-12-11T15:00:00+00:00",
             "found_count": 3},
            {"source": "ashby", "status": "failed",
             "started_at": "2026-12-13T16:00:00+00:00",
             "summary": "http_403"},
        ]
        rows = {r["source"]: r for r in source_health_rows(runs, now=now())}
        self.assertEqual(rows["greenhouse"]["label"], "fresh")
        self.assertEqual(rows["lever"]["label"], "stale")
        self.assertEqual(rows["ashby"]["label"], "failed")
        self.assertIn("2026-12-13", rows["greenhouse"]["last_run"])
        self.assertEqual(rows["greenhouse"]["found_count"], 12)

    def test_latest_run_wins(self):
        runs = [
            {"source": "rss", "status": "failed",
             "started_at": "2026-12-13T06:00:00+00:00"},
            {"source": "rss", "status": "ok",
             "started_at": "2026-12-13T15:00:00+00:00"},
        ]
        rows = source_health_rows(runs, now=now())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["label"], "fresh")

    def test_no_runs_no_rows(self):
        self.assertEqual(source_health_rows([], now=now()), [])


class ProvidersTabTest(unittest.TestCase):
    def test_providers_shows_source_health(self):
        import server as ui_server
        from jaw_state.store import Store
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            store = Store(str(Path(tmp) / "jaw.db"))
            store.seed_defaults()
            store.add_scan_run({"source": "greenhouse", "status": "ok",
                                "found_count": 5})
            app = ui_server.App(store, "test-token")
            handler = type("H", (), {"headers": {},
                                     "path": "/providers"})()
            html = app.providers(handler)
            self.assertIn("Source health", html)
            self.assertIn("greenhouse", html)
            self.assertIn("fresh", html)


if __name__ == "__main__":
    unittest.main()
