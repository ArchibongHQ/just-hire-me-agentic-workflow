"""Phase 2 artifact board surface tests (v0.9.0).

Artifacts tab: six kinds, coverage, draft-only LinkedIn note,
failure class, single next blocker. Synthetic demo data only.
"""

import unittest

from test_ui import UiTest


class ArtifactUiTest(UiTest):
    def seed_artifacts(self):
        packets = self.store.list_packets()
        packet = packets[0]
        job_id = packet["job_id"]
        self.store.save_artifact({
            "job_id": job_id, "packet_id": packet["id"],
            "kind": "cold_email", "status": "ready",
            "content_text": "Subject: Role\n\nWard rounds.",
            "model_or_rules": "rules_only_no_model_v1",
            "input_claim_ids": [1],
            "coverage": {"matched": ["ward rounds"],
                         "missing": ["neurosurgery"],
                         "injected": []},
            "writing": {"humanizer_plus_unslop": "ran"}})
        self.store.save_artifact({
            "job_id": job_id, "packet_id": packet["id"],
            "kind": "linkedin_note", "status": "ready",
            "content_text": "Draft only. Never sent in LinkedIn.",
            "model_or_rules": "rules_only_no_model_v1",
            "input_claim_ids": [1], "draft_only": True,
            "coverage": {"matched": [], "missing": [],
                         "injected": []},
            "writing": {"humanizer_plus_unslop": "ran"}})
        self.store.record_artifact_failure(
            job_id, packet["id"], "founder_three_liner",
            failure_class="transient", reason="timeout 503")
        return packet

    def test_artifacts_page(self):
        self.seed_artifacts()
        status, _, page = self.client.request("GET", "/artifacts")
        self.assertEqual(status, 200)
        self.assertIn("Artifacts", page)
        self.assertIn("Cold email", page)
        self.assertIn("LinkedIn note", page)
        self.assertIn("Draft only", page)
        self.assertIn("never sent in LinkedIn", page)
        self.assertIn("ward rounds", page)
        self.assertIn("neurosurgery", page)
        self.assertIn("transient", page)
        # Single next blocker, in kind order.
        self.assertIn("Next blocker", page)
        self.assertIn("Tailored resume PDF", page)
        self.assertNotIn(chr(0x2014), page)

    def test_artifacts_tab_in_nav(self):
        _, _, page = self.client.request("GET", "/review")
        self.assertIn('href="/artifacts"', page)


if __name__ == "__main__":
    unittest.main()
