"""Screenshot receipt helper.

Spec: every submission attempt that reaches a page should leave a
receipt — a screenshot plus a JSON sidecar naming the job, outcome,
URL, timestamp, and confirmation/blocked wording. Receipts are proof
for the user, stored locally, never uploaded by this module. Screenshots
can contain personal data from the form, so the sidecar records that
fact and receipts belong in a private data directory.

Code: ``capture_receipt`` works with any duck-typed page object exposing
``screenshot(path=...)`` (the existing Playwright runner's page shape)
without importing Playwright. A failed capture returns a receipt with
the error recorded; it never raises into the submission path and never
fabricates an image.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

_ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg"}


@dataclass
class ScreenshotReceipt:
    job_id: object
    outcome: str
    screenshot_path: str | None
    sidecar_path: str | None
    evidence_url: str = ""
    confirmation_text: str = ""
    blocked_reason: str = ""
    captured_at: str = ""
    error: str = ""
    contains_personal_data: bool = True

    def to_dict(self) -> dict:
        return dict(self.__dict__)


def receipt_path(directory, job_id, outcome, when=None) -> Path:
    stamp = (when or datetime.now(timezone.utc))
    stamp = stamp.strftime("%Y%m%dT%H%M%SZ") if hasattr(stamp, "strftime") \
        else re.sub(r"[^0-9A-Za-z]+", "", str(stamp))
    safe_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(job_id or "job"))
    safe_outcome = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(outcome or "attempt"))
    return Path(directory) / f"{stamp}-{safe_job}-{safe_outcome}.png"


def capture_receipt(page, directory, *, job_id, outcome, evidence_url="",
                    confirmation_text="", blocked_reason="", when=None
                    ) -> ScreenshotReceipt:
    """Capture a screenshot receipt; record failure instead of raising."""
    when_dt = when or datetime.now(timezone.utc)
    path = receipt_path(directory, job_id, outcome, when_dt)
    receipt = ScreenshotReceipt(
        job_id=job_id, outcome=outcome, screenshot_path=None,
        sidecar_path=None, evidence_url=evidence_url,
        confirmation_text=confirmation_text, blocked_reason=blocked_reason,
        captured_at=when_dt.isoformat() if hasattr(when_dt, "isoformat")
        else str(when_dt))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(path))
        if not path.is_file() or path.stat().st_size == 0:
            raise OSError("screenshot file missing or empty after capture")
        receipt.screenshot_path = str(path)
    except Exception as exc:  # receipt failure must not break submission
        receipt.error = f"{type(exc).__name__}: {exc}"
    try:
        sidecar = path.with_suffix(".json")
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps(receipt.to_dict(), indent=2),
                           encoding="utf-8")
        receipt.sidecar_path = str(sidecar)
        # Rewrite so the sidecar names itself accurately.
        sidecar.write_text(json.dumps(receipt.to_dict(), indent=2),
                           encoding="utf-8")
    except OSError as exc:
        receipt.error = (receipt.error + f" sidecar: {exc}").strip()
    return receipt


def validate_receipt_file(path) -> bool:
    path = Path(path)
    return (path.suffix.casefold() in _ALLOWED_SUFFIXES
            and path.is_file() and path.stat().st_size > 0)
