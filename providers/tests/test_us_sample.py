import unittest
from unittest.mock import Mock

from providers.aggregate import format_salary
from providers.adapters.free_feeds import FreeFeedError
from providers.adapters.us_sample import USSampleAdapter


class SampleTest(unittest.TestCase):
    def test_us_only_before_fetch(self):
        fetch = Mock()
        for country in ("NG", "GB", None):
            with self.assertRaises(FreeFeedError):
                USSampleAdapter(fetch).search({"country_code": country})
        fetch.assert_not_called()

    def test_local_filters_and_pay_periods(self):
        job = dict(id=1, country="US", title="Product Manager", remote=True,
                   organization="Example", url="https://example.org/jobs/1",
                   locations=[dict(city="Austin", label="Austin, TX")],
                   salary=dict(min=30, period="HOUR", currency="USD"))
        fetch = Mock(side_effect=[
            {"jobs": [job, dict(job, id=2, remote=False)], "next_cursor": "a+b"},
            {"jobs": [job, dict(job, id=3, locations=[]),
                      dict(job, id=4, title="Account Manager"),
                      dict(job, id=5, salary=dict(min=80000, period="YEAR",
                                                  currency="USD"))]}])
        rows = USSampleAdapter(fetch).search(dict(
            country_code="us", titles=["Product Manager"], remote=True, city="austin"))
        self.assertEqual([r.salary_min for r in rows], [None, 80000])
        self.assertEqual(rows[0].source_url, job["url"])
        self.assertTrue(fetch.call_args.args[1].endswith("limit=100&cursor=a%2Bb"))
        self.assertNotIn("Authorization", fetch.call_args.args[2])

    def test_salary_ceilings_keep_their_period(self):
        job = dict(id=1, country="US", title="Engineer", organization="Example",
                   url="https://example.org/jobs/1")
        weekly = dict(min=0, max=1200, period="WEEK", currency="USD")
        yearly = dict(min=0, max=80000, period="YEAR", currency="USD")
        fetch = Mock(return_value={"jobs": [
            dict(job, salary=weekly), dict(job, id=2, salary=yearly)]})
        first, second = USSampleAdapter(fetch).search({"country_code": "US"})
        self.assertEqual(first.raw["salary"], weekly)
        self.assertEqual(format_salary(first), "USD up to 1200/week")
        self.assertEqual(format_salary(second), "USD up to 80000/year")
        self.assertIsNone(first.salary_max)
        self.assertIsNone(second.salary_min)
        self.assertEqual(second.salary_max, 80000)

    def test_stalled_cursor_is_not_a_complete_sample(self):
        fetch = Mock(return_value={"jobs": [], "next_cursor": "same"})
        with self.assertRaises(FreeFeedError):
            USSampleAdapter(fetch).search({"country_code": "US"})
        self.assertEqual(fetch.call_count, 2)
