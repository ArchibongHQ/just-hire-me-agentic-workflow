"""Encrypted backup with a proven restore path (phase 5).

Standard library only. Keys come from PBKDF2-HMAC-SHA256 with a
random salt; encryption is an HMAC-SHA256 counter keystream with
a random nonce and separated keys; the envelope is encrypt-then-
MAC, verified in constant time before any plaintext is produced.
A wrong passphrase or a single flipped byte fails closed.

Honest limit: this is a small, reviewable construction, not an
audited crypto library. If a vetted library becomes available in
the runtime, swap the envelope internals and keep this interface
and these tests.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path

ITERATIONS = 200_000
FORMAT = "jhm-backup-1"


class BackupError(ValueError):
    pass


def _keys(passphrase: str, salt: bytes) -> tuple[bytes, bytes]:
    material = hashlib.pbkdf2_hmac(
        "sha256", passphrase.encode("utf-8"), salt, ITERATIONS, dklen=64)
    return material[:32], material[32:]


def _keystream(key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out += hmac.new(key, nonce + counter.to_bytes(8, "big"),
                        hashlib.sha256).digest()
        counter += 1
    return bytes(out[:length])


def create_backup(files: dict[str, bytes], passphrase: str) -> bytes:
    if not passphrase:
        raise BackupError("a backup passphrase is required")
    payload = json.dumps(
        {name: base64.b64encode(data).decode("ascii")
         for name, data in sorted(files.items())}).encode("utf-8")
    salt, nonce = os.urandom(16), os.urandom(16)
    enc_key, mac_key = _keys(passphrase, salt)
    stream = _keystream(enc_key, nonce, len(payload))
    cipher = bytes(a ^ b for a, b in zip(payload, stream))
    header = {"format": FORMAT,
              "salt": base64.b64encode(salt).decode("ascii"),
              "nonce": base64.b64encode(nonce).decode("ascii"),
              "iterations": ITERATIONS}
    tag = hmac.new(mac_key,
                   json.dumps(header, sort_keys=True).encode("utf-8")
                   + cipher, hashlib.sha256).hexdigest()
    return json.dumps({**header, "tag": tag,
                       "cipher": base64.b64encode(cipher).decode("ascii")}
                      ).encode("utf-8")


def restore_backup(blob: bytes, passphrase: str) -> dict[str, bytes]:
    try:
        envelope = json.loads(blob.decode("utf-8"))
        salt = base64.b64decode(envelope["salt"])
        nonce = base64.b64decode(envelope["nonce"])
        cipher = base64.b64decode(envelope["cipher"])
    except (ValueError, KeyError, UnicodeDecodeError) as exc:
        raise BackupError("backup envelope is unreadable") from exc
    if envelope.get("format") != FORMAT:
        raise BackupError("unknown backup format")
    enc_key, mac_key = _keys(passphrase, salt)
    header = {key: envelope[key]
              for key in ("format", "salt", "nonce", "iterations")}
    expected = hmac.new(
        mac_key, json.dumps(header, sort_keys=True).encode("utf-8")
        + cipher, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(envelope.get("tag", ""))):
        raise BackupError(
            "backup failed its integrity check; wrong passphrase "
            "or tampered file, nothing restored")
    stream = _keystream(enc_key, nonce, len(cipher))
    payload = bytes(a ^ b for a, b in zip(cipher, stream))
    raw = json.loads(payload.decode("utf-8"))
    return {name: base64.b64decode(data) for name, data in raw.items()}


def restore_to_dir(blob: bytes, passphrase: str,
                   target: str | Path) -> list[str]:
    files = restore_backup(blob, passphrase)
    root = Path(target).resolve()
    written = []
    for name, data in files.items():
        path = (root / name).resolve()
        if root not in path.parents and path != root:
            raise BackupError(f"backup entry {name!r} escapes the "
                              "restore directory; refused")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written.append(name)
    return sorted(written)
