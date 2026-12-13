"""Monthly warm-network drafts (proposal Item 21).

Drafts only. The user approves and sends. Contacts must be verified
or supplied by the user; guessed contacts never get a draft.
"""
import sys
import unittest
from datetime import date
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
from pipeline.warm_network import monthly_drafts, warm_network_due

CONTACTS = [
    {"name": "Ada Lovelace", "company": "Acme", "group": "founders",
     "verified": True, "email": "ada@example.com"},
    {"name": "Guessed Person", "company": "Beta", "group": "founders",
     "verified": False, "email": "guess@example.com"},
    {"name": "User Supplied", "company": "Gamma", "group": "colleagues",
     "source": "user_supplied"},
]


class WarmNetworkTest(unittest.TestCase):
    def test_only_verified_or_user_supplied_drafted(self):
        drafts = monthly_drafts(CONTACTS, profile={"name": "Sam"})
        names = [d["contact"] for d in drafts]
        self.assertIn("Ada Lovelace", names)
        self.assertIn("User Supplied", names)
        self.assertNotIn("Guessed Person", names)
        for draft in drafts:
            self.assertEqual(draft["status"], "draft_awaiting_user")
            self.assertFalse(draft["sent"])

    def test_monthly_due(self):
        self.assertTrue(warm_network_due(None, today=date(2026, 12, 13)))
        self.assertFalse(warm_network_due("2026-12-01",
                                          today=date(2026, 12, 13)))
        self.assertTrue(warm_network_due("2026-11-01",
                                         today=date(2026, 12, 13)))


if __name__ == "__main__":
    unittest.main()
