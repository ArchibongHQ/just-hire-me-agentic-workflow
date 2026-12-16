"""detect_closed_roles MCP tool plus approval guard at the tool layer."""
import os
import unittest
from unittest import mock

from test_addendum import AddendumCase
from test_server import USER
import server  # noqa: E402


class DetectClosedRolesToolTest(AddendumCase):
    def test_tool_listed_with_action_alias(self):
        names = [t["name"] for t in server.tools_list()]
        self.assertIn("detect_closed_roles", names)
        self.assertEqual(server.ACTION_NAME_MAP["detectclosedroles"],
                         "detect_closed_roles")

    def test_network_off_writes_nothing(self):
        job_id = self.save_job()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("JAW_ATS_ALLOW_NETWORK", None)
            out = self.ok("detect_closed_roles", {})
        self.assertEqual(out["status"], "network_off")
        self.assertEqual(out["checked"], 0)
        self.assertEqual(self.ok("list_jobs")["count"], 1)
        self.assertIsNotNone(job_id)

    def test_positive_evidence_closes_and_blocks_approval(self):
        job_id = self.save_job()
        from discovery import reach
        with mock.patch.dict(os.environ,
                             {"JAW_ATS_ALLOW_NETWORK": "1"}), \
                mock.patch.object(
                    reach, "http_fetch",
                    lambda url: {"status": 404, "text": "",
                                 "url": url, "error": None}):
            out = self.ok("detect_closed_roles", {"limit": 5})
        self.assertEqual(out["closed_count"], 1)
        self.assertEqual(out["written"], 1)
        board = self.ok("list_jobs")
        self.assertEqual(board["count"], 0)
        self.assertEqual(board["closed_count"], 1)
        # Approval paths refuse the closed role.
        self.err("set_job_status",
                 {"job_id": job_id, "decision": "approve", **USER})
        approved = self.ok("approve_all_roles", USER)
        self.assertNotIn(job_id, approved["approved_job_ids"])

    def test_unknown_writes_nothing(self):
        self.save_job()
        from discovery import reach
        with mock.patch.dict(os.environ,
                             {"JAW_ATS_ALLOW_NETWORK": "1"}), \
                mock.patch.object(
                    reach, "http_fetch",
                    lambda url: {"status": 403, "text": "wall",
                                 "url": url, "error": None}):
            out = self.ok("detect_closed_roles", {})
        self.assertEqual(out["closed_count"], 0)
        self.assertEqual(out["written"], 0)
        self.assertEqual(len(out["unknown"]), 1)
        self.assertEqual(self.ok("list_jobs")["count"], 1)


if __name__ == "__main__":
    unittest.main()
