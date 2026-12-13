"""Employer seeds and the ATS sweep: validation, storage, real dates.

No network: the ATS fetch is monkeypatched.
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER_DIR = HERE.parent
PACKAGE_DIR = SERVER_DIR.parent
sys.path.insert(0, str(SERVER_DIR))

import server  # noqa: E402

sys.path.insert(0, str(PACKAGE_DIR))
from discovery import ats as ats_module  # noqa: E402

TOKEN = "test-user-token"


class SeedsToolCase(unittest.TestCase):
    def setUp(self):
        self._old_runner = os.environ.get("JAW_RUNNER")
        os.environ["JAW_RUNNER"] = "off"
        self._old_network = os.environ.get("JAW_ATS_ALLOW_NETWORK")
        os.environ["JAW_ATS_ALLOW_NETWORK"] = "1"
        tmp = tempfile.mkdtemp(prefix="jaw-seeds-")
        self.srv = server.build_server(
            db_path=str(Path(tmp) / "test.db"), user_token=TOKEN)
        self._old_fetch = ats_module.fetch

    def tearDown(self):
        ats_module.fetch = self._old_fetch
        if self._old_runner is None:
            os.environ.pop("JAW_RUNNER", None)
        else:
            os.environ["JAW_RUNNER"] = self._old_runner
        if self._old_network is None:
            os.environ.pop("JAW_ATS_ALLOW_NETWORK", None)
        else:
            os.environ["JAW_ATS_ALLOW_NETWORK"] = self._old_network

    def call(self, name, args=None):
        response = self.srv.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}})
        return response["result"]

    def ok(self, name, args=None):
        result = self.call(name, args)
        self.assertFalse(result["isError"],
                         f"{name} failed: {result['content'][0]['text']}")
        return json.loads(result["content"][0]["text"])

    def err(self, name, args=None):
        result = self.call(name, args)
        self.assertTrue(result["isError"], result)
        return result["content"][0]["text"]

    def test_valid_seed_is_stored_and_expanded(self):
        report = self.ok("set_employer_seeds", {"seeds": [
            {"company": "LemFi", "ats": "ashby", "org": "lemfi"},
            {"company": "Lattice", "ats": "greenhouse",
             "board_token": "lattice"}]})
        self.assertEqual(report["saved"], 2)
        self.assertEqual(report["fetchable_boards"], 2)
        self.assertIn("ashby:lemfi", report["instance_ids"])
        stored = self.ok("get_employer_seeds", {})
        self.assertEqual(len(stored["seeds"]), 2)
        self.assertEqual(len(stored["boards"]), 2)
        self.assertEqual(stored["boards"][0]["health"], "unknown")

    def test_invalid_seed_is_refused_with_every_problem(self):
        message = self.err("set_employer_seeds", {"seeds": [
            {"company": "NoKey", "ats": "greenhouse"},
            {"company": "BadAts", "ats": "nonsense", "x": "y"}]})
        self.assertIn("board_token", message)
        self.assertIn("unknown ats", message)

    def test_sweep_without_seeds_says_so(self):
        self.assertIn("set_employer_seeds",
                      self.err("run_ats_sweep", {}))

    def test_sweep_saves_real_jobs_with_board_posting_dates(self):
        self.ok("set_employer_seeds", {"seeds": [
            {"company": "Lattice", "ats": "greenhouse",
             "board_token": "lattice"}]})
        posted = (datetime.now(timezone.utc) - timedelta(hours=3)) \
            .isoformat()
        calls = []

        def fake_fetch(source_id, config, opener=None):
            calls.append((source_id, config))
            return [{
                "company": "Lattice",
                "title": "Staff AI Product Manager",
                "location": "Remote - U.S.",
                "job_url": "https://example.test/jobs/1",
                "apply_url": "https://example.test/jobs/1",
                "date_posted": posted,
                "description": "Remote - U.S. only. Product role.",
                "external_id": "1",
                "canonical_url": "example.test/jobs/1",
                "hunt_only": False,
            }]

        ats_module.fetch = fake_fetch
        report = self.ok("run_ats_sweep", {"force": True})
        self.assertEqual(calls[0][0], "greenhouse")
        self.assertEqual(report["saved_count"], 1)
        self.assertEqual(report["boards"][0]["fetched"], 1)
        row = report["saved"][0]
        self.assertEqual(row["ring"], "ring1")
        jobs = self.ok("list_jobs", {})["jobs"]
        self.assertEqual(jobs[0]["date_posted"], posted)
        # A US-only role is filtered, not approved.
        self.assertEqual(jobs[0]["status"], "filtered")

    def test_sweep_collapses_one_role_posted_in_several_cities(self):
        self.ok("set_employer_seeds", {"seeds": [
            {"company": "Harvey", "ats": "ashby", "org": "harvey"}]})

        def fake_fetch(source_id, config, opener=None):
            return [{
                "company": "Harvey",
                "title": "GTM Technology Product Owner",
                "location": place,
                "job_url": f"https://example.test/{place}",
                "apply_url": f"https://example.test/{place}",
                "date_posted": (datetime.now(timezone.utc)
                                - timedelta(hours=5)).isoformat(),
                "description": "Product owner for quote to cash.",
                "external_id": place,
                "canonical_url": f"example.test/{place}",
                "hunt_only": False,
            } for place in ("New York, USA", "Chicago, United States",
                            "Dallas, United States")]

        ats_module.fetch = fake_fetch
        report = self.ok("run_ats_sweep", {"force": True})
        self.assertEqual(report["saved_count"], 1)
        self.assertEqual(report["boards"][0]["matched"], 1)
        jobs = self.ok("list_jobs", {})["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertIn("Chicago", jobs[0]["location"])
        self.assertIn("Dallas", jobs[0]["location"])
        # A second sweep does not re-add the role already on the board.
        again = self.ok("run_ats_sweep", {"force": True})
        self.assertEqual(again["saved_count"], 0)
        self.assertEqual(again["already_on_board_skipped"], 1)
        self.assertEqual(len(self.ok("list_jobs", {})["jobs"]), 1)

    def test_sweep_respects_cadence_unless_forced(self):
        self.ok("set_employer_seeds", {"seeds": [
            {"company": "Lattice", "ats": "greenhouse",
             "board_token": "lattice"}]})
        ats_module.fetch = lambda *a, **k: []
        first = self.ok("run_ats_sweep", {"force": True})
        self.assertEqual(first["boards_swept"], 1)
        second = self.ok("run_ats_sweep", {})
        self.assertEqual(second["status"], "not_due")
        forced = self.ok("run_ats_sweep", {"force": True})
        self.assertEqual(forced["boards_swept"], 1)


if __name__ == "__main__":
    unittest.main()
