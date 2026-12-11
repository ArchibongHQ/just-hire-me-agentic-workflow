"""Feed, Hacker News, and Google Alerts parser tests. Offline only."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from discovery import alerts, community, feeds  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def load(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FeedTests(unittest.TestCase):
    def test_rss_items_company_split_and_dates(self):
        jobs = feeds.parse(load("rss.xml"))
        self.assertEqual(len(jobs), 2)
        first, second = jobs
        self.assertEqual(first["company"], "Example Fintech Ltd")
        self.assertEqual(first["title"], "Associate Product Manager")
        self.assertEqual(first["publisher"], "Example Jobs Board")
        self.assertEqual(first["source_family"], "aggregator")
        self.assertEqual(first["date_posted"], "2026-12-10T08:00:00+00:00")
        self.assertNotIn("utm_source", first["canonical_url"])
        self.assertEqual(second["company"], "Sample Health Ltd")
        self.assertEqual(second["title"], "Backend Engineer")
        # No date in the feed means unknown, never the fetch date.
        self.assertIsNone(second["date_posted"])
        self.assertEqual(second["date_source"], "unknown")

    def test_atom_published_preferred_over_updated(self):
        jobs = feeds.parse(load("atom.xml"))
        self.assertEqual(len(jobs), 1)
        job = jobs[0]
        self.assertEqual(job["date_posted"], "2026-12-02T09:00:00+00:00")
        self.assertEqual(job["date_updated"], "2026-12-11T09:00:00+00:00")
        self.assertEqual(job["date_source"], "published")
        self.assertEqual(job["company"], "Example Labs")

    def test_feed_config_company_wins_and_url_required(self):
        jobs = feeds.parse(load("rss.xml"), company="Pinned Co",
                           publisher="Pinned Publisher")
        self.assertEqual(jobs[0]["company"], "Pinned Co")
        self.assertEqual(jobs[0]["publisher"], "Pinned Publisher")
        with self.assertRaises(ValueError):
            feeds.build_url({})
        self.assertEqual(
            feeds.build_url({"feed_url": "https://example.invalid/feed"}),
            "https://example.invalid/feed")

    def test_garbage_feed_is_empty_not_exception(self):
        self.assertEqual(feeds.parse("not xml at all"), [])
        self.assertEqual(feeds.parse(""), [])


class HackerNewsTests(unittest.TestCase):
    def test_algolia_top_level_only_and_header_split(self):
        jobs = community.parse(load("hn_algolia.json"), story_id=39999999)
        self.assertEqual(len(jobs), 2)  # reply comment excluded
        first, second = jobs
        self.assertEqual(first["company"], "Example Robotics")
        self.assertEqual(first["title"], "Robotics Engineer")
        self.assertEqual(first["workplace_type"], "remote")
        self.assertEqual(first["source_family"], "community")
        self.assertEqual(first["publisher"], "Hacker News")
        self.assertEqual(
            first["job_url"],
            "https://boards.greenhouse.io/examplerobotics/jobs/9")
        self.assertEqual(
            first["provenance"]["contact_email"],
            "jobs@examplerobotics.example.invalid")
        self.assertEqual(second["company"], "Sample Grid")
        self.assertEqual(second["location"], "Lagos, Nigeria")

    def test_firebase_children_and_deleted_skipped(self):
        jobs = community.parse(load("hn_firebase.json"))
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["company"], "Example Health")
        self.assertEqual(jobs[0]["title"], "Data Engineer")

    def test_thread_detection_and_urls(self):
        self.assertTrue(
            community.is_hiring_thread("Ask HN: Who is hiring? (Dec)"))
        self.assertFalse(community.is_hiring_thread("Ask HN: Who wants "
                                                    "to be hired?"))
        self.assertIn("story_39999999",
                      community.build_url({"story_id": 39999999}))
        with self.assertRaises(ValueError):
            community.build_url({})


class GoogleAlertsTests(unittest.TestCase):
    def test_alert_email_leads_unwrapped_and_undated(self):
        jobs = alerts.parse_google_alert(
            (FIXTURES / "google_alerts.eml").read_bytes())
        self.assertEqual(len(jobs), 2)  # settings/help links dropped
        first, second = jobs
        self.assertEqual(
            first["job_url"],
            "https://boards.greenhouse.io/examplefintech/jobs/101")
        self.assertEqual(first["source"], "google_alerts")
        self.assertEqual(first["publisher"], "Google Alerts")
        self.assertFalse(first["hunt_only"])
        # The email date is never the posting date.
        self.assertIsNone(first["date_posted"])
        self.assertEqual(first["provenance"]["email_date"],
                         "2026-12-11T07:00:00+00:00")
        self.assertEqual(first["provenance"]["alert_query"],
                         '"product manager" remote')
        self.assertTrue(first["provenance"]["needs_posting_date"])
        # Hunt-only publisher target is flagged for the mirror hunt.
        self.assertTrue(second["hunt_only"])

    def test_non_alert_mail_returns_empty(self):
        raw = (b"From: someone@example.invalid\n"
               b"Subject: Lunch tomorrow?\n\n"
               b"See https://example.invalid/menu\n")
        self.assertEqual(alerts.parse_google_alert(raw), [])

    def test_unwrap_redirect(self):
        wrapped = ("https://www.google.com/url?rct=j&url="
                   "https%3A%2F%2Fexample.invalid%2Fjobs%2F1")
        self.assertEqual(alerts.unwrap_google_redirect(wrapped),
                         "https://example.invalid/jobs/1")
        plain = "https://example.invalid/jobs/1"
        self.assertEqual(alerts.unwrap_google_redirect(plain), plain)


if __name__ == "__main__":
    unittest.main()
