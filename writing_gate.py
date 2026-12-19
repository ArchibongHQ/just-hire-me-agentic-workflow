"""Shared mandatory writing gate for every package in this repo.

Humanizer plus unslop run on every packet, outreach draft, follow-up,
digest, and submission text. The U+2014 and U+2013 characters are banned, use and
mention: generated text is rewritten with a period, comma, colon, or
plain hyphen, and the count must be zero before anything is sent.

This module is the one import point. It loads the canonical
implementation from writing/jaw_writing/style.py so pipeline, providers,
jaw_platform, runner, ui, and mcp-server all enforce the same rules.
"""

from __future__ import annotations

import sys
from pathlib import Path

_WRITING_DIR = Path(__file__).resolve().parent / "writing"
if str(_WRITING_DIR) not in sys.path:
    sys.path.insert(0, str(_WRITING_DIR))

from jaw_writing.style import (  # noqa: E402
    BANNED_DASH_CHAR,
    BANNED_DASH_CHARS,
    HUMANIZER_PATTERN_COVERAGE,
    check_banned_dash,
    check_writing_genre,
    WRITING_TEACHERS,
    humanize,
    mandatory_writing_pass,
    rewrite_banned_dash,
    unslop_copy,
)

__all__ = [
    "BANNED_DASH_CHAR",
    "BANNED_DASH_CHARS",
    "HUMANIZER_PATTERN_COVERAGE",
    "check_banned_dash",
    "check_writing_genre",
    "WRITING_TEACHERS",
    "humanize",
    "mandatory_writing_pass",
    "rewrite_banned_dash",
    "unslop_copy",
]
