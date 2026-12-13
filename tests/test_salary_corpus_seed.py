"""Salary corpus seed plus hunt growth, bias labelled (Item 19)."""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from providers.adapters.corpus import SalaryCorpus, seed_rows


class SeedTest(unittest.TestCase):
    def test_seed_rows_labelled_example(self):
        rows = seed_rows()
        self.assertGreaterEqual(len(rows), 20)
        self.assertTrue(all(r["source"] == "seed_example" for r in rows))

    def test_seeded_corpus_bias_labelled(self):
        corpus = SalaryCorpus(None, autosave=False)
        corpus.ingest(seed_rows())
        detail = corpus.benchmark_detail("Product Manager", region="US",
                                         level="Senior")
        self.assertIn("bias", detail)
        self.assertIn("seed", detail["bias"].lower())

    def test_hunt_rows_dilute_seed_bias(self):
        corpus = SalaryCorpus(None, autosave=False)
        corpus.ingest(seed_rows())
        corpus.ingest([{"title": "Product Manager", "salary": 200000,
                        "region": "US", "level": "Senior",
                        "currency": "USD", "source": "hunt",
                        "url": f"https://example.com/{i}"}
                       for i in range(30)])
        detail = corpus.benchmark_detail("Product Manager", region="US",
                                         level="Senior")
        self.assertIn("hunt", detail["bias"].lower())


if __name__ == "__main__":
    unittest.main()
