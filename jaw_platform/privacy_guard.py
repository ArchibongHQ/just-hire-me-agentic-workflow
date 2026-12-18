"""Outbound privacy guard, per destination (phase 5).

Before anything leaves the machine, the destination declares which
data classes it may receive. The guard blocks fields above that
clearance, blocks secret-shaped text to every destination, and
blocks personal identifiers where personal data is not cleared.
It cannot see what an agent read from disk; it guards what is
sent, and says so.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .data_contract import DEFAULT_CONTRACT, class_of

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9_\-\.]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
)
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
PHONE = re.compile(r"\+?\d[\d \-]{7,}\d")


@dataclass(frozen=True)
class Destination:
    name: str
    allowed_classes: tuple[str, ...] = ("public",)


def check_outbound(destination: Destination, *, fields: list[str],
                   text: str = "", contract: dict | None = None) -> dict:
    contract = contract or DEFAULT_CONTRACT
    blocks = []
    for name in fields:
        cls = class_of(contract, name)
        if cls == "secret":
            blocks.append(f"field {name!r} is secret; never sent")
        elif cls not in destination.allowed_classes:
            blocks.append(
                f"field {name!r} is {cls}; destination "
                f"{destination.name!r} allows "
                f"{list(destination.allowed_classes)}")
    for pattern in SECRET_PATTERNS:
        if pattern.search(text or ""):
            blocks.append("text carries a secret-shaped value; blocked "
                          "for every destination")
            break
    if "personal" not in destination.allowed_classes:
        if EMAIL.search(text or ""):
            blocks.append("text carries an email address; personal "
                          "data is not cleared for this destination")
        if PHONE.search(text or ""):
            blocks.append("text carries a phone-like number; personal "
                          "data is not cleared for this destination")
    return {"destination": destination.name, "allowed": not blocks,
            "blocks": blocks,
            "limits": "guards what is sent, not what was read"}


def redact(text: str) -> str:
    out = text or ""
    for pattern in SECRET_PATTERNS:
        out = pattern.sub("[redacted-secret]", out)
    out = EMAIL.sub("[redacted-email]", out)
    out = PHONE.sub("[redacted-phone]", out)
    return out
