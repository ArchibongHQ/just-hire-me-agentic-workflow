"""Non-Gmail email lane: IMAP job alerts and confirmation checks.

Stdlib only (imaplib, email, mailbox). MIT licence; see the package
root LICENSE. Agent-neutral: any coding agent or plain script can
import this package.
"""

from .config import ConfigError, ImapConfig
from .confirmations import check_confirmations_in_messages
from .imap_client import check_confirmations, scan_alerts
from .parse import (
    canonicalise_url,
    dedupe_messages,
    dedupe_roles,
    extract_roles,
    is_job_alert,
    load_eml_file,
    load_mbox,
    scan_messages,
)
from .rings import assign_ring

__all__ = [
    "ConfigError",
    "ImapConfig",
    "assign_ring",
    "canonicalise_url",
    "check_confirmations",
    "check_confirmations_in_messages",
    "dedupe_messages",
    "dedupe_roles",
    "extract_roles",
    "is_job_alert",
    "load_eml_file",
    "load_mbox",
    "scan_alerts",
    "scan_messages",
]

__version__ = "0.1.0"
