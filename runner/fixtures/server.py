#!/usr/bin/env python3
"""Local mock apply pages for testing the submission runner.

Stdlib only. Never points at a real employer.

    python3 fixtures/server.py --port 8765
    # then open http://127.0.0.1:8765/greenhouse  (etc.)

Routes:
    /greenhouse  Greenhouse-style form (first/last name, uploads, select)
    /lever       Lever-style form (full name, salary field, radio group)
    /captcha     CAPTCHA gate page
    /login       Login / create-account gate page
    /unknown     Form with an unknown knockout question
    /quiet       Form whose success page shows no confirmation wording

Every POST is recorded on the server object as
``server.submissions``: [{"path", "fields", "files"}] so tests can
assert exactly what was sent.
"""

from __future__ import annotations

import argparse
import html
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

GREENHOUSE = """<!doctype html><html><head><title>Apply</title></head><body>
<h1>Product Manager at Example Co</h1>
<form method="post" action="/submit/greenhouse" enctype="multipart/form-data">
  <label for="first_name">First Name *</label>
  <input id="first_name" name="first_name" required>
  <label for="last_name">Last Name *</label>
  <input id="last_name" name="last_name" required>
  <label for="email">Email *</label>
  <input id="email" name="email" type="email" required>
  <label for="phone">Phone</label>
  <input id="phone" name="phone" type="tel">
  <label for="linkedin">LinkedIn Profile</label>
  <input id="linkedin" name="linkedin">
  <label for="location">Location (City)</label>
  <input id="location" name="location">
  <label for="resume">Resume/CV *</label>
  <input id="resume" name="resume" type="file" required>
  <label for="cover">Cover Letter</label>
  <input id="cover" name="cover_letter" type="file">
  <label for="auth">Are you legally authorized to work in the country
    where this job is located? *</label>
  <select id="auth" name="work_authorisation" required>
    <option value="">Select...</option>
    <option value="yes">Yes</option>
    <option value="no">No</option>
  </select>
  <button type="submit">Submit Application</button>
</form></body></html>"""

LEVER = """<!doctype html><html><head><title>Apply</title></head><body>
<h1>Associate Product Manager at Sample Ltd</h1>
<form method="post" action="/submit/lever" enctype="multipart/form-data">
  <label>Full name * <input name="name" required></label>
  <label>Email * <input name="email" type="email" required></label>
  <label>Phone <input name="phone" type="tel"></label>
  <label>LinkedIn URL <input name="linkedin"></label>
  <label>Current location <input name="location"></label>
  <label>Resume/CV * <input name="resume" type="file" required></label>
  <label>Cover letter <input name="cover_letter" type="file"></label>
  <label>What is your salary expectation? *
    <input name="salary_expectation" required></label>
  <fieldset>
    <legend>Are you willing to relocate for this role? *</legend>
    <label><input type="radio" name="relocate" value="yes" required> Yes</label>
    <label><input type="radio" name="relocate" value="no"> No</label>
  </fieldset>
  <button type="submit">Submit application</button>
</form></body></html>"""

CAPTCHA = """<!doctype html><html><head><title>Verify</title></head><body>
<h1>One more step</h1>
<p>Please complete the CAPTCHA to continue with your application.</p>
<form method="post" action="/submit/captcha">
  <label><input type="checkbox" name="robot"> I'm not a robot</label>
  <button type="submit">Continue</button>
</form></body></html>"""

LOGIN = """<!doctype html><html><head><title>Sign in</title></head><body>
<h1>Sign in to apply</h1>
<p>Create an account to continue if you do not have one yet.</p>
<form method="post" action="/submit/login">
  <label>Email <input name="email" type="email" required></label>
  <label>Password <input name="password" type="password" required></label>
  <button type="submit">Sign in</button>
</form></body></html>"""

UNKNOWN = """<!doctype html><html><head><title>Apply</title></head><body>
<h1>Operations Manager at Example Co</h1>
<form method="post" action="/submit/unknown" enctype="multipart/form-data">
  <label>Full name * <input name="name" required></label>
  <label>Email * <input name="email" type="email" required></label>
  <label>Resume/CV * <input name="resume" type="file" required></label>
  <label for="licence">Do you hold a valid commercial pilot licence? *</label>
  <select id="licence" name="pilot_licence" required>
    <option value="">Select...</option>
    <option value="yes">Yes</option>
    <option value="no">No</option>
  </select>
  <button type="submit">Submit Application</button>
</form></body></html>"""

QUIET = GREENHOUSE.replace("/submit/greenhouse", "/submit/quiet")

CONFIRMATIONS = {
    "/submit/greenhouse":
        "Thank you for applying. Your application has been received.",
    "/submit/lever":
        "Application submitted successfully. We will be in touch.",
    "/submit/quiet": "Done.",
}

PAGES = {
    "/greenhouse": GREENHOUSE,
    "/lever": LEVER,
    "/captcha": CAPTCHA,
    "/login": LOGIN,
    "/unknown": UNKNOWN,
    "/quiet": QUIET,
}


def _parse_body(raw, content_type):
    """Minimal form parser: returns (fields, files) name -> value/filename."""
    fields, files = {}, {}
    if content_type.startswith("application/x-www-form-urlencoded"):
        for key, values in parse_qs(raw.decode("utf-8", "replace")).items():
            fields[key] = values[0]
        return fields, files
    match = re.search(r"boundary=(.+)", content_type)
    if not match:
        return fields, files
    boundary = match.group(1).strip().strip('"').encode()
    for part in raw.split(b"--" + boundary):
        head, sep, body = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        disposition = head.decode("utf-8", "replace")
        name = re.search(r'name="([^"]+)"', disposition)
        if not name:
            continue
        filename = re.search(r'filename="([^"]*)"', disposition)
        value = body.rstrip(b"\r\n").decode("utf-8", "replace")
        if filename and filename.group(1):
            files[name.group(1)] = filename.group(1)
        elif not filename:
            fields[name.group(1)] = value
    return fields, files


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep test output clean
        pass

    def _send(self, body, status=200):
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        page = PAGES.get(self.path.split("?")[0])
        if page is None:
            self._send("<h1>Not found</h1>", status=404)
        else:
            self._send(page)

    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        fields, files = _parse_body(
            raw, self.headers.get("Content-Type", ""))
        self.server.submissions.append(
            {"path": path, "fields": fields, "files": files})
        wording = CONFIRMATIONS.get(path, "Thank you for applying.")
        self._send(
            f"<!doctype html><html><body><h1>{html.escape(wording)}</h1>"
            "</body></html>")


def make_server(host="127.0.0.1", port=0):
    server = ThreadingHTTPServer((host, port), FixtureHandler)
    server.submissions = []
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = make_server(args.host, args.port)
    print(f"Fixture pages at http://{args.host}:{args.port}/greenhouse "
          "(also /lever /captcha /login /unknown /quiet). Ctrl-C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
