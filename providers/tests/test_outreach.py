"""Batch 5 tests: post lanes, 90-day aggregation, drafts-only outreach.

Offline: every transport is a fixture callable. "Today" is fixed at
2026-12-11 so the 90-day window is deterministic.
"""

import inspect
import os
import sys
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from providers import outreach  # noqa: E402
from providers.adapters import apify_posts, web_posts  # noqa: E402

NOW = date(2026, 12, 11)
PROFILE = "https://www.linkedin.com/in/example-exec"


def person(**overrides):
    fields = {"name": "Example Exec", "title": "VP Product",
              "company": "Example Company", "linkedin_url": PROFILE,
              "email": "exec@example.com", "do_not_contact": False}
    fields.update(overrides)
    try:
        return outreach.ExecPerson(**fields)
    except TypeError:  # sibling base with a different field set
        return SimpleNamespace(**fields)


def post(**overrides):
    fields = {"kind": "linkedin", "title": "Onboarding, halved",
              "url": "https://www.linkedin.com/posts/example-onboarding",
              "date": "2026-11-20",
              "quote": "We cut onboarding time in half this quarter. "
                       "The fix was boring: fewer steps, clearer owners.",
              "provider": "apify_harvestapi_linkedin_posts",
              "tier": "apify_direct"}
    fields.update(overrides)
    return outreach.PostItem(**fields)


BULLETS = ["Cut new-user onboarding from nine steps to four at a "
           "fintech startup",
           "Ran weekly funnel reviews with support and engineering"]


class ApifyPostsTests(unittest.TestCase):
    def test_not_connected_carries_connect_link(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            adapter = apify_posts.ApifyLinkedInPostsAdapter.from_env()
            self.assertFalse(adapter.connected)
            with self.assertRaises(apify_posts.NotConnected) as caught:
                adapter.recent_posts(person(), now=NOW)
        self.assertEqual(caught.exception.connect_url,
                         apify_posts.CONNECT_URL)
        self.assertIn(apify_posts.CONNECT_URL, str(caught.exception))
        self.assertEqual(adapter.capability()["env_var"], "APIFY_API_KEY")

    def test_key_from_env_only_and_sent_as_header_not_url(self):
        calls = []

        def transport(method, url, headers, body, timeout):
            calls.append((method, url, headers, body))
            return 200, apify_posts.SAMPLE_FIXTURE

        with mock.patch.dict(os.environ,
                             {"APIFY_API_KEY": "test-key-value"}):
            adapter = apify_posts.ApifyLinkedInPostsAdapter(
                transport=transport)
            items = adapter.recent_posts(person(), now=NOW)
        method, url, headers, body = calls[0]
        self.assertEqual(method, "POST")
        self.assertNotIn("test-key-value", url)
        self.assertEqual(headers["Authorization"], "Bearer test-key-value")
        self.assertEqual(body["profileUrls"], [PROFILE])
        self.assertEqual(len(items), 1)  # old + private dropped

    def test_public_recent_only_and_fields(self):
        items = apify_posts.parse_items(
            apify_posts.SAMPLE_FIXTURE, profile_url=PROFILE, now=NOW)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item.kind, "linkedin")
        self.assertEqual(item.date, "2026-11-20")
        self.assertIn("onboarding", item.quote)
        self.assertEqual(item.provider,
                         "apify_harvestapi_linkedin_posts")
        self.assertEqual(item.tier, "apify_direct")

    def test_window_capped_at_three_months(self):
        old = [dict(apify_posts.SAMPLE_FIXTURE[1],
                    postedAt="2026-08-01T09:30:00Z")]
        self.assertEqual(apify_posts.parse_items(
            old, profile_url=PROFILE, now=NOW, days=365), [])

    def test_other_author_and_bad_profile_rejected(self):
        other = [dict(apify_posts.SAMPLE_FIXTURE[0], author={
            "profileUrl": "https://www.linkedin.com/in/someone-else"})]
        self.assertEqual(apify_posts.parse_items(
            other, profile_url=PROFILE, now=NOW), [])
        with self.assertRaises(ValueError):
            apify_posts.profile_url_of("https://example.com/not-linkedin")

    def test_actor_failure_raises(self):
        adapter = apify_posts.ApifyLinkedInPostsAdapter(
            api_key="k", transport=lambda *a: (500, {"error": "boom"}))
        with self.assertRaises(apify_posts.ApifyPostsError):
            adapter.recent_posts(person(), now=NOW)


