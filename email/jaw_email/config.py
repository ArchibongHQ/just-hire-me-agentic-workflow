"""IMAP configuration, from environment variables only.

Required:
    JAW_IMAP_HOST      e.g. outlook.office365.com, imap.mail.yahoo.com
    JAW_IMAP_USER      the mailbox login, usually the email address
    JAW_IMAP_PASSWORD  an app password where the provider offers one

Optional:
    JAW_IMAP_PORT      default 993
    JAW_IMAP_USE_SSL   default true; set false only for a local or
                       self-hosted server that you control
    JAW_IMAP_FOLDER    default INBOX

The password is held in memory only. This module never logs it, never
writes it to disk, and redacts it from reprs and error messages.
OAuth is provider-specific (each provider has its own app registration
and token flow) and is not faked here; see README.md.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


class ConfigError(ValueError):
    """Raised when IMAP environment configuration is missing or bad."""


def _as_bool(value, default=True):
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass
class ImapConfig:
    host: str
    user: str
    password: str = field(repr=False)
    port: int = 993
    use_ssl: bool = True
    folder: str = "INBOX"

    def __repr__(self):  # password and user stay out of logs
        return (
            f"ImapConfig(host={self.host!r}, port={self.port}, "
            f"use_ssl={self.use_ssl}, folder={self.folder!r}, "
            "user=<redacted>, password=<redacted>)"
        )

    def redact(self, text):
        """Remove the password (and user) from a string before logging."""
        out = str(text)
        if self.password:
            out = out.replace(self.password, "<redacted>")
        if self.user:
            out = out.replace(self.user, "<redacted>")
        return out

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        host = (env.get("JAW_IMAP_HOST") or "").strip()
        user = (env.get("JAW_IMAP_USER") or "").strip()
        password = env.get("JAW_IMAP_PASSWORD") or ""
        missing = [
            name
            for name, value in (
                ("JAW_IMAP_HOST", host),
                ("JAW_IMAP_USER", user),
                ("JAW_IMAP_PASSWORD", password),
            )
            if not value
        ]
        if missing:
            # Names only, never values.
            raise ConfigError(
                "Missing IMAP environment variables: " + ", ".join(missing)
            )
        raw_port = (env.get("JAW_IMAP_PORT") or "993").strip()
        try:
            port = int(raw_port)
        except ValueError:
            raise ConfigError("JAW_IMAP_PORT must be a number") from None
        if not 1 <= port <= 65535:
            raise ConfigError("JAW_IMAP_PORT must be between 1 and 65535")
        return cls(
            host=host,
            user=user,
            password=password,
            port=port,
            use_ssl=_as_bool(env.get("JAW_IMAP_USE_SSL"), default=True),
            folder=(env.get("JAW_IMAP_FOLDER") or "INBOX").strip() or "INBOX",
        )
