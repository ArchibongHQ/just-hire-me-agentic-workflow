"""Positive-evidence closed-role detection. No network in tests."""
import unittest

from discovery import reach


def job(**over):
    row = {"id": 1, "company": "Acme", "title": "PM",
           "status": "pending", "workflow_stage": "awaiting_approval",
           "apply_url": "https://acme.example/jobs/1",
           "closed_at": None, "closed_evidence": None}
    row.update(over)
    return row


class ClosedRolesTest(unittest.TestCase):
    def test_404_and_410_close_with_evidence_status_unchanged(self):
        for status in (404, 410):
            out = reach.detect_closed_roles(
                [job(status="approved")],
                fetcher=lambda url, s=status: {"status": s, "text": ""},
                now="2026-12-16T00:00:00Z")
            self.assertEqual(out["closed_count"], 1)
            update = out["updates"][0]
            self.assertEqual(update["closed_at"],
                             "2026-12-16T00:00:00Z")
            self.assertIn(str(status), update["closed_evidence"])
            self.assertNotIn("status", update)

    def test_closed_wording_closes(self):
        out = reach.detect_closed_roles(
            [job()], fetcher=lambda url: {
                "status": 200,
                "text": "<p>Sorry, this job is no longer available.</p>"},
            now="2026-12-16T00:00:00Z")
        self.assertEqual(out["closed_count"], 1)
        self.assertIn("no longer available",
                      out["updates"][0]["closed_evidence"])

    def test_unknown_never_writes(self):
        cases = [
            lambda url: {"status": 403, "text": "Forbidden"},
            lambda url: {"status": 401, "text": "Login required"},
            lambda url: {"status": 200,
                         "text": "You must log in to view this job"},
            lambda url: {"status": None, "error": "TimeoutError: slow"},
        ]
        def boom(url):
            raise TimeoutError("slow")
        cases.append(boom)
        for fetcher in cases:
            out = reach.detect_closed_roles(
                [job()], fetcher=fetcher, now="2026-12-16T00:00:00Z")
            self.assertEqual(out["closed_count"], 0)
            self.assertEqual(len(out["unknown"]), 1)
            self.assertEqual(out["updates"], [])

    def test_open_page_writes_nothing_and_recheck_reopens(self):
        fetcher = lambda url: {"status": 200, "text": "Apply now"}
        out = reach.detect_closed_roles(
            [job()], fetcher=fetcher, now="2026-12-16T00:00:00Z")
        self.assertEqual(out["updates"], [])
        closed = job(closed_at="2026-12-15T00:00:00Z",
                     closed_evidence="missing in sweep s2",
                     missed_sweeps=2)
        out = reach.detect_closed_roles(
            [closed], fetcher=fetcher, now="2026-12-16T00:00:00Z",
            recheck_closed=True)
        self.assertEqual(len(out["reopened"]), 1)
        self.assertIsNone(out["updates"][0]["closed_at"])
        self.assertEqual(out["updates"][0]["missed_sweeps"], 0)

    def test_ats_record_404_is_positive_evidence(self):
        seen = []
        def fetcher(url):
            seen.append(url)
            return {"status": 404, "text": ""}
        out = reach.detect_closed_roles(
            [job(apply_url="https://boards.greenhouse.io/acme/jobs/42")],
            fetcher=fetcher, now="2026-12-16T00:00:00Z")
        self.assertEqual(out["closed_count"], 1)
        self.assertIn("boards-api.greenhouse.io", seen[0])
        self.assertIn("ATS", out["updates"][0]["closed_evidence"])

    def test_linkedin_and_private_urls_never_fetched(self):
        calls = []
        fetcher = lambda url: calls.append(url) or {"status": 404}
        for url in ("https://www.linkedin.com/jobs/view/1",
                    "http://127.0.0.1:8766/admin",
                    "http://10.0.0.5/jobs/1",
                    "file:///etc/passwd"):
            out = reach.detect_closed_roles(
                [job(apply_url=url)], fetcher=fetcher,
                now="2026-12-16T00:00:00Z")
            self.assertEqual(out["closed_count"], 0, url)
            self.assertEqual(len(out["unknown"]), 1, url)
        self.assertEqual(calls, [])

    def test_ssrf_guard_refuses_private_and_credentialed(self):
        for url in ("http://localhost/jobs", "https://user:pass@acme.example/j",
                    "http://[::1]/jobs", "ftp://acme.example/j"):
            with self.assertRaises(ValueError):
                reach.safe_url(url)
        result = reach.http_fetch("http://127.0.0.1/jobs")
        self.assertIsNone(result["status"])
        self.assertIn("private", result["error"])

    def test_dry_run_reports_without_updates(self):
        out = reach.detect_closed_roles(
            [job()], fetcher=lambda url: {"status": 410, "text": ""},
            now="2026-12-16T00:00:00Z", dry_run=True)
        self.assertEqual(out["closed_count"], 1)
        self.assertEqual(out["updates"], [])
        self.assertTrue(out["dry_run"])

    def test_additive_evidence_keeps_earliest_closed_at(self):
        closed = job(closed_at="2026-12-14T00:00:00Z",
                     closed_evidence="missing in sweep s2")
        out = reach.detect_closed_roles(
            [closed], fetcher=lambda url: {"status": 404, "text": ""},
            now="2026-12-16T00:00:00Z", recheck_closed=True)
        update = out["updates"][0]
        self.assertEqual(update["closed_at"], "2026-12-14T00:00:00Z")
        self.assertIn("missing in sweep s2", update["closed_evidence"])
        self.assertIn("404", update["closed_evidence"])


if __name__ == "__main__":
    unittest.main()
