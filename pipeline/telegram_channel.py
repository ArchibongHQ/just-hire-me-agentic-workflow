"""Telegram alert channel, clean-room build from the behaviour spec.

Behaviour covered: BotFather setup guide (see docs/telegram-alerts.md), link and
unlink, send test message, find-my-chat, token held only in secure
storage, rate limits, redaction in logs, digest and submission alerts.

Security rules enforced here:
- The bot token is never persisted by this module. It is read at call
  time from a caller-supplied secure-storage provider (Secure Vault,
  OS keychain, or an environment variable injected by the host).
- Link state on disk holds only chat id, bot username, and timestamps.
- Every error and log line passes through redact(), which strips the
  token and any token-shaped string.
- Sends are rate limited per chat and globally, and a Telegram 429 is
  honoured with its retry_after value, bounded.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

API_BASE = "https://api.telegram.org"
TOKEN_RE = re.compile(r"^\d{6,}:[A-Za-z0-9_-]{30,}$")
TOKEN_SHAPE_RE = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
MAX_MESSAGE = 4096


def redact(text: str, token: Optional[str] = None) -> str:
    if token:
        text = text.replace(token, "[redacted-token]")
    return TOKEN_SHAPE_RE.sub("[redacted-token]", str(text))


class TelegramError(Exception):
    pass


class RateLimiter:
    """Simple spacing limiter: min interval per key and globally."""

    def __init__(self, per_chat_interval=1.1, global_interval=0.05,
                 clock=time.monotonic, sleep=time.sleep):
        self.per_chat_interval = per_chat_interval
        self.global_interval = global_interval
        self.clock, self.sleep = clock, sleep
        self._last_chat: dict = {}
        self._last_global = 0.0

    def wait(self, chat_id) -> None:
        now = self.clock()
        due = max(self._last_global + self.global_interval,
                  self._last_chat.get(chat_id, 0.0) + self.per_chat_interval)
        if due > now:
            self.sleep(due - now)
            now = self.clock()
        self._last_global = now
        self._last_chat[chat_id] = now


def _urllib_transport(url: str, payload: dict, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:  # Telegram returns JSON on 4xx
        try:
            return json.loads(e.read().decode())
        except Exception:
            raise TelegramError(f"Telegram HTTP {e.code}")


@dataclass
class LinkState:
    chat_id: Optional[int] = None
    bot_username: Optional[str] = None
    linked_at: Optional[str] = None
    pending_code: Optional[str] = None

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.__dict__, indent=2))
        os.chmod(tmp, 0o600)
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> "LinkState":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text())
        return cls(**{k: data.get(k) for k in cls.__dataclass_fields__})


class TelegramChannel:
    """token_provider: callable returning the token from secure storage,
    or None. It is called per operation and the value is never stored."""

    def __init__(self, state_path, token_provider: Callable[[], Optional[str]],
                 transport=_urllib_transport, limiter: Optional[RateLimiter] = None,
                 sleep=time.sleep, max_retries: int = 3):
        self.state_path = Path(state_path)
        self.token_provider = token_provider
        self.transport = transport
        self.limiter = limiter or RateLimiter()
        self.sleep = sleep
        self.max_retries = max_retries

    # -- internals -----------------------------------------------------
    def _token(self) -> str:
        token = self.token_provider()
        if not token:
            raise TelegramError(
                "No Telegram bot token in secure storage. Follow the "
                "setup guide, then store the token through the secure "
                "vault step. Never paste it in chat or in Settings.")
        if not TOKEN_RE.match(token.strip()):
            raise TelegramError("Stored token does not look like a BotFather token.")
        return token.strip()

    def _call(self, method: str, payload: dict) -> dict:
        token = self._token()
        url = f"{API_BASE}/bot{token}/{method}"
        attempt = 0
        while True:
            attempt += 1
            try:
                body = self.transport(url, payload)
            except TelegramError as e:
                raise TelegramError(redact(str(e), token))
            except Exception as e:  # network etc; never leak the URL/token
                raise TelegramError(redact(f"Telegram request failed: {e}", token))
            if body.get("ok"):
                return body.get("result")
            code = body.get("error_code")
            desc = redact(body.get("description", "unknown error"), token)
            if code == 429 and attempt <= self.max_retries:
                wait = min(int(body.get("parameters", {}).get("retry_after", 1)), 60)
                self.sleep(wait)
                continue
            if code == 401:
                raise TelegramError("Telegram rejected the bot token (401). "
                                    "Revoke it in BotFather and store a fresh one.")
            if code == 403:
                raise TelegramError("Telegram refused the send (403). The user "
                                    "may have blocked the bot or never started it. "
                                    "Open the bot chat and send /start, then relink.")
            raise TelegramError(f"Telegram error {code}: {desc}")

    # -- link flow -----------------------------------------------------
    def verify_bot(self) -> dict:
        me = self._call("getMe", {})
        return {"username": me.get("username"), "id": me.get("id")}

    def begin_link(self) -> str:
        """Return a one-time code. The user sends '/start <code>' to the
        bot; find_chat then matches only that chat, so a stranger who
        messages the bot cannot hijack the link."""
        bot = self.verify_bot()
        state = LinkState.load(self.state_path)
        state.bot_username = bot["username"]
        state.pending_code = secrets.token_urlsafe(9)
        state.save(self.state_path)
        return state.pending_code

    def find_chat(self) -> dict:
        state = LinkState.load(self.state_path)
        if not state.pending_code:
            raise TelegramError("No link in progress. Start linking first to get a code.")
        updates = self._call("getUpdates", {"timeout": 0, "allowed_updates": ["message"]})
        for upd in updates or []:
            msg = upd.get("message") or {}
            text = (msg.get("text") or "").strip()
            if text == f"/start {state.pending_code}":
                chat = msg.get("chat") or {}
                if chat.get("type") != "private":
                    continue
                state.chat_id = chat["id"]
                state.pending_code = None
                state.linked_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
                state.save(self.state_path)
                return {"chat_id": state.chat_id,
                        "bot_username": state.bot_username,
                        "linked_at": state.linked_at}
        raise TelegramError("No matching /start code seen yet. Open your bot in "
                            "Telegram, send the exact code shown, then try again.")

    def status(self) -> dict:
        s = LinkState.load(self.state_path)
        return {"linked": s.chat_id is not None, "chat_id": s.chat_id,
                "bot_username": s.bot_username, "linked_at": s.linked_at,
                "link_pending": s.pending_code is not None}

    def unlink(self) -> None:
        """Stops all sends. The token stays in secure storage until the
        user removes it there; unlink alone never deletes secrets."""
        LinkState().save(self.state_path)

    # -- sending -------------------------------------------------------
    def send(self, text: str) -> dict:
        state = LinkState.load(self.state_path)
        if state.chat_id is None:
            raise TelegramError("Telegram is not linked. Link a bot in Settings first.")
        chunks = [text[i:i + MAX_MESSAGE] for i in range(0, len(text), MAX_MESSAGE)] or [""]
        sent = []
        for chunk in chunks:
            self.limiter.wait(state.chat_id)
            result = self._call("sendMessage", {
                "chat_id": state.chat_id, "text": chunk,
                "disable_web_page_preview": True})
            sent.append(result.get("message_id"))
        return {"chat_id": state.chat_id, "message_ids": sent}

    def send_test(self) -> dict:
        return self.send("Test message from Just Hire Me. Telegram alerts are linked.")

    def send_alert(self, text: str) -> dict:
        """One submission alert or digest, exact text, never batched here."""
        if not text.strip():
            raise TelegramError("Refusing to send an empty alert.")
        return self.send(text)


TOKEN_ENV = "JAW_TELEGRAM_BOT_TOKEN"
STATE_ENV = "JAW_TELEGRAM_LINK_STATE"


def env_token_provider():
    """Token from the host environment only.

    The host injects it from secure storage (the locked jaw.env file
    or the agent platform vault). It is never read from Settings,
    the database, or a form field, and never written anywhere here.
    """
    return os.environ.get(TOKEN_ENV)


def default_state_path(db_path=None):
    """Link state beside the database, or JAW_TELEGRAM_LINK_STATE."""
    override = os.environ.get(STATE_ENV)
    if override:
        return Path(override)
    if db_path:
        return Path(db_path).expanduser().parent / "telegram-link.json"
    return Path.home() / ".just-hire-me" / "telegram-link.json"


def channel_from_env(db_path=None):
    return TelegramChannel(default_state_path(db_path),
                           env_token_provider)
