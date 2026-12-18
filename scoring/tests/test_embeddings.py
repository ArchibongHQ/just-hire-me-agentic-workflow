"""Optional MiniLM module: tokenizer, cosine, honest failure."""

import json
import os
import tempfile
import unittest

from scoring.embeddings import cosine, load_vocab, wordpiece_tokenize

VOCAB = {"[PAD]": 0, "[UNK]": 100, "[CLS]": 101, "[SEP]": 102,
         "product": 200, "manager": 201, "##s": 202, "data": 203,
         "api": 204, ".": 205}


class WordpieceTest(unittest.TestCase):
    def test_known_words_and_subwords(self):
        ids = wordpiece_tokenize("Product managers, data APIs.", VOCAB)
        self.assertEqual(ids[0], 101)
        self.assertEqual(ids[-1], 102)
        self.assertIn(200, ids)
        self.assertIn(201, ids)
        self.assertIn(202, ids)  # ##s

    def test_unknown_word_becomes_unk(self):
        ids = wordpiece_tokenize("zxqvbnm", VOCAB)
        self.assertIn(100, ids)

    def test_truncation_keeps_sep(self):
        ids = wordpiece_tokenize("product " * 500, VOCAB, max_tokens=32)
        self.assertEqual(len(ids), 32)
        self.assertEqual(ids[-1], 102)

    def test_load_vocab(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "tokenizer.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"model": {"vocab": VOCAB}}, fh)
            self.assertEqual(load_vocab(path), VOCAB)


class CosineTest(unittest.TestCase):
    def test_cosine_bounds(self):
        self.assertAlmostEqual(cosine([1, 0], [1, 0]), 1.0)
        self.assertAlmostEqual(cosine([1, 0], [0, 1]), 0.0)
        self.assertEqual(cosine([0, 0], [1, 1]), 0.0)


if __name__ == "__main__":
    unittest.main()
