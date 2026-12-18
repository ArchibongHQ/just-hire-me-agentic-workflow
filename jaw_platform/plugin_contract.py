"""Plugin contract (phase 5).

A plugin is admitted only with a manifest that names its
permissions, its exact allowed hosts, and the data classes it may
touch; carries a passing security scan verdict; and requires
explicit owner consent. Wildcard hosts, private addresses, and
secret data are refused outright. There is no hard sandbox claim
here: the contract is a gate and a consent record, and the limits
are stated on the consent card.
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlparse

ALLOWED_PERMISSIONS = ("read_tracker", "read_profile_summary",
                       "write_notes", "fetch_public_pages",
                       "draft_text")
ALLOWED_DATA_CLASSES = ("public", "internal", "personal")


def _host_problem(host: str) -> str | None:
    if not host or "*" in host:
        return "wildcard or empty hosts are refused"
    if host in ("localhost",) or host.endswith(".local"):
        return "local hosts are refused"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if address.is_private or address.is_loopback or address.is_link_local:
        return "private or loopback addresses are refused"
    return None


def validate_manifest(manifest: dict) -> list[str]:
    errors = []
    if not str(manifest.get("name") or "").strip():
        errors.append("manifest needs a name")
    if not str(manifest.get("version") or "").strip():
        errors.append("manifest needs a version")
    for permission in manifest.get("permissions") or []:
        if permission not in ALLOWED_PERMISSIONS:
            errors.append(f"permission {permission!r} is not allowed")
    hosts = manifest.get("allowed_hosts") or []
    if not hosts:
        errors.append("manifest must name its allowed hosts")
    for entry in hosts:
        parsed = urlparse(entry if "://" in entry else f"https://{entry}")
        if parsed.scheme != "https":
            errors.append(f"host {entry!r} must use https")
        problem = _host_problem(parsed.hostname or "")
        if problem:
            errors.append(f"host {entry!r}: {problem}")
    for cls in manifest.get("data_classes") or []:
        if cls == "secret":
            errors.append("plugins may never touch secret data")
        elif cls not in ALLOWED_DATA_CLASSES:
            errors.append(f"data class {cls!r} is not allowed")
    if manifest.get("scan_verdict") != "allow":
        errors.append("security scan verdict must be 'allow' before "
                      "install; warn needs owner approval, block refuses")
    if manifest.get("consent_required") is not True:
        errors.append("consent_required must be true")
    return errors


def consent_card(manifest: dict) -> dict:
    """The plain-language card the owner approves, or refuses."""
    return {
        "plugin": manifest.get("name", ""),
        "version": manifest.get("version", ""),
        "permissions": list(manifest.get("permissions") or []),
        "allowed_hosts": list(manifest.get("allowed_hosts") or []),
        "data_classes": list(manifest.get("data_classes") or []),
        "scan_verdict": manifest.get("scan_verdict", ""),
        "limits": "the contract gates install and records consent; "
                  "it is not a hard sandbox, so only install "
                  "plugins whose scan passed",
        "errors": validate_manifest(manifest),
        "install_allowed": not validate_manifest(manifest),
    }
