"""Localhost token matrix (row 81), end to end over real HTTP.

Matrix: no token set, wrong token, correct token, missing CSRF,
second session stays locked, events stream needs unlock, and the
bind guard refuses a remote host without opt-in plus token.
"""
import http.client
import os
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "state"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jaw_state import Store  # noqa: E402
import seed_demo  # noqa: E402
from server import App, bind_verdict, make_handler  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


class Client:
    def __init__(self, port):
        self.port = port
        self.cookie = ""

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


def csrf_of(page):
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


class TokenMatrixTest(unittest.TestCase):
    def start(self, token):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(os.path.join(tmp.name, "ui.db"))
        self.addCleanup(store.close)
        ids = seed_demo.seed(store)
        app = App(store, user_token=token)
        server = ThreadingHTTPServer(("127.0.0.1", 0),
                                     make_handler(app))
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever,
                         daemon=True).start()
        return store, ids, Client(server.server_address[1])

    def test_blank_token_read_only_changes_refused(self):
        store, ids, client = self.start("")
        status, _, page = client.request("GET", "/review")
        self.assertEqual(status, 200)
        _, location, _ = client.request(
            "POST", f"/jobs/{ids['nurse']}/approve",
            {"csrf": csrf_of(page)})
        self.assertIn("err=", location)
        self.assertEqual(store.get_job(ids["nurse"])["status"],
                         "pending")
        status, _, _ = client.request("GET", "/events?once=1")
        self.assertEqual(status, 401)

    def test_wrong_then_correct_token_and_csrf(self):
        store, ids, client = self.start("test-token")
        _, _, page = client.request("GET", "/review")
        _, location, _ = client.request(
            "POST", "/unlock",
            {"csrf": csrf_of(page), "token": "wrong"})
        self.assertIn("err=", location)
        # Correct token but no CSRF still refuses.
        _, location, _ = client.request(
            "POST", "/unlock", {"token": "test-token"})
        self.assertIn("err=", location)
        _, _, page = client.request("GET", "/review")
        _, location, _ = client.request(
            "POST", "/unlock",
            {"csrf": csrf_of(page), "token": "test-token"})
        self.assertIn("Unlocked", location)
        _, _, page = client.request("GET", "/review")
        _, location, _ = client.request(
            "POST", f"/jobs/{ids['nurse']}/approve",
            {"csrf": csrf_of(page)})
        self.assertIn("Role+approved", location)
        status, _, _ = client.request("GET", "/events?once=1")
        self.assertEqual(status, 200)

    def test_second_session_stays_locked(self):
        store, ids, client = self.start("test-token")
        _, _, page = client.request("GET", "/review")
        client.request("POST", "/unlock",
                       {"csrf": csrf_of(page), "token": "test-token"})
        other = Client(client.port)
        _, _, page = other.request("GET", "/review")
        _, location, _ = other.request(
            "POST", f"/jobs/{ids['nurse']}/approve",
            {"csrf": csrf_of(page)})
        self.assertIn("err=", location)
        self.assertEqual(store.get_job(ids["nurse"])["status"],
                         "pending")

    def test_bind_verdict_matrix(self):
        self.assertTrue(bind_verdict("127.0.0.1", {})["allowed"])
        self.assertFalse(bind_verdict("0.0.0.0", {})["allowed"])
        self.assertFalse(bind_verdict(
            "0.0.0.0", {"JAW_UI_ALLOW_REMOTE": "1"})["allowed"])
        self.assertTrue(bind_verdict(
            "0.0.0.0", {"JAW_UI_ALLOW_REMOTE": "1",
                        "JAW_USER_TOKEN": "x"})["allowed"])


if __name__ == "__main__":
    unittest.main()
