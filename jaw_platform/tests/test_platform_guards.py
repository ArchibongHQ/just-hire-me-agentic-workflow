"""Phase 5 guard tests: contract, plugin, privacy, backup, MCP diet."""

import json
import tempfile
import unittest
from pathlib import Path

from jaw_platform.backup_restore import (BackupError, create_backup,
                                         restore_backup, restore_to_dir)
from jaw_platform.data_contract import DEFAULT_CONTRACT, guard, main
from jaw_platform.mcp_diet import ToolSpec, diet
from jaw_platform.plugin_contract import consent_card, validate_manifest
from jaw_platform.privacy_guard import Destination, check_outbound, redact

GOOD_PLUGIN = {
    "name": "board-reader", "version": "1.0.0",
    "permissions": ["read_tracker"],
    "allowed_hosts": ["https://boards.example.com"],
    "data_classes": ["public", "internal"],
    "scan_verdict": "allow", "consent_required": True,
}


class DataContractGuardTests(unittest.TestCase):
    def test_default_contract_passes(self):
        ok, errors = guard(DEFAULT_CONTRACT, ["company", "status"])
        self.assertTrue(ok, errors)

    def test_planted_overlap_fails(self):
        planted = dict(DEFAULT_CONTRACT)
        planted["email"] = ["personal", "public"]
        ok, errors = guard(planted)
        self.assertFalse(ok)
        self.assertTrue(any("overlapping" in e for e in errors))

    def test_unclassified_field_fails_and_cli_exits_1(self):
        ok, _ = guard(DEFAULT_CONTRACT, ["mystery_field"])
        self.assertFalse(ok)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "contract.json"
            path.write_text(json.dumps({"email": ["personal", "public"]}))
            self.assertEqual(main([str(path)]), 1)


class PluginContractTests(unittest.TestCase):
    def test_good_manifest_and_consent_card(self):
        self.assertEqual(validate_manifest(GOOD_PLUGIN), [])
        card = consent_card(GOOD_PLUGIN)
        self.assertTrue(card["install_allowed"])
        self.assertIn("not a hard sandbox", card["limits"])

    def test_wildcard_secret_and_unscanned_refused(self):
        bad = dict(GOOD_PLUGIN, allowed_hosts=["https://*.example.com"],
                   data_classes=["secret"], scan_verdict="warn")
        errors = validate_manifest(bad)
        self.assertGreaterEqual(len(errors), 3)


class PrivacyGuardTests(unittest.TestCase):
    def test_secret_text_blocked_everywhere(self):
        dest = Destination("board", ("public", "internal", "personal"))
        result = check_outbound(dest, fields=["company"],
                                text="key sk-abcdefghijklmnop1234")
        self.assertFalse(result["allowed"])

    def test_personal_field_blocked_for_public_destination(self):
        result = check_outbound(Destination("public-board"),
                                fields=["email", "company"])
        self.assertFalse(result["allowed"])

    def test_clean_public_payload_allowed_and_redact(self):
        result = check_outbound(Destination("public-board"),
                                fields=["company", "position_title"],
                                text="Acme is hiring a product manager")
        self.assertTrue(result["allowed"], result)
        self.assertNotIn("@", redact("mail me at a@b.example please"))


class BackupRestoreTests(unittest.TestCase):
    FILES = {"tracker.json": b'{"rows": 3}',
             "notes/readme.txt": b"hello"}

    def test_encrypted_round_trip_and_restore_dir(self):
        blob = create_backup(self.FILES, "correct horse")
        self.assertNotIn(b"hello", blob)
        self.assertEqual(restore_backup(blob, "correct horse"), self.FILES)
        with tempfile.TemporaryDirectory() as tmp:
            written = restore_to_dir(blob, "correct horse", tmp)
            self.assertEqual(written, sorted(self.FILES))
            self.assertEqual((Path(tmp) / "notes/readme.txt").read_bytes(),
                             b"hello")

    def test_wrong_passphrase_and_tamper_fail_closed(self):
        blob = create_backup(self.FILES, "correct horse")
        with self.assertRaises(BackupError):
            restore_backup(blob, "wrong")
        envelope = json.loads(blob)
        cipher = bytearray(__import__("base64").b64decode(envelope["cipher"]))
        cipher[0] ^= 1
        envelope["cipher"] = __import__("base64").b64encode(
            bytes(cipher)).decode()
        with self.assertRaises(BackupError):
            restore_backup(json.dumps(envelope).encode(), "correct horse")

    def test_path_escape_refused(self):
        blob = create_backup({"../escape.txt": b"x"}, "pw")
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(BackupError):
                restore_to_dir(blob, "pw", tmp)


class McpDietTests(unittest.TestCase):
    def test_read_only_default_and_budget(self):
        tools = [ToolSpec("read_a", "read", 100, 1),
                 ToolSpec("write_b", "write", 100, 2),
                 ToolSpec("admin_c", "admin", 100, 3),
                 ToolSpec("read_big", "read", 5000, 4)]
        result = diet(tools, budget_tokens=500)
        self.assertEqual(result["tools"], ["read_a"])
        self.assertEqual(result["tier"], "read-only")
        self.assertEqual(len(result["dropped"]), 3)
        enabled = diet(tools, budget_tokens=500, enable_write=True)
        self.assertIn("write_b", enabled["tools"])
        self.assertNotIn("admin_c", enabled["tools"])


if __name__ == "__main__":
    unittest.main()
