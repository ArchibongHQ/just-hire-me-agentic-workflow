"""Phase 4 instrument surface tests: dashboard page states, Ctrl+K
palette safety classes, authenticated SSE. Synthetic demo data only."""
import json
import unittest

from test_ui import UiTest


class InstrumentUiTest(UiTest):
    def test_instrument_page_renders_all_surfaces(self):
        status, _, page = self.client.request("GET", "/instrument")
        self.assertEqual(status, 200)
        for needle in ("Instrument", "Key numbers", "Activity stream",
                       "Claims graph", "Provider routing",
                       "Rules only", "Delta digest", "Follow-ups",
                       "Transition log", "Command palette"):
            self.assertIn(needle, page)
        self.assertNotIn("\u2014", page)

    def test_instrument_empty_states(self):
        # Fresh store with no demo rows still renders honest empties.
        from jaw_state import Store
        import os
        import tempfile
        from server import App
        tmp = tempfile.TemporaryDirectory()
        store = Store(os.path.join(tmp.name, "empty.db"))
        try:
            app = App(store, user_token="test-token")
            body = app.instrument(self._fake_handler())
            self.assertIn("No activity yet", body)
            self.assertIn("No claims yet", body)
        finally:
            store.close()
            tmp.cleanup()

    def _fake_handler(self):
        class Handler:
            path = "/instrument"
            headers = {}
            new_session = None
            pref_cookie = None
        return Handler()

    def test_palette_markup_has_safety_classes(self):
        _, _, page = self.client.request("GET", "/instrument")
        self.assertIn("data-safety-class", page)
        self.assertIn("navigate", page)
        self.assertIn("forbidden", page)
        self.assertIn('aria-label="Command palette"', page)
        self.assertIn("Ctrl+K", page)

    def test_sse_requires_unlock(self):
        status, _, body = self.client.request(
            "GET", "/events?once=1")
        self.assertEqual(status, 401)
        payload = json.loads(body)
        self.assertFalse(payload["ok"])

    def test_sse_snapshot_after_unlock(self):
        self.unlock()
        status, _, body = self.client.request(
            "GET", "/events?once=1")
        self.assertEqual(status, 200)
        self.assertIn("event: snapshot", body)
        self.assertIn("data:", body)
        self.assertIn("total_jobs", body)

    def test_instrument_json_is_read_only_summary(self):
        status, _, body = self.client.request(
            "GET", "/api/instrument.json")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertIn("kpis", payload)
        self.assertTrue(payload["kpis"]["reconciliation"]["ok"])
        self.assertTrue(payload["provider_routing"]["rules_only"])
        blob = json.dumps(payload).lower()
        self.assertNotIn("api_key", blob)
        self.assertNotIn("test-token", blob)


if __name__ == "__main__":
    unittest.main()