class WebPostsTests(unittest.TestCase):
    def _adapter(self):
        def search(query, limit):
            return web_posts.SAMPLE_SEARCH_FIXTURE

        def scrape(url):
            if "youtube" in url:
                return web_posts.SAMPLE_PAGE_FIXTURE
            return "<html><body><p>No date on this page.</p></body></html>"

        return web_posts.WebPostsAdapter(search=search, scrape=scrape)

    def test_kinds_dates_and_company_news_label(self):
        items = self._adapter().recent_posts(person(), now=NOW,
                                             kinds=("x",))
        by_kind = {i.kind: i for i in items}
        self.assertEqual(by_kind["x"].date, "2026-12-02")
        # Talk date/quote came from the scraped page meta + paragraph.
        self.assertEqual(by_kind["talk"].date, "2026-11-15")
        self.assertIn("roadmap is a promise", by_kind["talk"].quote)
        self.assertIn("company_news", by_kind)
        # Undated podcast dropped: recency cannot be shown.
        self.assertNotIn("podcast", by_kind)
        self.assertTrue(all(i.provider == "web_search_scrape"
                            for i in items))

    def test_no_search_transport_is_explicit(self):
        adapter = web_posts.WebPostsAdapter()
        self.assertFalse(adapter.connected)
        with self.assertRaises(web_posts.WebLaneNotConfigured):
            adapter.recent_posts(person(), now=NOW)

    def test_date_extraction_shapes(self):
        self.assertEqual(web_posts.extract_date(
            '{"datePublished": "2026-10-03T00:00:00Z"}'),
            date(2026, 10, 3))
        self.assertEqual(web_posts.extract_date(
            "Published on 3 October 2026 by the team"),
            date(2026, 10, 3))
        self.assertEqual(web_posts.extract_date(
            "October 3, 2026"), date(2026, 10, 3))
        self.assertIsNone(web_posts.extract_date("no date here"))

    def test_classify_and_queries(self):
        self.assertEqual(web_posts.classify_kind(
            "https://x.com/a/status/1"), "x")
        self.assertEqual(web_posts.classify_kind(
            "https://open.spotify.com/episode/1"), "podcast")
        self.assertEqual(web_posts.classify_kind(
            "https://example.com/blog/post"), "blog")
        queries = web_posts.build_queries(person())
        self.assertIn('"Example Exec"', queries["x"])
        self.assertIn("site:x.com", queries["x"])


class AggregationTests(unittest.TestCase):
    def test_recent_items_and_company_news_apart(self):
        news = post(kind="company_news", title="Example Company round",
                    url="https://example.com/news",
                    quote="The company announced new funding.",
                    date="2026-11-28")
        report = outreach.aggregate_posts(person(), [post(), news],
                                          now=NOW)
        self.assertTrue(report.has_recent)
        self.assertEqual(len(report.recent), 1)
        self.assertEqual(len(report.company_news), 1)
        data = report.to_dict()
        self.assertIn("company news", data["company_news"][0]["label"])
        self.assertFalse(report.do_not_contact)

    def test_nothing_in_90_days_stated_with_newest_shown(self):
        old = post(date="2026-06-01", title="An older post")
        report = outreach.aggregate_posts(person(), [old], now=NOW)
        self.assertFalse(report.has_recent)
        self.assertIn("No public posts", report.statement)
        self.assertIn("last 90 days", report.statement)
        self.assertIn("2026-06-01", report.statement)
        self.assertIs(report.newest, old)

    def test_nothing_at_all_stated(self):
        report = outreach.aggregate_posts(person(), [], now=NOW)
        self.assertIn("No dated public post was found at all",
                      report.statement)
        self.assertIsNone(report.newest)

    def test_do_not_contact_carried_through(self):
        report = outreach.aggregate_posts(
            person(do_not_contact=True), [post()], now=NOW)
        self.assertTrue(report.do_not_contact)
        self.assertIn("do-not-contact", report.statement)
        self.assertTrue(report.to_dict()["do_not_contact"])


