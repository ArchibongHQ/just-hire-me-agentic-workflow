import unittest
from discovery import reach, registry

class Lanes(unittest.TestCase):
    def test_registry_has_reddit_manual_and_github_keyless(self):
        r = registry.get_source("reddit_jobs")
        self.assertEqual(r.access_mode, "manual")
        self.assertIn("OAuth", r.tos_note)
        g = registry.get_source("github_jobs")
        self.assertFalse(g.requires_key)
        self.assertIn("60", g.tos_note)
    def test_reddit_parse_attribution_and_fetch_refuses(self):
        payload = {"data": {"children": [{"data": {
            "id": "abc", "title": "[Hiring] Product Manager, Acme",
            "selftext": "Remote role. Apply at https://acme.example/jobs/1",
            "permalink": "/r/forhire/comments/abc/x/", "author": "acmehr",
            "created_utc": 1765000000, "subreddit": "forhire"}}]}}
        jobs = reach.parse_reddit(payload)
        self.assertEqual(jobs[0]["publisher"], "Reddit")
        self.assertEqual(jobs[0]["provenance"]["author"], "acmehr")
        self.assertIn("reddit.com", jobs[0]["provenance"]["attribution_url"])
        with self.assertRaises(reach.TermsError):
            reach.fetch_reddit({"subreddit": "forhire"})
        self.assertIn("reddit.com/r/forhire", reach.reddit_deep_link("forhire", "product manager"))
    def test_github_parse(self):
        payload = {"items": [{"id": 7, "title": "Hiring: Product Manager",
            "body": "Acme is hiring. Remote.", "html_url": "https://github.com/acme/jobs/issues/7",
            "created_at": "2026-12-01T00:00:00Z",
            "repository_url": "https://api.github.com/repos/acme/jobs",
            "user": {"login": "acmehr"}, "labels": [{"name": "hiring"}]}]}
        jobs = reach.parse_github(payload)
        self.assertEqual(jobs[0]["source"], "github_jobs")
        self.assertEqual(jobs[0]["publisher"], "GitHub")
        self.assertIn("api.github.com/search/issues", reach.build_github_url({"query": "product manager"}))
    def test_collapse_multicity(self):
        jobs = [{"company": "Acme", "title": "PM", "location": "Lagos", "canonical_url": "https://a/1"},
                {"company": "acme", "title": "pm", "location": "Abuja", "canonical_url": "https://a/2"},
                {"company": "Beta", "title": "PM", "location": "Lagos", "canonical_url": "https://b/1"}]
        out = reach.collapse_multicity(jobs)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["cities"], ["Lagos", "Abuja"])
        self.assertIn("Abuja", out[0]["location"])
    def test_closed_two_sweeps_approval_unchanged(self):
        existing = [{"id": 1, "company": "Acme", "title": "PM", "status": "approved",
                     "workflow_stage": "awaiting_approval", "missed_sweeps": 0, "source": "ats:lever"}]
        one = reach.apply_sweep_presence(existing, [], now="2026-12-14T00:00:00Z", sweep_id="s1")
        self.assertIsNone(one[0].get("closed_at"))
        two = reach.apply_sweep_presence(one, [], now="2026-12-15T00:00:00Z", sweep_id="s2")
        self.assertEqual(two[0]["closed_at"], "2026-12-15T00:00:00Z")
        self.assertEqual(two[0]["status"], "approved")
        self.assertIn("s2", two[0]["closed_evidence"])
        back = reach.apply_sweep_presence(two, [1], now="2026-12-16T00:00:00Z", sweep_id="s3")
        self.assertIsNone(back[0].get("closed_at"))
        self.assertEqual(back[0]["missed_sweeps"], 0)
    def test_calibration_bounded_labelled(self):
        outcomes = ([{"source": "ats:lever", "outcome": "interview"}] * 10
                    + [{"source": "rss", "outcome": "rejection"}] * 10
                    + [{"source": "hn", "outcome": "interview"}])
        cal = reach.calibrate_sources(outcomes)
        self.assertLessEqual(abs(cal["ats:lever"]["adjustment"]), 5)
        self.assertGreater(cal["ats:lever"]["adjustment"], 0)
        self.assertLess(cal["rss"]["adjustment"], 0)
        self.assertEqual(cal["hn"]["adjustment"], 0)
        self.assertIn("label", cal["hn"])

if __name__ == "__main__":
    unittest.main()
