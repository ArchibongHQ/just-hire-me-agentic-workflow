#!/usr/bin/env python3
"""Round-trip test: fixture state -> export -> import -> export again.

Asserts: sections survive, secret-looking keys are stripped at any depth,
the template bundle validates and holds no personal data.
Run: python3 test_roundtrip.py   (exit 0 = pass)
"""
import copy
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from bundle import find_secret_keys, strip_secrets, validate  # noqa: E402

FIXTURE = {
    "profile": {"name": "Test Candidate", "email": "candidate@example.com",
                "master_resume": "Test Candidate. Example work only.",
                "whitelist": ["Associate Product Manager"],
                "blacklist": ["gambling"],
                "salary_benchmark": {"remote-global": {"PM": {"floor": 70000}}},
                "gmail_app_password": "SHOULD-NEVER-SHIP"},
    "settings": {"timezone": "UTC", "user_token": "SHOULD-NEVER-SHIP",
                 "nested": {"api_key": "SHOULD-NEVER-SHIP", "keep": "yes"}},
    "jobs": [{"id": 1, "title": "Associate Product Manager",
              "company": "Acme Example Ltd", "status": "approved"}],
    "packets": [{"id": 1, "role_id": 1, "status": "ready",
                 "diff_proof": "Removed from master: nothing."}],
    "referrals": [{"company": "Acme Example Ltd", "status": "draft"}],
    "tracker": [{"role_id": 1, "notes": "fixture"}],
}


def run(*argv):
    proc = subprocess.run([sys.executable, *argv], capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(proc.stdout.strip() or proc.stderr.strip())
    assert proc.returncode == 0, proc.stderr


def main():
    failures = []

    def check(label, cond):
        print(("PASS  " if cond else "FAIL  ") + label)
        if not cond:
            failures.append(label)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "state.json").write_text(json.dumps(FIXTURE))
        run(str(HERE / "export_bundle.py"), "--from-json", str(tmp / "state.json"),
            "--out", str(tmp / "bundle1.json"))
        bundle1 = json.loads((tmp / "bundle1.json").read_text(encoding="utf-8"))
        check("export validates", validate(bundle1) == [])
        check("no secret keys in export", find_secret_keys(bundle1) == [])
        check("secret values gone", "SHOULD-NEVER-SHIP" not in json.dumps(bundle1))
        check("whitelist lifted from profile",
              bundle1["whitelist"] == ["Associate Product Manager"])
        check("benchmark lifted from profile",
              bundle1["benchmark"]["remote-global"]["PM"]["floor"] == 70000)
        check("jobs/packets/referrals/tracker kept",
              [len(bundle1[k]) for k in ("jobs", "packets", "referrals", "tracker")]
              == [1, 1, 1, 1])

        run(str(HERE / "import_bundle.py"), "--bundle", str(tmp / "bundle1.json"),
            "--to-json", str(tmp / "state2.json"))
        run(str(HERE / "export_bundle.py"), "--from-json", str(tmp / "state2.json"),
            "--out", str(tmp / "bundle2.json"))
        bundle2 = json.loads((tmp / "bundle2.json").read_text(encoding="utf-8"))
        b1, b2 = copy.deepcopy(bundle1), copy.deepcopy(bundle2)
        b1.pop("exported_at"); b2.pop("exported_at")
        check("round-trip is stable (export->import->export)", b1 == b2)

        # A bundle with a planted secret must be refused/stripped on import.
        poisoned = copy.deepcopy(bundle1)
        poisoned["settings"]["password"] = "x"
        check("validate() flags planted secret", bool(validate(poisoned)))
        check("strip_secrets() removes it",
              find_secret_keys(strip_secrets(poisoned)) == [])

    template = json.loads((HERE / "template-bundle.json").read_text(encoding="utf-8"))
    check("template bundle validates", validate(template) == [])
    check("template personal fields empty",
          template["profile"]["name"] == "" and template["profile"]["email"] == ""
          and template["profile"]["master_resume"] == ""
          and template["jobs"] == [] and template["packets"] == [])

    print(f"\n{('FAIL: ' + ', '.join(failures)) if failures else 'All round-trip checks passed.'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