class DraftTests(unittest.TestCase):
    def test_quote_tied_draft_with_evidence(self):
        draft = outreach.generate_draft(
            person(), post(), BULLETS, role_title="Product Manager",
            user_name="Test User")
        self.assertIn("20 November 2026", draft.body)
        self.assertIn("fewer steps, clearer owners", draft.body)
        self.assertIn("nine steps to four", draft.body)
        self.assertIn("Source: https://www.linkedin.com/posts/",
                      draft.body)
        self.assertEqual(draft.evidence["date"], "2026-11-20")
        self.assertEqual(draft.status, "draft")
        self.assertFalse(draft.ready)
        self.assertEqual(outreach.check_plain_register(draft.body), [])
        import re
        for sentence in re.split(r"[.\n]", draft.body):
            self.assertLessEqual(len(sentence.split()), 30)

    def test_refuses_without_quote_date_or_link(self):
        for overrides in ({"quote": ""}, {"date": None},
                          {"date": "not a date"}, {"url": ""},
                          {"url": "not-a-url"}):
            with self.assertRaises(outreach.MissingEvidenceError):
                outreach.generate_draft(person(), post(**overrides),
                                        BULLETS)

    def test_refuses_company_news_and_no_bullets(self):
        with self.assertRaises(outreach.DraftRefused):
            outreach.generate_draft(
                person(), post(kind="company_news"), BULLETS)
        with self.assertRaises(outreach.DraftRefused):
            outreach.generate_draft(person(), post(), [])
        with self.assertRaises(outreach.DraftRefused):
            outreach.generate_draft(person(), None, BULLETS)

    def test_do_not_contact_blocks_drafting(self):
        with self.assertRaises(outreach.DoNotContactError):
            outreach.generate_draft(person(do_not_contact=True),
                                    post(), BULLETS)
        with self.assertRaises(outreach.DoNotContactError):
            outreach.generate_draft(person(), post(), BULLETS,
                                    do_not_contact=True)

    def test_approval_flag_required_before_ready(self):
        draft = outreach.generate_draft(person(), post(), BULLETS)
        with self.assertRaises(outreach.DraftRefused):
            draft.mark_ready()
        with self.assertRaises(outreach.DraftRefused):
            outreach.approve_draft(draft, user_approved=False)
        self.assertFalse(draft.ready)
        outreach.approve_draft(draft, user_approved=True)
        self.assertTrue(draft.ready)
        self.assertEqual(draft.status, "ready_for_user_to_send")

    def test_drafts_only_no_send_function_exists(self):
        # Attempting to send must fail: there is nothing to call.
        for name in ("send", "send_draft", "send_email", "deliver",
                     "mail", "smtp_send"):
            self.assertFalse(hasattr(outreach, name), name)
            with self.assertRaises(AttributeError):
                getattr(outreach, name)
        draft = outreach.generate_draft(person(), post(), BULLETS)
        for name in ("send", "send_email", "deliver"):
            self.assertFalse(hasattr(draft, name), name)
        source = inspect.getsource(outreach)
        for banned in ("smtplib", "urllib", "requests", "socket"):
            self.assertNotIn(banned, source)
        self.assertTrue(draft.to_dict()["drafts_only"])


if __name__ == "__main__":
    unittest.main()
