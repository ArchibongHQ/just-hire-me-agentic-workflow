"""Seed tools: set_employer_seeds and run_ats_sweep (Item 10).

Tokens are explicit and validated, never guessed. The sweep records
a scan run and returns due sources; network stays opt-in.
"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PACKAGE))
sys.path.insert(0, str(PACKAGE / "state"))


def load_server():
    spec = importlib.util.spec_from_file_location(
        "mcp_server", PACKAGE / "mcp-server" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SeedToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_server()

    def _ctx(self, tmp):
        from jaw_state.store import Store
        store = Store(str(Path(tmp) / "jaw.db"))
        store.seed_defaults()
        server = self.mod.build_server(db_path=str(Path(tmp) / "jaw.db"))
        return server.ctx, store

    def test_set_and_sweep(self):
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            ctx, store = self._ctx(tmp)
            result = self.mod.tool_set_employer_seeds(ctx, {"seeds": [
                {"company": "Acme", "ats": "greenhouse",
                 "board_token": "acme"},
                {"company": "Beta", "ats": "lever", "site": "beta"},
                {"company": "Gamma", "ats": "manual"},
            ]})
            self.assertEqual(result["stored"], 3)
            self.assertEqual(result["fetchable"], 2)
            sweep = self.mod.tool_run_ats_sweep(ctx, {})
            self.assertEqual(len(sweep["due_sources"]), 2)
            self.assertIn("JAW_ATS_ALLOW_NETWORK", sweep["network"])
            runs = store.list_scan_runs()
            self.assertTrue(any(r["source"] == "ats_sweep"
                                for r in runs))
            store.close()

    def test_invalid_seed_refused_nothing_stored(self):
        with tempfile.TemporaryDirectory(
                ignore_cleanup_errors=True) as tmp:
            ctx, store = self._ctx(tmp)
            with self.assertRaises(Exception):
                self.mod.tool_set_employer_seeds(ctx, {"seeds": [
                    {"company": "Acme", "ats": "greenhouse"}]})
            self.assertEqual(store.get_setting("employer_seeds"), None)
            store.close()

    def test_tools_registered(self):
        names = [t[0] for t in self.mod.TOOLS]
        self.assertIn("set_employer_seeds", names)
        self.assertIn("run_ats_sweep", names)


if __name__ == "__main__":
    unittest.main()
