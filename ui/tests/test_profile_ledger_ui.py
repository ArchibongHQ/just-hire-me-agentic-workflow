"""Phase 1 profile surface tests (v0.8.0).

Claims list, source list, delete source cascades, review toggle,
manual ingest, and the fit v2 breakdown on job cards. Synthetic
Alex Example data only.
"""

import re
import unittest

from test_ui import UiTest, csrf_of


class ProfileLedgerUiTest(UiTest):
    def seed_ledger(self):
        source, _ = self.store.upsert_profile_source(
            kind="manual", label="Alex notes", filename=None,
            content_hash="ui-hash-1", location=None,
            location_status="not_stated", metadata={})
        claim, _ = self.store.upsert_claim(
            source["id"], kind="experience",
            text="Ran ward rounds for surgical patients",
            section="Clinical Experience", reviewed=False)
        return source, claim

    def test_profile_page_lists_sources_and_claims(self):
        self.seed_ledger()
        status, _, page = self.client.request("GET", "/profile")
        self.assertEqual(status, 200)
        self.assertIn("Alex notes", page)
        self.assertIn("Ran ward rounds", page)
        self.assertIn("Location not stated", page)
        self.assertIn("Not reviewed", page)
        self.assertIn("Profile", page)

    def test_delete_source_requires_unlock_then_cascades(self):
        source, _ = self.seed_ledger()
        before = len(self.store.list_claims())
        _, _, page = self.client.request("GET", "/profile")
        status, location, _ = self.client.request(
            "POST", f"/profile/sources/{source['id']}/delete",
            {"csrf": csrf_of(page)})
        self.assertEqual(status, 303)
        self.assertIn("err=", location)
        self.assertEqual(len(self.store.list_claims()), before)
        self.unlock()
        _, _, page = self.client.request("GET", "/profile")
        status, location, _ = self.client.request(
            "POST", f"/profile/sources/{source['id']}/delete",
            {"csrf": csrf_of(page)})
        self.assertEqual(status, 303)
        self.assertIn("ok=", location)
        self.assertEqual(len(self.store.list_claims()), before - 1)
        self.assertNotIn(
            source["id"],
            [row["id"] for row in
             self.store.list_profile_sources()])

    def test_review_toggle_and_manual_ingest(self):
        _, claim = self.seed_ledger()
        self.unlock()
        _, _, page = self.client.request("GET", "/profile")
        self.client.request(
            "POST", f"/profile/claims/{claim['id']}/review",
            {"csrf": csrf_of(page), "reviewed": "1"})
        self.assertTrue(
            self.store.get_claim(claim["id"])["reviewed"])
        _, _, page = self.client.request("GET", "/profile")
        status, location, _ = self.client.request(
            "POST", "/profile/ingest",
            {"csrf": csrf_of(page), "label": "Alex teaching",
             "text": "Teaching Experience\n"
                     "- Taught maths to classes of thirty pupils\n"})
        self.assertEqual(status, 303)
        self.assertIn("ok=", location)
        texts = [c["text"] for c in self.store.list_claims()]
        self.assertTrue(any("maths" in t for t in texts))

    def test_fit_breakdown_on_review_card(self):
        self.seed_ledger()
        status, _, page = self.client.request("GET", "/review")
        self.assertEqual(status, 200)
        self.assertIn("Fit breakdown", page)
        self.assertIn("fit-v2-rules-hash-1", page)
        self.assertIn("rules only, no model", page)


if __name__ == "__main__":
    unittest.main()
