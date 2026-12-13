"""Proof vocabulary from the CV, capped weight (proposal Item 12).

Vocabulary terms count only when the master itself contains them.
The bonus is capped so vocabulary can never outweigh evidence.
"""
import sys
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))

from scoring.proof import VOCABULARY_CAP, proof_fit, proof_vocabulary

MASTER = ("Built dispatch and pricing engines for a marketplace. "
          "Payment rails, KYC and AML checks, alternative credit "
          "scoring with SQL. PRD authorship for cold start growth.")


class VocabularyTest(unittest.TestCase):
    def test_vocabulary_sourced_from_master_only(self):
        vocab = proof_vocabulary(MASTER)
        self.assertIn("dispatch", vocab)
        self.assertIn("kyc", vocab)
        self.assertNotIn("blockchain", vocab)
        self.assertEqual(proof_vocabulary(""), [])
        self.assertEqual(proof_vocabulary("Cooking and gardening."), [])

    def test_bonus_capped_and_labelled(self):
        jd = ("Need dispatch, pricing, marketplace, payment rails, "
              "KYC, AML, credit, SQL, PRD, cold start. Portfolio and "
              "roadmap required.")
        result = proof_fit(jd, MASTER)
        self.assertLessEqual(result["vocabulary_bonus"], VOCABULARY_CAP)
        self.assertLessEqual(result["score"], 100)
        self.assertIn("vocabulary", result["detail"].lower())

    def test_no_vocabulary_no_bonus(self):
        result = proof_fit("Portfolio required.", "I cook well.")
        self.assertEqual(result["vocabulary_bonus"], 0)


if __name__ == "__main__":
    unittest.main()
