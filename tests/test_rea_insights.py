import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scoring.grow import grow_gaps
from scoring.skill_evidence import skill_score, top_shortlist
from discovery.openings_snapshot import snapshot

class Grow(unittest.TestCase):
    def test_counts_distinct_roles_and_filters_weak(self):
        r = grow_gaps([
            {"fit": 80, "missing": ["kubernetes", "kubernetes"], "company": "A"},
            {"fit": 70, "missing": ["kubernetes", "sql"], "company": "B"},
            {"fit": 40, "missing": ["sql"], "company": "C"}])
        self.assertEqual(r["considered_roles"], 2)
        self.assertEqual(r["gaps"][0]["roles_asking"], 2)
        self.assertIn("not found", r["gaps"][0]["note"])
    def test_empty(self):
        self.assertEqual(grow_gaps([])["gaps"], [])

class SkillEvidence(unittest.TestCase):
    def test_work_outweighs_list(self):
        rows = skill_score([{"skill": "sql", "origin": "skills_list"},
                            {"skill": "sql", "origin": "work"},
                            {"skill": "go", "origin": "skills_list"}])
        self.assertEqual(rows[0]["skill"], "sql")
        self.assertEqual(rows[0]["weight"], 1.0)
        self.assertEqual(rows[0]["evidence"], 2)
    def test_shortlist_cap(self):
        self.assertEqual(len(top_shortlist([{"fit": i} for i in range(50)])), 40)

class Snapshot(unittest.TestCase):
    def test_excludes_closed_and_private_fields(self):
        r = snapshot([
            {"title": "PM", "company": "A", "ring": 1, "status": "pending",
             "notes": "private"},
            {"title": "PM", "company": "B", "ring": 1, "status": "closed"},
            {"title": "PM", "company": "C", "ring": 9, "status": "pending"}],
            "2026-12-14")
        self.assertEqual(r["count"], 1)
        self.assertNotIn("notes", r["openings"][0])
        self.assertEqual(r["openings"][0]["checked"], "not recorded")

if __name__ == "__main__":
    unittest.main()
