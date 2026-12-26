"""YC no-date exception is visible on the board, and the preferred
title that drives it is editable in Settings."""
import http.client
import os
import re
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "state"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_state import Store  # noqa: E402
import seed_demo  # noqa: E402
from server import App, make_handler  # noqa: E402


def csrf_of(page):
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


class YcExceptionUiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "ui.db"))
        seed_demo.seed(self.store)
        self.app = App(self.store, user_token="test-token")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0),
                                          make_handler(self.app))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()
        self.cookie = ""

    def tearDown(self):
        self.server.shutdown()
        self.store.close()
        self.tmp.cleanup()

    def request(self, method, path, form=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=5)
        headers = {"Cookie": self.cookie}
        body = None
        if form is not None:
            body = urlencode(form)
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            headers["Referer"] = f"http://127.0.0.1:{self.port}/review"
        conn.request(method, path, body, headers)
        resp = conn.getresponse()
        text = resp.read().decode()
        set_cookie = resp.getheader("Set-Cookie")
        if set_cookie:
            self.cookie = set_cookie.split(";")[0]
        return resp.status, resp.getheader("Location") or "", text

    def test_review_shows_yc_exception_card(self):
        _, _, page = self.request("GET", "/review")
        self.assertIn("YC no-date exception", page)
        self.assertIn("preferred title family (Registered Nurse)", page)
        self.assertIn("Posting date unknown", page)

    def test_settings_preferred_title_round_trip(self):
        _, _, page = self.request("GET", "/settings")
        self.assertIn("Preferred title", page)
        self.assertIn('name="preferred_title" value="Registered Nurse"',
                      page)
        status, _, _ = self.request("POST", "/unlock", {
            "csrf": csrf_of(page), "token": "test-token"})
        self.assertEqual(status, 303)
        _, _, page = self.request("GET", "/settings")
        status, _, _ = self.request("POST", "/settings/profile", {
            "csrf": csrf_of(page), "name": "Demo Candidate",
            "email": "demo@example.com", "phone": "",
            "home_country": "Canada", "master_resume": "Demo",
            "preferred_title": "Staff Nurse"})
        self.assertEqual(status, 303)
        profile = self.store.get_setting("profile", {})
        self.assertEqual(profile.get("preferred_title"), "Staff Nurse")


if __name__ == "__main__":
    unittest.main()
