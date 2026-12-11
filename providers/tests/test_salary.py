"""Salary benchmark tests: Hirebase adapter, corpus, waterfall service.

No live network anywhere: the Hirebase transport is always an
injected fake that records its calls, and the missing-key path must
raise before any transport call. Fixtures are inline payloads shaped
like the provider's insights/salary-benchmark response.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from providers.adapters import corpus as corpus_mod  # noqa: E402
from providers.adapters import hirebase_salary as hb  # noqa: E402
from providers.adapters.corpus import SalaryCorpus  # noqa: E402
from providers.adapters.hirebase_salary import (  # noqa: E402
    HirebaseError, HirebaseSalaryProvider, NotConnected, parse_payload)
from providers.salary_service import (  # noqa: E402
    SalaryService, compare_to_floor_target_stretch)

# -- fixtures ---------------------------------------------------------

FIXTURE_HIREBASE_TITLE = {
    "data": {
        "title": "Product Manager",
        "median": 165000, "p25": 140000, "p75": 195000,
        "confidence": 0.82, "sample_size": 412, "currency": "usd",
    }
}
FIXTURE_HIREBASE_URL = {
    "median_salary": "120,000", "percentile_25": 100000,
    "percentile_75": 145000, "confidence": "high", "n": 87,
    "salary_currency": "GBP",
}
FIXTURE_HIREBASE_NO_MEDIAN = {"data": {"p25": 90000, "p75": 130000}}
FIXTURE_HIREBASE_INVERTED = {"median": 100000, "p25": 120000,
                             "p75": 130000}


def fake_transport(payload, calls=None):
    def transport(method, url, headers, body):
        if calls is not None:
            calls.append({"method": method, "url": url,
                          "headers": headers, "body": body})
        return payload
    return transport


def corpus_rows(count=10, *, title="Product Manager", region="US",
                level="Senior", currency="USD", start=100000,
                step=10000):
    return [{"salary": start + i * step, "title": title,
             "region": region, "level": level, "currency": currency,
             "url": f"https://example.invalid/jobs/{currency}-{level}-{i}"}
            for i in range(count)]


class HirebaseParseTests(unittest.TestCase):
    def test_title_fixture(self):
        bench = parse_payload(FIXTURE_HIREBASE_TITLE)
        self.assertEqual(bench.median, 165000)
        self.assertEqual(bench.p25, 140000)
        self.assertEqual(bench.p75, 195000)
        self.assertEqual(bench.confidence, 0.82)
        self.assertEqual(bench.n, 412)
        self.assertEqual(bench.source, "hirebase")
        self.assertEqual(bench.tier, "hirebase_direct")
        self.assertEqual(bench.currency, "USD")

    def test_url_fixture_field_spellings_and_label_confidence(self):
        bench = parse_payload(FIXTURE_HIREBASE_URL)
        self.assertEqual(bench.median, 120000)
        self.assertEqual(bench.confidence, 0.9)  # "high"
        self.assertEqual(bench.currency, "GBP")

    def test_percentage_confidence_and_missing_confidence(self):
        bench = parse_payload({"median": 100, "confidence": 75})
        self.assertEqual(bench.confidence, 0.75)
        bench = parse_payload({"median": 100, "n": 3})
        self.assertEqual(bench.confidence, 0.2)  # from sample size
        bench = parse_payload({"median": 100})
        self.assertEqual(bench.confidence, 0.5)  # unknown, stated

    def test_no_median_is_error_not_invention(self):
        with self.assertRaises(HirebaseError):
            parse_payload(FIXTURE_HIREBASE_NO_MEDIAN)

    def test_inverted_percentiles_rejected(self):
        with self.assertRaises(HirebaseError):
            parse_payload(FIXTURE_HIREBASE_INVERTED)


class HirebaseProviderTests(unittest.TestCase):
    def test_missing_key_not_connected_with_link_and_no_transport(self):
        calls = []
        provider = HirebaseSalaryProvider(
            transport=fake_transport(FIXTURE_HIREBASE_TITLE, calls))
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(provider.connected())
            with self.assertRaises(NotConnected) as ctx:
                provider.benchmark("Product Manager")
        self.assertEqual(calls, [])  # never reached the network
        self.assertIn("hirebase.org", str(ctx.exception))
        self.assertIn("5 salary benchmarks", str(ctx.exception))
        self.assertEqual(ctx.exception.connect_url, hb.CONNECT_URL)
        self.assertEqual(ctx.exception.env_key, "HIREBASE_API_KEY")
        status = provider.status()
        self.assertFalse(status["connected"])
        self.assertEqual(status["connect_url"], hb.CONNECT_URL)

    def test_env_key_title_request(self):
        calls = []
        provider = HirebaseSalaryProvider(
            transport=fake_transport(FIXTURE_HIREBASE_TITLE, calls))
        with mock.patch.dict(os.environ,
                             {"HIREBASE_API_KEY": "test-key"}):
            bench = provider.benchmark("Product Manager", region="US",
                                       level="Senior")
        self.assertEqual(bench.median, 165000)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["body"]["title"], "Product Manager")
        self.assertEqual(calls[0]["body"]["region"], "US")
        self.assertEqual(calls[0]["headers"]["Authorization"],
                         "Bearer test-key")

    def test_url_request(self):
        calls = []
        provider = HirebaseSalaryProvider(
            api_key="test-key",
            transport=fake_transport(FIXTURE_HIREBASE_URL, calls))
        bench = provider.benchmark(
            url="https://example.invalid/jobs/42")
        self.assertEqual(bench.median, 120000)
        self.assertEqual(calls[0]["body"]["url"],
                         "https://example.invalid/jobs/42")
        self.assertNotIn("title", calls[0]["body"])

    def test_neither_title_nor_url(self):
        provider = HirebaseSalaryProvider(api_key="test-key")
        with self.assertRaises(ValueError):
            provider.benchmark()


class CorpusTests(unittest.TestCase):
    def test_percentiles_known_values(self):
        corpus = SalaryCorpus()
        result = corpus.ingest(corpus_rows(10))  # 100k..190k step 10k
        self.assertEqual(result, {"ingested": 10, "skipped": 0,
                                  "duplicates": 0, "total": 10})
        bench = corpus.benchmark("Product Manager", "US")
        self.assertEqual(bench.median, 145000)
        self.assertEqual(bench.p25, 122500)
        self.assertEqual(bench.p75, 167500)
        self.assertEqual(bench.n, 10)
        self.assertEqual(bench.confidence, 0.6)
        self.assertEqual(bench.source, "corpus")
        self.assertEqual(bench.tier, "self_built")
        self.assertEqual(bench.currency, "USD")

    def test_cold_start_label_and_grade(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(3))
        detail = corpus.benchmark_detail("Product Manager", "US")
        self.assertTrue(detail["cold_start"])
        self.assertIn("cold start", detail["label"])
        self.assertIn("3 ingested postings", detail["label"])
        self.assertEqual(detail["confidence_grade"], "very_low")
        self.assertEqual(detail["benchmark"].confidence, 0.2)

    def test_confidence_grades_by_sample_size(self):
        for n, grade in ((0, "none"), (1, "very_low"), (5, "low"),
                         (10, "medium"), (30, "high"), (100, "very_high")):
            self.assertEqual(corpus_mod.confidence_for_n(n)[1], grade)

    def test_no_data_returns_none_with_reason(self):
        detail = SalaryCorpus().benchmark_detail("Product Manager", "US")
        self.assertIsNone(detail["benchmark"])
        self.assertEqual(detail["n"], 0)
        self.assertIn("cannot answer", detail["label"])

    def test_range_midpoint_monthly_annualised_and_skips(self):
        corpus = SalaryCorpus()
        result = corpus.ingest([
            {"salary_min": 100000, "salary_max": 140000,
             "title": "Product Manager", "region": "US",
             "currency": "USD"},
            {"salary": 10000, "period": "month",
             "title": "Product Manager", "region": "US",
             "currency": "USD"},
            {"title": "Product Manager", "region": "US"},  # no salary
            {"salary": 50000, "region": "US"},              # no title
            "not a dict",
        ])
        self.assertEqual(result["ingested"], 2)
        self.assertEqual(result["skipped"], 3)
        bench = corpus.benchmark("Product Manager", "US")
        self.assertEqual(bench.median, 120000)  # midpoint & 10k x 12

    def test_dedupe_by_url(self):
        corpus = SalaryCorpus()
        rows = corpus_rows(4)
        corpus.ingest(rows)
        again = corpus.ingest(rows)
        self.assertEqual(again["duplicates"], 4)
        self.assertEqual(len(corpus), 4)

    def test_currency_groups_never_mixed(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(6, currency="USD"))
        corpus.ingest(corpus_rows(2, currency="GBP", start=80000))
        detail = corpus.benchmark_detail("Product Manager", "US")
        self.assertEqual(detail["currency"], "USD")
        self.assertEqual(detail["n"], 6)
        self.assertEqual(detail["excluded_other_currency"], 2)
        self.assertIn("never converted", detail["label"])
        gbp = corpus.benchmark("Product Manager", "US", currency="GBP")
        self.assertEqual(gbp.n, 2)
        self.assertEqual(gbp.currency, "GBP")

    def test_level_filter_and_any_level_fallback_discount(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(10, level="Senior"))
        senior = corpus.benchmark_detail("Product Manager", "US",
                                         level="Senior")
        self.assertEqual(senior["match_scope"],
                         "exact_title_region_level")
        junior = corpus.benchmark_detail("Product Manager", "US",
                                         level="Associate")
        self.assertEqual(junior["match_scope"],
                         "exact_title_region_any_level")
        self.assertLess(junior["benchmark"].confidence,
                        senior["benchmark"].confidence)

    def test_title_token_fallback_and_region_alias(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(10, title="Senior Product Manager",
                                  region="United States"))
        detail = corpus.benchmark_detail("Product Manager", "US")
        self.assertEqual(detail["match_scope"], "title_tokens_region")
        self.assertEqual(detail["n"], 10)

    def test_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "corpus.json"
            corpus = SalaryCorpus(path)
            corpus.ingest(corpus_rows(10))
            self.assertTrue(path.exists())
            reloaded = SalaryCorpus(path)
            self.assertEqual(len(reloaded), 10)
            self.assertEqual(
                reloaded.benchmark("Product Manager", "US").median,
                145000)
            # Dedupe survives reload.
            self.assertEqual(reloaded.ingest(corpus_rows(10))
                             ["duplicates"], 10)

    def test_corrupt_file_raises_instead_of_starting_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corpus.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                SalaryCorpus(path)


class SalaryServiceTests(unittest.TestCase):
    def _service(self, *, payload=FIXTURE_HIREBASE_TITLE, key="test-key",
                 corpus=None):
        provider = HirebaseSalaryProvider(
            api_key=key, transport=fake_transport(payload))
        return SalaryService(hirebase=provider,
                             corpus=corpus or SalaryCorpus())

    def test_hirebase_serves_first_and_is_labelled(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(10))
        result = self._service(corpus=corpus).benchmark(
            "Product Manager", region="US")
        self.assertEqual(result["source"], "hirebase")
        self.assertEqual(result["tier"], "hirebase_direct")
        self.assertEqual(result["benchmark"].median, 165000)
        self.assertEqual(result["attempts"],
                         [{"provider": "hirebase", "status": "served",
                           "detail": "insights/salary-benchmark"}])
        self.assertIsNone(result["connect"])

    def test_not_connected_falls_through_to_corpus_with_link(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(10))
        service = self._service(key=None, corpus=corpus)
        with mock.patch.dict(os.environ, {}, clear=True):
            result = service.benchmark("Product Manager", region="US")
        self.assertEqual(result["source"], "corpus")
        self.assertEqual(result["benchmark"].median, 145000)
        self.assertEqual([a["status"] for a in result["attempts"]],
                         ["not_connected", "served"])
        self.assertEqual(result["connect"]["connect_url"],
                         hb.CONNECT_URL)
        self.assertIn("5 salary benchmarks",
                      result["connect"]["free_tier"])

    def test_provider_error_falls_through_to_corpus(self):
        corpus = SalaryCorpus()
        corpus.ingest(corpus_rows(10))
        service = self._service(payload=FIXTURE_HIREBASE_NO_MEDIAN,
                                corpus=corpus)
        result = service.benchmark("Product Manager", region="US")
        self.assertEqual(result["source"], "corpus")
        self.assertEqual(result["attempts"][0]["status"], "error")

    def test_both_tiers_empty_is_none_with_attempts(self):
        service = self._service(key=None)
        with mock.patch.dict(os.environ, {}, clear=True):
            result = service.benchmark("Product Manager", region="US")
        self.assertIsNone(result["benchmark"])
        self.assertIsNone(result["source"])
        self.assertEqual([a["status"] for a in result["attempts"]],
                         ["not_connected", "no_data"])
        self.assertEqual(result["confidence_label"], "none")

    def test_url_only_without_key_explains_corpus_skip(self):
        service = self._service(key=None)
        with mock.patch.dict(os.environ, {}, clear=True):
            result = service.benchmark(
                url="https://example.invalid/jobs/42")
        self.assertIsNone(result["benchmark"])
        self.assertEqual(result["attempts"][1]["status"], "skipped")

    def test_status_probe(self):
        status = self._service().status()
        self.assertEqual(status["waterfall"], ["hirebase", "corpus"])
        self.assertTrue(status["tiers"]["hirebase"]["connected"])
        self.assertTrue(status["tiers"]["corpus"]["connected"])


class ComparisonTests(unittest.TestCase):
    FTS = {"floor": 150000, "target": 180000, "stretch": 210000,
           "currency": "USD", "period": "year", "region": "US",
           "level": "Senior"}

    def _bench(self, median, currency="USD"):
        return parse_payload({"median": median, "p25": median - 20000,
                              "p75": median + 20000,
                              "currency": currency})

    def test_below_floor(self):
        result = compare_to_floor_target_stretch(self._bench(120000),
                                                 self.FTS)
        self.assertEqual(result["verdict"], "below_floor")
        self.assertEqual(result["position"], "below_target")
        self.assertTrue(result["p75_reaches_floor"] is False)

    def test_inside_below_and_above_target(self):
        inside = compare_to_floor_target_stretch(self._bench(165000),
                                                 self.FTS)
        self.assertEqual(inside["verdict"], "inside")
        self.assertEqual(inside["position"], "below_target")
        above = compare_to_floor_target_stretch(self._bench(190000),
                                                self.FTS)
        self.assertEqual(above["verdict"], "inside")
        self.assertEqual(above["position"], "at_or_above_target")

    def test_above_stretch(self):
        result = compare_to_floor_target_stretch(self._bench(240000),
                                                 self.FTS)
        self.assertEqual(result["verdict"], "above_stretch")
        self.assertGreater(result["median_vs_stretch"], 1)

    def test_currency_mismatch_manual_review(self):
        result = compare_to_floor_target_stretch(
            self._bench(165000, currency="GBP"), self.FTS)
        self.assertEqual(result["verdict"], "currency_mismatch")

    def test_monthly_benchmark_dict_annualised(self):
        monthly = {"floor": 1000000, "target": 1500000,
                   "stretch": 2000000, "currency": "NGN",
                   "period": "month"}
        bench = parse_payload({"median": 18000000, "currency": "NGN"})
        result = compare_to_floor_target_stretch(bench, monthly)
        self.assertEqual(result["verdict"], "inside")
        self.assertEqual(result["floor"], 12000000)
        self.assertEqual(result["position"], "at_or_above_target")

    def test_service_wires_comparison(self):
        provider = HirebaseSalaryProvider(
            api_key="test-key",
            transport=fake_transport(FIXTURE_HIREBASE_TITLE))
        service = SalaryService(hirebase=provider, corpus=SalaryCorpus())
        result = service.benchmark("Product Manager", region="US",
                                   floor_target_stretch=self.FTS)
        self.assertEqual(result["comparison"]["verdict"], "inside")
        self.assertEqual(result["comparison"]["source"], "hirebase")


if __name__ == "__main__":
    unittest.main()
