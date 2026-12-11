"""Live IMAP access: scan_alerts() and check_confirmations().

Stdlib imaplib only. The mailbox is opened read-only; nothing is
moved, flagged, or deleted. Credentials come from the environment
(see config.py), are used for the login call only, and are redacted
from every log line and error.

NOTE: the live path is code-reviewed only. It has not been run
against a real account in this package's tests, which cover the
offline parsing path over synthetic fixtures. Test it against your
own mailbox before relying on it.
"""

from __future__ import annotations

import imaplib
import logging
from datetime import datetime, timedelta, timezone

from .config import ImapConfig
from .confirmations import check_confirmations_in_messages
from .parse import parse_eml_bytes, scan_messages

log = logging.getLogger(__name__)


def _connect(config, imap_factory=None):
    if imap_factory is not None:
        return imap_factory(config)
    if config.use_ssl:
        return imaplib.IMAP4_SSL(config.host, config.port)
    return imaplib.IMAP4(config.host, config.port)


def _fetch_recent(config, days, max_messages, imap_factory=None):
    """Fetch raw messages from the last ``days`` days, newest capped."""
    client = _connect(config, imap_factory)
    try:
        client.login(config.user, config.password)
        status, _ = client.select(config.folder, readonly=True)
        if status != "OK":
            raise RuntimeError(f"Could not open folder {config.folder!r}")
        since = (datetime.now(timezone.utc) - timedelta(days=days))
        criteria = f'(SINCE "{since.strftime("%d-%b-%Y")}")'
        status, data = client.search(None, criteria)
        if status != "OK" or not data or not data[0]:
            return []
        ids = data[0].split()[-max_messages:]
        messages = []
        for msg_id in ids:
            status, fetched = client.fetch(msg_id, "(RFC822)")
            if status != "OK" or not fetched:
                continue
            for part in fetched:
                if isinstance(part, tuple) and len(part) > 1:
                    messages.append(parse_eml_bytes(part[1]))
        log.info("Fetched %d messages from %s", len(messages), config.host)
        return messages
    except Exception as exc:
        # Never let a server error echo credentials back into a log.
        raise RuntimeError(
            "IMAP fetch failed: " + config.redact(exc)
        ) from None
    finally:
        try:
            client.logout()
        except Exception:
            pass


def scan_alerts(days=7, config=None, now=None, max_messages=500,
                include_stale=False, imap_factory=None):
    """Fetch recent mail and return deduped role dicts from alerts.

    ``days`` is how far back to look for alert emails. It does not
    set the ring: rings come from posting dates found in the alerts.
    """
    config = config or ImapConfig.from_env()
    messages = _fetch_recent(config, days, max_messages, imap_factory)
    roles = scan_messages(messages, now=now, include_stale=include_stale)
    log.info("Alert scan: %d roles from %d messages",
             len(roles), len(messages))
    return roles


def check_confirmations(queries, days=90, config=None,
                        max_messages=1000, imap_factory=None):
    """Search recent mail for confirmations/replies to ``queries``.

    ``queries`` is a list of {"company": ..., "title": ...} dicts
    (title optional). Returns evidence dicts; see confirmations.py.
    """
    config = config or ImapConfig.from_env()
    messages = _fetch_recent(config, days, max_messages, imap_factory)
    evidence = check_confirmations_in_messages(messages, queries)
    log.info("Confirmation check: %d evidence rows", len(evidence))
    return evidence
