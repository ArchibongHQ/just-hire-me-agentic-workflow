"""Windows compatibility: select() on pipes dies with WinError 10038.

The conformance client must wait on a child process pipe with a reader
thread plus queue, never select/selectors (Winsock accepts sockets only).
"""
import importlib.util
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent.parent
HARNESS = PACKAGE / "conformance" / "run_conformance.py"


def load_harness():
    spec = importlib.util.spec_from_file_location("run_conformance", HARNESS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def client_for(script, timeout=2.0):
    mod = load_harness()
    fd, path = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(textwrap.dedent(script))
    client = mod.StdioClient([sys.executable, path], dict(os.environ), timeout)
    client._script = path
    return client


class SelectBanTest(unittest.TestCase):
    def test_no_select_on_pipes_anywhere(self):
        offenders = []
        for py in PACKAGE.rglob("*.py"):
            if "__pycache__" in py.parts or "tests" in py.parts:
                continue
            src = py.read_text(encoding="utf-8")
            if "import select" in src or "select.select" in src \
                    or "selectors." in src:
                offenders.append(str(py.relative_to(PACKAGE)))
        self.assertEqual(offenders, [])


class StdioClientTest(unittest.TestCase):
    def tearDown(self):
        c = getattr(self, "client", None)
        if c is not None:
            c.close()
            os.unlink(c._script)

    def test_reply_after_noise_lines(self):
        self.client = client_for("""
            import json, sys
            for line in sys.stdin:
                msg = json.loads(line)
                print("log noise, not json", flush=True)
                print(json.dumps({"jsonrpc": "2.0", "method": "ping"}),
                      flush=True)
                print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                                  "result": {"ok": True}}), flush=True)
        """)
        resp = self.client.request("initialize")
        self.assertEqual(resp["result"], {"ok": True})

    def test_eof_is_fatal_not_timeout(self):
        self.client = client_for("""
            import sys
            sys.stdin.readline()
            print("boom on stderr", file=sys.stderr, flush=True)
            sys.exit(3)
        """, timeout=5.0)
        start = time.time()
        with self.assertRaises(RuntimeError) as ctx:
            self.client.request("initialize")
        self.assertLess(time.time() - start, 4.0)
        self.assertIn("server closed stdout", str(ctx.exception))

    def test_timeout_deadline_not_reset_by_chatty_server(self):
        self.client = client_for("""
            import sys, time
            sys.stdin.readline()
            while True:
                print("still working", flush=True)
                time.sleep(0.2)
        """, timeout=1.0)
        start = time.time()
        with self.assertRaises(TimeoutError):
            self.client.request("initialize")
        self.assertLess(time.time() - start, 2.5)

    def test_utf8_pipe_decoding(self):
        self.client = client_for("""
            import json, sys
            sys.stdout.reconfigure(encoding="utf-8")
            for line in sys.stdin:
                msg = json.loads(line)
                print(json.dumps({"id": msg["id"],
                                  "result": "caf\\u00e9 \\u2014 ok"},
                                 ensure_ascii=False), flush=True)
        """)
        resp = self.client.request("initialize")
        self.assertIn("caf\u00e9", resp["result"])


if __name__ == "__main__":
    unittest.main()


class SweepFixesTest(unittest.TestCase):
    def test_resume_filename_transliterates(self):
        sys.path.insert(0, str(PACKAGE / "writing"))
        from jaw_writing.master_file import clean_resume_filename
        self.assertTrue(clean_resume_filename(
            "José García", "Product Manager", "pdf")
            .startswith("Jose-Garcia-"))
        self.assertTrue(clean_resume_filename(
            "Łukasz Żółwik", "PM", "pdf").startswith("Lukasz-Zolwik-"))
        self.assertLessEqual(len(clean_resume_filename(
            "A " * 40, "Role " * 40, "pdf")), 124)

    def test_timezone_fallback_without_tzdata(self):
        sys.path.insert(0, str(PACKAGE / "pipeline"))
        import notifications
        tz = notifications.resolve_timezone("Africa/Lagos")
        from datetime import datetime, timezone
        offset = datetime(2026, 1, 1, tzinfo=timezone.utc) \
            .astimezone(tz).utcoffset()
        self.assertEqual(offset.total_seconds(), 3600)
        settings = notifications.validate_notification_settings(
            {"timezone": "Africa/Lagos"})
        self.assertEqual(settings["timezone"], "Africa/Lagos")
        with self.assertRaises(ValueError):
            notifications.validate_notification_settings(
                {"timezone": "Not/AZone"})

    def test_disposition_and_content_length(self):
        sys.path.insert(0, str(PACKAGE / "ui"))
        import importlib.util as iu
        spec = iu.spec_from_file_location(
            "ui_server_sweep", PACKAGE / "ui" / "server.py")
        mod = iu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        header = mod._disposition("CON.pdf")
        self.assertIn("download-CON.pdf", header)
        header = mod._disposition('résumé "final".pdf')
        header.encode("latin-1")  # must not raise
        self.assertIn("filename*=UTF-8''", header)
        self.assertEqual(mod._content_length(
            {"Content-Length": "-5"}), 0)
        self.assertEqual(mod._content_length(
            {"Content-Length": "junk"}), 0)
        self.assertEqual(mod._content_length(
            {"Content-Length": "999999999"}), 10_000_000)
