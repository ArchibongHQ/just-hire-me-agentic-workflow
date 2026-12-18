"""One transport default (proposal Item 5).

Stdio is the default and the only transport unless the user explicitly
opts into HTTP. Setting a port alone no longer switches transport.
HTTP carries a warning: it has no auth of its own.
"""
import importlib.util
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent


def load_server():
    spec = importlib.util.spec_from_file_location(
        "mcp_server", PACKAGE / "mcp-server" / "server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_server()

    def test_default_is_stdio(self):
        choice = self.mod.choose_transport([], {})
        self.assertEqual(choice["transport"], "stdio")

    def test_port_alone_does_not_switch(self):
        choice = self.mod.choose_transport([], {"JAW_HTTP_PORT": "8765"})
        self.assertEqual(choice["transport"], "stdio")
        self.assertIn("JAW_TRANSPORT=http", choice["warning"])

    def test_explicit_setting_enables_http_with_warning(self):
        choice = self.mod.choose_transport(
            [], {"JAW_TRANSPORT": "http", "JAW_HTTP_PORT": "8765"})
        self.assertEqual(choice["transport"], "http")
        self.assertEqual(choice["port"], 8765)
        self.assertIn("no auth", choice["warning"])

    def test_http_flag_is_explicit_opt_in(self):
        choice = self.mod.choose_transport(["--http", "9000"], {})
        self.assertEqual(choice["transport"], "http")
        self.assertEqual(choice["port"], 9000)

    def test_stdio_flag_wins(self):
        choice = self.mod.choose_transport(
            ["--stdio"], {"JAW_TRANSPORT": "http",
                          "JAW_HTTP_PORT": "8765"})
        self.assertEqual(choice["transport"], "stdio")

    def test_remote_host_refused_without_second_opt_in(self):
        choice = self.mod.choose_transport(
            [], {"JAW_TRANSPORT": "http", "JAW_HTTP_PORT": "8765",
                 "JAW_HTTP_HOST": "0.0.0.0"})
        self.assertEqual(choice["transport"], "refused")
        allowed = self.mod.choose_transport(
            [], {"JAW_TRANSPORT": "http", "JAW_HTTP_PORT": "8765",
                 "JAW_HTTP_HOST": "0.0.0.0",
                 "JAW_HTTP_ALLOW_REMOTE": "1"})
        self.assertEqual(allowed["transport"], "http")




class HttpOriginGuardTest(unittest.TestCase):
    """Row 70: Streamable HTTP refuses cross-origin browser calls."""

    @classmethod
    def setUpClass(cls):
        cls.mod = load_server()

    def test_no_origin_local_host_passes(self):
        self.assertTrue(self.mod._http_origin_allowed(
            {"Host": "127.0.0.1:8765"}))
        self.assertTrue(self.mod._http_origin_allowed(
            {"Host": "localhost:8765",
             "Origin": "http://localhost:3000"}))

    def test_foreign_origin_refused(self):
        self.assertFalse(self.mod._http_origin_allowed(
            {"Host": "127.0.0.1:8765",
             "Origin": "https://evil.example"}))

    def test_rebinding_host_refused(self):
        self.assertFalse(self.mod._http_origin_allowed(
            {"Host": "evil.example:8765"}))


if __name__ == "__main__":
    unittest.main()
