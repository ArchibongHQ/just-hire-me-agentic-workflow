"""Master CV file UI: Settings card, upload, downloads."""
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
from server import App, make_handler  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402


class MasterCvUiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "ui.db"))
        self.ids = seed_demo.seed(self.store)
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

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port,
                                          timeout=5)
        all_headers = {"Cookie": self.cookie}
        all_headers.update(headers or {})
        conn.request(method, path, body, all_headers)
        resp = conn.getresponse()
        data = resp.read()
        set_cookie = resp.getheader("Set-Cookie") or ""
        if set_cookie:
            self.cookie = set_cookie.split(";")[0]
        return resp.status, resp.getheader("Location") or "", data

    def csrf(self, page):
        return re.search(r'name="csrf" value="([^"]+)"',
                         page).group(1)

    def unlock(self):
        _, _, page = self.request("GET", "/settings")
        status, location, _ = self.request(
            "POST", "/unlock",
            urlencode({"csrf": self.csrf(page.decode()),
                       "token": "test-token"}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 303)
        self.assertIn("Unlocked", location)

    def test_settings_card_shows_twins_and_consent(self):
        _, _, page = self.request("GET", "/settings")
        text = page.decode()
        self.assertIn("Master CV file", text)
        self.assertIn("both PDF and DOCX twins held", text)
        self.assertIn("Demo-Candidate-Resume.docx", text)
        self.assertIn("Allow labelled text fallback", text)
        self.assertIn("/settings/master-file/docx", text)

    def test_packet_card_and_downloads(self):
        _, _, page = self.request("GET", "/pipeline")
        text = page.decode()
        self.assertIn("Packet CV file:", text)
        self.assertIn("Demo-Candidate-Senior-Nurse-Resume.docx", text)
        self.assertIn("Upload this exact file", text)
        status, _, data = self.request(
            "GET", f"/packets/{self.ids['packet']}/cv-file")
        self.assertEqual(status, 200)
        self.assertTrue(data.startswith(b"PK"))
        status, _, data = self.request(
            "GET", "/settings/master-file/pdf")
        self.assertEqual(status, 200)
        self.assertTrue(data.startswith(b"%PDF-"))

    def test_upload_master_and_consent_toggle(self):
        self.unlock()
        _, _, page = self.request("GET", "/settings")
        csrf = self.csrf(page.decode())
        pdf = b"%PDF-1.4\n1 0 obj<</Type /Page>>endobj\n%%EOF\n"
        boundary = "----jawtestboundary"
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="csrf"\r\n\r\n'
            f"{csrf}\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="master_file"; '
            'filename="New-Master.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode() + pdf + f"\r\n--{boundary}--\r\n".encode()
        status, location, _ = self.request(
            "POST", "/settings/master-file", body,
            {"Content-Type":
             f"multipart/form-data; boundary={boundary}"})
        self.assertEqual(status, 303)
        self.assertIn("Master+PDF+file+stored", location)
        held = self.store.get_master_file("pdf",
                                          include_content=True)
        self.assertEqual(held["data"], pdf)
        self.assertEqual(held["filename"], "New-Master.pdf")
        _, _, page = self.request("GET", "/settings")
        status, location, _ = self.request(
            "POST", "/settings/text-fallback",
            urlencode({"csrf": self.csrf(page.decode()),
                       "allow_text_fallback": "1"}),
            {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 303)
        self.assertTrue(self.store.get_allow_text_fallback())


if __name__ == "__main__":
    unittest.main()
