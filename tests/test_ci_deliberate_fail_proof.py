"""Scratch proof that CI catches a failing Python test.

This file exists only on a scratch branch. It must never merge.
"""
import unittest


class DeliberateFailProofTest(unittest.TestCase):
    def test_deliberate_failure(self):
        self.assertEqual(1, 2, "deliberate failure: CI must catch this")
